"""
Redis Stack semantic cache for Q&A chat.

This cache checks exact SHA-256 hash first, then uses vector search + guards
to reduce false hits across queries with different intent.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from threading import Lock
from typing import Any, Optional

import numpy as np
import redis
from langchain_core.messages import BaseMessage
from langchain_openai import OpenAIEmbeddings
from redis.commands.search.field import TagField, TextField, VectorField
try:
    from redis.commands.search.indexDefinition import IndexDefinition, IndexType
except ModuleNotFoundError:
    from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query

from backend.app.core.config import settings
from src.shared.observability import get_langfuse_client

logger = logging.getLogger(__name__)

# An HSET missing a value checks ACL permissions and maxmemory before EXPIRE without mutating the hash.
# EXPIRE runs before writing fields so a permission error never leaves a hash without a TTL.
_WRITE_CACHE_ITEM = """
if redis.replicate_commands then
    redis.replicate_commands()
end
local key = KEYS[1]
local probe = redis.pcall('HSET', key, 'quality_status', '', 'quality_status')
if probe.err ~= "ERR wrong number of arguments for 'hset' command" then
    return probe
end
local was_present = redis.call('EXPIRE', key, ARGV[1])
redis.call('HSET', key, unpack(ARGV, 2))
if was_present == 0 then
    redis.call('EXPIRE', key, ARGV[1])
end
return 1
"""


def conversation_cache_scope(
    user_id: uuid.UUID | str, session_id: str, history: Sequence[BaseMessage]
) -> str | None:
    """Build a scope digest from account, conversation, and history passed into the workflow."""
    if not isinstance(user_id, (uuid.UUID, str)) or not user_id or not session_id:
        return None
    context = [(message.type, message.content) for message in history]
    data = json.dumps([str(user_id), session_id, context], separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


_embeddings_lock = Lock()
_shared_embeddings: dict[tuple[str, str | None, str | None], Any] = {}


def _get_embeddings(
    model_name: str, *, api_key: str | None = None, device: str | None = None
) -> Any:
    key = (model_name, api_key, device)
    embeddings = _shared_embeddings.get(key)
    if embeddings is not None:
        return embeddings

    with _embeddings_lock:
        embeddings = _shared_embeddings.get(key)
        if embeddings is None:
            if device is None:
                embeddings = OpenAIEmbeddings(model=model_name, openai_api_key=api_key)
            else:
                from langchain_community.embeddings import HuggingFaceEmbeddings

                logger.info(
                    "🧠 Initializing local Semantic Cache Embeddings (%s) on %s...", model_name, device
                )
                embeddings = HuggingFaceEmbeddings(
                    model_name=model_name, model_kwargs={"device": device}
                )
            _shared_embeddings[key] = embeddings
        return embeddings


CONTEXT_DEPENDENT_PATTERNS = (
    "previous message",
    "previous question",
    "previous answer",
    "above",
    "just said",
    "continue",
    "explain more",
    "this snippet",
    "this section",
    "my code",
    "this file",
    "this content",
    "câu trên",
    "ở trên",
    "vừa nói",
    "tiếp tục",
    "giải thích thêm",
    "đoạn này",
    "code của tôi",
    "file này",
    "nội dung này",
)

GENERATIVE_PATTERNS = (
    "create a quiz",
    "generate a quiz",
    "make a quiz",
    "create questions",
    "generate questions",
    "another example",
    "create new",
    "tạo quiz",
    "tạo câu hỏi",
    "ra đề",
    "cho ví dụ khác",
    "tạo mới",
)

LOW_QUALITY_PATTERNS = (
    "not sure",
    "not found",
    "no information",
    "i'm sorry",
    "sorry",
    "i don't know",
    "không chắc",
    "không tìm thấy",
    "không có thông tin",
    "xin lỗi",
)

STOPWORDS = {
    "is",
    "are",
    "what",
    "of",
    "and",
    "then",
    "that",
    "the",
    "a",
    "an",
    "for",
    "me",
    "you",
    "can",
    "not",
    "how",
    "which",
    "please",
    "about",
    "to",
    "in",
}

INTENT_MARKERS = {
    "definition": ("what is", "define", "definition", "explain"),
    "compare": ("compare", "difference between", "differ", "distinguish", "vs"),
    "how": ("how does", "how do", "how to", "works", "work"),
    "why": ("why", "reason for"),
    "example": ("example", "illustrate", "demonstrate"),
    "pros_cons": ("pros", "cons", "advantages", "disadvantages", "limitations"),
    "formula": ("formula", "derivative", "gradient"),
    "code": ("code", "python", "implement", "write a program"),
}


@dataclass(frozen=True)
class CacheDecision:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class CandidateDecision:
    hit: bool
    reason: str
    similarity: float = 0.0
    keyword_overlap: float = 0.0


class SemanticCache:
    """Semantic cache backed by Redis Stack vector search."""

    index_name = "idx:semantic_cache:v2"
    item_prefix = "semantic_cache:v2:item:"

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.model_name = settings.SEMANTIC_CACHE_EMBEDDING_MODEL
        self._uses_openai_embeddings = (
            "text-embedding" in self.model_name
            or "openai" in self.model_name.lower()
        )

        if self._uses_openai_embeddings:
            self.embeddings = _get_embeddings(
                self.model_name,
                api_key=settings.OPENAI_API_KEY,
            )
        else:
            import torch

            device = "cuda" if torch.cuda.is_available() else "cpu"
            self.embeddings = _get_embeddings(self.model_name, device=device)

    def ensure_index(self) -> None:
        """Create the Redis Stack index if it does not exist yet."""
        try:
            self.redis.ft(self.index_name).info()
            return
        except Exception:
            pass

        schema = (
            TextField("prompt"),
            TagField("quality_status"),
            TagField("cache_scope"),
            TagField("response_type"),
            VectorField(
                "embedding",
                "HNSW",
                {
                    "TYPE": "FLOAT32",
                    "DIM": settings.SEMANTIC_CACHE_VECTOR_DIM,
                    "DISTANCE_METRIC": "COSINE",
                },
            ),
        )
        definition = IndexDefinition(prefix=[self.item_prefix], index_type=IndexType.HASH)
        self.redis.ft(self.index_name).create_index(schema, definition=definition)

    def _get_sync(self, prompt: str, scope: str) -> tuple[dict[str, Any] | None, np.ndarray | None]:
        """Synchronously look up cached responses so it can run off the event loop."""
        query_vector = None
        try:
            lookup_decision = is_cache_lookup_allowed(prompt)
            if not scope or not lookup_decision.allowed:
                return None, None

            exact_hit = self._get_exact(normalize_query(prompt), scope)
            if exact_hit:
                return exact_hit, None

            query_vector = self._embed(prompt)
            candidates = self._search_candidates(query_vector, scope)
            for candidate in candidates:
                decision = should_use_candidate(prompt, candidate, scope)
                if decision.hit:
                    response = candidate["response_json"]
                    response.setdefault("metadata", {})
                    response["metadata"].update(
                        {
                            "cache_hit": True,
                            "cache_hit_type": "semantic_hybrid",
                            "cache_reason": decision.reason,
                            "similarity": decision.similarity,
                            "keyword_overlap": decision.keyword_overlap,
                            "cache_item_key": candidate["item_key"],
                        }
                    )
                    return response, None
        except Exception as exc:
            logger.warning("Semantic cache lookup failed: %s", exc)
        return None, query_vector

    async def get(self, prompt: str, *, scope: str) -> tuple[dict[str, Any] | None, np.ndarray | None]:
        return await asyncio.to_thread(self._get_sync, prompt, scope)

    async def set(
        self,
        prompt: str,
        response: dict[str, Any],
        *,
        scope: str,
        query_vector: np.ndarray,
        expire: Optional[int] = None,
    ) -> None:
        """Store Q&A in cache if it passes the quality/cacheability filter."""
        await asyncio.to_thread(
            self.set_sync, prompt, response, scope=scope, query_vector=query_vector, expire=expire
        )

    def set_sync(
        self,
        prompt: str,
        response: dict[str, Any],
        *,
        scope: str,
        query_vector: np.ndarray,
        expire: Optional[int] = None,
    ) -> None:
        """Store Q&A in cache using the synchronous Redis client."""
        try:
            ttl = settings.SEMANTIC_CACHE_TTL_SECONDS if expire is None else expire
            if not scope or ttl <= 0 or not is_response_cacheable(prompt, response):
                return

            self.ensure_index()
            item_key = self._exact_key(normalize_query(prompt), scope)
            response_json = json.dumps(response, ensure_ascii=False)

            mapping = {
                "prompt": prompt,
                "response_json": response_json,
                "response_text": response.get("text", ""),
                "response_type": response.get("type", "rag"),
                "cache_scope": scope,
                "cacheable": "true",
                "quality_status": "ok",
                "embedding": query_vector.tobytes(),
            }
            fields = [element for pair in mapping.items() for element in pair]
            self.redis.eval(_WRITE_CACHE_ITEM, 1, item_key, ttl, *fields)
        except Exception as exc:
            logger.warning("Semantic cache write failed: %s", exc)

    def _get_exact(self, normalized_prompt: str, scope: str) -> Optional[dict[str, Any]]:
        item_key = self._exact_key(normalized_prompt, scope)
        payload = self.redis.hgetall(item_key)
        candidate = parse_candidate_payload(item_key, payload)
        if not candidate or not is_candidate_usable(candidate, scope):
            return None

        response = candidate["response_json"]
        response.setdefault("metadata", {})
        response["metadata"].update(
            {
                "cache_hit": True,
                "cache_hit_type": "exact",
                "cache_reason": "exact_hash_hit",
                "cache_item_key": item_key,
            }
        )
        return response

    def _search_candidates(self, query_vector: np.ndarray, scope: str) -> list[dict[str, Any]]:
        self.ensure_index()
        top_k = max(1, settings.SEMANTIC_CACHE_TOP_K)
        query = (
            Query(
                f"(@quality_status:{{ok}} @cache_scope:{{$scope}})=>"
                f"[KNN {top_k} @embedding $vector AS distance]"
            )
            .sort_by("distance")
            .return_fields(
                "prompt",
                "response_json",
                "response_text",
                "response_type",
                "cache_scope",
                "cacheable",
                "quality_status",
                "distance",
            )
            .paging(0, top_k)
            .dialect(2)
        )
        result = self.redis.ft(self.index_name).search(
            query,
            query_params={"scope": scope, "vector": query_vector.tobytes()},
        )
        candidates = []
        for doc in result.docs:
            if not doc.id.startswith(f"{self.item_prefix}{scope}:"):
                continue
            payload = doc.__dict__.copy()
            payload.pop("payload", None)
            candidate = parse_candidate_payload(doc.id, payload)
            if candidate:
                candidates.append(candidate)
        return candidates

    def _embed(self, prompt: str) -> np.ndarray:
        if not self._uses_openai_embeddings:
            embedding = self.embeddings.embed_query(prompt)
            return np.asarray(embedding, dtype=np.float32)

        client = get_langfuse_client()
        observation = (
            client.start_as_current_observation(
                as_type="embedding",
                name="semantic_cache_embedding",
                model=self.model_name,
            )
            if client is not None
            else nullcontext()
        )
        with observation as current:
            response = self.embeddings.client.create(
                input=[prompt],
                model=self.model_name,
            )
            vector = np.asarray(response.data[0].embedding, dtype=np.float32)
            if current is not None:
                current.update(
                    usage_details={
                        "input": int(response.usage.prompt_tokens),
                        "total": int(response.usage.total_tokens),
                    }
                )
        return vector

    def _exact_key(self, normalized_prompt: str, scope: str) -> str:
        digest = hashlib.sha256(normalized_prompt.encode("utf-8")).hexdigest()
        return f"{self.item_prefix}{scope}:{digest}"


def normalize_query(query: str) -> str:
    """Lightly normalize whitespace and casing while preserving diacritics."""
    return re.sub(r"\s+", " ", query.strip().lower())


def is_cache_lookup_allowed(query: str) -> CacheDecision:
    normalized = normalize_query(query)
    if len(normalized) < 8:
        return CacheDecision(False, "too_short")
    if "```" in query:
        return CacheDecision(False, "contains_code_block")
    if any(pattern in normalized for pattern in CONTEXT_DEPENDENT_PATTERNS):
        return CacheDecision(False, "context_dependent")
    if any(pattern in normalized for pattern in GENERATIVE_PATTERNS):
        return CacheDecision(False, "generative_request")
    return CacheDecision(True, "general_question")


def is_response_cacheable(prompt: str, response: dict[str, Any]) -> bool:
    if not is_cache_lookup_allowed(prompt).allowed:
        return False
    if response.get("incomplete"):
        return False
    text = response.get("text") or ""
    response_type = response.get("type") or "rag"
    if response_type == "error" or response_type not in {"rag", "direct", "tutor"}:
        return False
    if len(text.strip()) < 40:
        return False
    normalized_text = normalize_query(text)
    return not any(pattern in normalized_text for pattern in LOW_QUALITY_PATTERNS)


def parse_candidate_payload(item_key: str, payload: dict[Any, Any]) -> Optional[dict[str, Any]]:
    if not payload:
        return None

    decoded = {
        decode_redis_value(key): decode_redis_value(value)
        for key, value in payload.items()
        if decode_redis_value(key) != "embedding"
    }
    response_json = decoded.get("response_json")
    if not response_json:
        return None

    try:
        response = json.loads(response_json)
    except json.JSONDecodeError:
        return None

    distance = float(decoded.get("distance", 1.0))
    return {
        "item_key": item_key,
        "prompt": decoded.get("prompt", ""),
        "response_json": response,
        "response_text": decoded.get("response_text", ""),
        "response_type": decoded.get("response_type", ""),
        "cache_scope": decoded.get("cache_scope", ""),
        "cacheable": decoded.get("cacheable", "true") == "true",
        "quality_status": decoded.get("quality_status", ""),
        "similarity": 1 - distance,
    }


def decode_redis_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


def is_candidate_usable(candidate: dict[str, Any], scope: str) -> bool:
    return (
        candidate.get("quality_status") == "ok"
        and candidate.get("cacheable") is True
        and candidate.get("cache_scope") == scope
        and bool(candidate.get("response_text"))
    )


def should_use_candidate(
    new_query: str, candidate: dict[str, Any], scope: str
) -> CandidateDecision:
    if not is_candidate_usable(candidate, scope):
        return CandidateDecision(False, "candidate_not_usable")

    similarity = candidate.get("similarity", 0.0)
    if similarity < settings.SEMANTIC_CACHE_HYBRID_THRESHOLD:
        return CandidateDecision(False, "below_vector_threshold", similarity)

    cached_query = candidate.get("prompt", "")
    if not same_intent(new_query, cached_query):
        return CandidateDecision(False, "intent_mismatch", similarity)

    if similarity >= settings.SEMANTIC_CACHE_STRONG_THRESHOLD:
        return CandidateDecision(True, "strong_semantic_hit", similarity)

    overlap = keyword_overlap(new_query, cached_query)
    if overlap >= settings.SEMANTIC_CACHE_KEYWORD_OVERLAP:
        return CandidateDecision(True, "hybrid_semantic_keyword_hit", similarity, overlap)

    return CandidateDecision(False, "keyword_overlap_too_low", similarity, overlap)


def detect_intents(query: str) -> set[str]:
    normalized = normalize_query(query)
    intents = {
        intent
        for intent, markers in INTENT_MARKERS.items()
        if any(marker in normalized for marker in markers)
    }
    return intents or {"general"}


def same_intent(new_query: str, cached_query: str) -> bool:
    new_intents = detect_intents(new_query)
    cached_intents = detect_intents(cached_query)
    if new_intents == cached_intents:
        return True
    return {frozenset(new_intents), frozenset(cached_intents)} == {
        frozenset({"definition"}),
        frozenset({"general"}),
    }


def keyword_overlap(query: str, cached_query: str) -> float:
    query_tokens = extract_keywords(query)
    cached_tokens = extract_keywords(cached_query)
    if not query_tokens or not cached_tokens:
        return 0.0
    common = query_tokens & cached_tokens
    return len(common) / min(len(query_tokens), len(cached_tokens))


def extract_keywords(query: str) -> set[str]:
    tokens = re.findall(r"[\wÀ-ỹ]+", normalize_query(query), flags=re.UNICODE)
    return {token for token in tokens if token not in STOPWORDS}
