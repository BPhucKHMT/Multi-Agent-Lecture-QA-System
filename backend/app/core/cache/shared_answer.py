"""Shared Redis cache for answers grounded in the same lecture corpus revision."""

import hashlib
import json
from typing import Any

from redis import Redis

from backend.app.core.cache.semantic import is_cache_lookup_allowed, normalize_query
from src.rag_core.resource_manager import get_corpus_revision

_TTL_SECONDS = 86400
_ANSWER_FIELDS = (
    "type", "text", "video_url", "title", "filename", "start_timestamp",
    "end_timestamp", "confidence",
)


def get_shared_answer(client: Redis, prompt: str) -> tuple[str | None, Any]:
    if not is_cache_lookup_allowed(prompt).allowed:
        return None, None

    revision = get_corpus_revision()
    if revision is None:
        return None, None

    data = json.dumps([revision, normalize_query(prompt)])
    key = f"shared_answer:v2:{hashlib.sha256(data.encode()).hexdigest()}"
    payload = client.get(key)
    if payload is None:
        return key, None
    try:
        return key, json.loads(payload)
    except (ValueError, RecursionError):
        return key, None


def set_shared_answer(client: Redis, key: str, response: dict[str, Any]) -> None:
    answer = {field: response[field] for field in _ANSWER_FIELDS}
    client.set(key, json.dumps(answer, ensure_ascii=False), ex=_TTL_SECONDS)
