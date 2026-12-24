"""
Service handling conversations (Chat) with the AI engine.
Supports SSE streaming, semantic caching, and DB history persistence.
"""

import asyncio
import hashlib
import hmac
from collections.abc import Callable, Iterator
from contextlib import aclosing, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json as json_lib
import logging
import os
import re
import time
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

from anyio import CancelScope
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import redis
from langchain_core.messages import HumanMessage, AIMessage
from langfuse import propagate_attributes
from langfuse.langchain import CallbackHandler
from src.rag_core.agents.quiz import QUIZ_INPUT_ERRORS, normalize_quiz_question
from src.rag_core.lang_graph_rag import workflow
from src.rag_core.team.limits import ModelCallLimiter
from src.rag_core.team.nodes import TEAM_CONTEXT_EVENT
from src.rag_core.utils import has_visible_text, normalize_source_url
from src.shared.metrics import (
    CHAT_ACTIVE,
    CHAT_DURATION,
    CHAT_REQUESTS,
    CHAT_TTFT,
    measure_chat_stage,
)
from src.shared.observability import get_langfuse_client, sync_feedback_score, trace_content_enabled
from backend.app.models.user import AnswerFeedback, ChatHistory, User
from backend.app.core.config import settings
from backend.app.db.session import SessionLocal
from backend.app.core.cache.semantic import (
    SemanticCache,
    conversation_cache_scope,
    is_response_cacheable,
)
from backend.app.core.cache.shared_answer import get_shared_answer, set_shared_answer

SEMANTIC_CACHE_ENABLED = settings.SEMANTIC_CACHE_ENABLED
SHARED_ANSWER_CACHE_ENABLED = settings.SHARED_ANSWER_CACHE_ENABLED

logger = logging.getLogger(__name__)

# --- Configuration ---
MAX_HISTORY_MESSAGES = int(os.getenv("PUQ_MAX_STREAM_HISTORY_MESSAGES", "8"))
MAX_MODEL_CALLS = int(os.getenv("PUQ_MAX_MODEL_CALLS") or "12")

# --- JSON stream cleaning helpers ---


class JsonStreamCleaner:
    """Extracts clean text content from a partial LLM JSON stream."""

    def __init__(self):
        self.buffer = ""
        self.is_json = False
        self.is_plain_text = False
        self.target_keys = ['"text"', '"goal"', '"content"']
        self.capture_start_idx = -1
        self.raw_cursor = 0
        self.pending_escape = ""
        self.capture_done = False

    def process_token(self, token: str) -> str:
        if self.is_plain_text:
            return token
        if self.capture_done:
            return ""
        self.buffer += token

        if not self.is_json:
            stripped = self.buffer.lstrip()
            if stripped.startswith("{"):
                self.is_json = True
            elif stripped.startswith("```"):
                start_idx = self.buffer.find("{")
                if start_idx != -1:
                    self.buffer = self.buffer[start_idx:]
                    self.is_json = True
                elif len(stripped) < 15:
                    return ""
                else:
                    self.is_plain_text = True
                    return self.buffer
            elif stripped:
                self.is_plain_text = True
                return self.buffer
            else:
                return ""

        if self.is_json:
            if self.capture_start_idx == -1:
                for key in self.target_keys:
                    key_idx = self.buffer.find(key)
                    if key_idx != -1:
                        colon_idx = self.buffer.find(":", key_idx + len(key))
                        if colon_idx != -1:
                            quote_idx = self.buffer.find('"', colon_idx + 1)
                            if quote_idx != -1:
                                self.capture_start_idx = quote_idx + 1
                                break
                if self.capture_start_idx == -1:
                    return ""

            extracted_raw = self.buffer[self.capture_start_idx :]
            return self._decode_text_delta(extracted_raw)
        return token

    def _decode_text_delta(self, extracted_raw: str) -> str:
        """Incrementally decode a JSON string value without waiting for the full object."""
        out = []
        i = self.raw_cursor

        while i < len(extracted_raw):
            char = extracted_raw[i]

            if self.pending_escape:
                self.pending_escape += char
                if self.pending_escape.startswith("\\u"):
                    if len(self.pending_escape) < 6:
                        i += 1
                        continue
                    try:
                        out.append(chr(int(self.pending_escape[2:6], 16)))
                    except ValueError:
                        out.append(self.pending_escape)
                    self.pending_escape = ""
                    i += 1
                    continue

                escape_char = self.pending_escape[1]
                escape_map = {
                    '"': '"',
                    "\\": "\\",
                    "/": "/",
                    "b": "\b",
                    "f": "\f",
                    "n": "\n",
                    "r": "\r",
                    "t": "\t",
                }
                out.append(escape_map.get(escape_char, self.pending_escape))
                self.pending_escape = ""
                i += 1
                continue

            if char == "\\":
                self.pending_escape = "\\"
                i += 1
                continue
            if char == '"':
                self.capture_done = True
                i += 1
                break

            out.append(char)
            i += 1

        self.raw_cursor = i
        return "".join(out)


# --- Helper functions ---


def _extract_stream_token_content(chunk: Any) -> str:
    """Extract text content from a LangChain stream chunk."""
    if chunk is None:
        return ""
    if isinstance(chunk, str):
        return chunk
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    if isinstance(chunk, dict):
        dict_content = chunk.get("content")
        if isinstance(dict_content, str):
            return dict_content
    return ""


def _extract_stream_context(event: dict) -> list:
    """Extract retrieved video context list from an event payload."""
    data = event.get("data", {})
    output = data.get("output")
    if not output:
        return []
    if isinstance(output, str) and output.startswith("["):
        try:
            parsed = json_lib.loads(output)
            if (
                isinstance(parsed, list)
                and len(parsed) > 0
                and isinstance(parsed[0], dict)
                and ("page_content" in parsed[0] or "content" in parsed[0])
            ):
                return parsed
            return []
        except Exception:
            return []
    return []


def _looks_like_json_fragment(token: str) -> bool:
    """Detect JSON/metadata fragment tokens so they are not streamed to the UI."""
    stripped = (token or "").strip()
    if not stripped:
        return True

    # Structural tokens or common metadata keys
    if stripped in {"{", "}", "[", "]", ",", ":", '"'}:
        return True
    if all(c in '{}[],:"\n\t ' for c in stripped):
        return True
    if re.search(
        r'"(text|video_url|title|filename|start_timestamp|end_timestamp|confidence|type|quizzes|math_data|goal|steps)"\s*:',
        stripped,
    ):
        return True

    return False


def _split_stream_token(token: str, max_chars: int = 24) -> List[str]:
    """Split large tokens into smaller chunks for smoother UI rendering."""
    if len(token) <= max_chars:
        return [token]

    chunks = []
    current = ""
    for part in re.split(r"(\s+)", token):
        if len(current) + len(part) > max_chars and current:
            chunks.append(current)
            current = part
        else:
            current += part

    if current:
        chunks.append(current)
    return chunks


async def _yield_token_events(
    token: str, on_first_visible: Callable[[], None] | None = None
) -> AsyncGenerator[str, None]:
    """Yield SSE token events in small chunks to avoid large bursts reaching the browser."""
    for chunk in _split_stream_token(token):
        if on_first_visible is not None and chunk.strip():
            on_first_visible()
            on_first_visible = None
        yield f"data: {json_lib.dumps({'type': 'token', 'content': chunk})}\n\n"
        await asyncio.sleep(0)

def _token_count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _extract_usage_metadata(output: Any) -> dict[str, int]:
    usage = getattr(output, "usage_metadata", None)
    if not isinstance(usage, dict):
        response_metadata = getattr(output, "response_metadata", {}) or {}
        usage = response_metadata.get("token_usage")
    if not isinstance(usage, dict):
        return {}

    input_tokens = _token_count(
        usage.get("input_tokens", usage.get("prompt_tokens", 0))
    )
    output_tokens = _token_count(
        usage.get("output_tokens", usage.get("completion_tokens", 0))
    )
    total_tokens = max(
        _token_count(usage.get("total_tokens")),
        input_tokens + output_tokens,
    )
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }

@contextmanager
def _request_stage(client: Any, name: str):
    observation = (
        client.start_as_current_observation(as_type="span", name=name)
        if client is not None
        else nullcontext()
    )
    with measure_chat_stage(name):
        with observation:
            yield




# --- Core Service Logic ---
@dataclass(slots=True)
class _StreamTelemetry:
    started: float = field(default_factory=time.perf_counter)
    route: str = "unknown"
    cache: str = "disabled"
    outcome: str = "error"
    response_type: str = "error"
    answer_chars: int = 0
    citation_count: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    llm_total_tokens: int = 0
    llm_generation_count: int = 0
    unpriced_external_calls: int = 0
    seen_model_run_ids: set[str] = field(default_factory=set)
    seen_unpriced_run_ids: set[str] = field(default_factory=set)
    first_token_recorded: bool = False
    response: dict | None = None

    def mark_first_visible(self) -> None:
        if self.first_token_recorded:
            return
        self.first_token_recorded = True
        CHAT_TTFT.labels(route=self.route, cache=self.cache).observe(
            time.perf_counter() - self.started
        )

    def complete(self, response: dict) -> None:
        self.response = response
        response_type = response.get("type", "error")
        self.response_type = (
            response_type
            if response_type in {"rag", "quiz", "math", "coding", "direct", "error"}
            else "error"
        )
        text = response.get("text")
        citations = response.get("video_url")
        self.answer_chars = len(text) if isinstance(text, str) else 0
        self.citation_count = len(citations) if isinstance(citations, list) else 0
        self.outcome = "error" if self.response_type == "error" else "success"

    def record_model_usage(self, event: dict) -> None:
        run_id = str(event.get("run_id") or "")
        if not run_id or run_id in self.seen_model_run_ids:
            return
        usage = _extract_usage_metadata(event.get("data", {}).get("output"))
        if not usage:
            return
        self.seen_model_run_ids.add(run_id)
        self.llm_input_tokens += usage["input_tokens"]
        self.llm_output_tokens += usage["output_tokens"]
        self.llm_total_tokens += usage["total_tokens"]
        self.llm_generation_count += 1

    def record_unpriced_call(self, event: dict) -> None:
        run_id = str(event.get("run_id") or "")
        if not run_id or run_id in self.seen_unpriced_run_ids:
            return
        self.seen_unpriced_run_ids.add(run_id)
        self.unpriced_external_calls += 1




class _ChatTurnError(Exception):
    """Chat turn error that can be surfaced directly to the user."""


def _saved_turn_entry(
    db: Session, user_id: Any, session_id: str, turn_id: str, user_message: str,
) -> tuple[dict, uuid.UUID] | None:
    rows = db.query(ChatHistory).filter(
        ChatHistory.user_id == user_id,
        ChatHistory.session_id == session_id,
        ChatHistory.turn_id == turn_id,
    ).all()
    if not rows:
        return None

    messages = {row.role: row for row in rows}
    if messages["user"].content != user_message:
        raise _ChatTurnError("This turn ID has already been used for a different question.")
    assistant = messages["assistant"]
    return assistant.metadata_json or {}, assistant.id


def _saved_turn_response(
    db: Session, user_id: Any, session_id: str, turn_id: str, user_message: str,
) -> dict | None:
    entry = _saved_turn_entry(db, user_id, session_id, turn_id, user_message)
    return entry[0] if entry is not None else None


async def _run_db(operation, *args):
    work = asyncio.create_task(asyncio.to_thread(operation, *args))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        # Wait for the worker to stop using the session before rolling back or closing it.
        with CancelScope(shield=True):
            completion = asyncio.gather(work, return_exceptions=True)
            while not completion.done():
                try:
                    await asyncio.shield(completion)
                except asyncio.CancelledError:
                    continue
        raise


def _history_content(message: ChatHistory) -> str:
    """Return the message text, plus the quiz a combined answer keeps outside its text."""
    response = getattr(message, "metadata_json", None) or {}
    if response.get("type") != "rag" or not response.get("quizzes"):
        return message.content
    quiz = [
        {key: question[key] for key in ("question", "options", "correct_answer") if key in question}
        for question in response["quizzes"]
    ]
    return f"{message.content}\n\nQuiz: {json_lib.dumps(quiz, ensure_ascii=False)}"


def _load_stream_turn(
    db: Session, user_id: Any, session_id: str, turn_id: str | None, user_message: str,
) -> tuple[tuple[dict, uuid.UUID] | None, list[HumanMessage | AIMessage], uuid.UUID | None]:
    saved = (
        _saved_turn_entry(db, user_id, session_id, turn_id, user_message) if turn_id is not None else None
    )
    messages = []
    previous_message_id = None
    if saved is None:
        history = get_chat_history(db, user_id, session_id, limit=max(1, MAX_HISTORY_MESSAGES))
        previous_message_id = history[-1].id if history else None
        messages = [
            HumanMessage(content=msg.content) if msg.role == "user" else AIMessage(content=_history_content(msg))
            for msg in history[:MAX_HISTORY_MESSAGES]
        ]
        messages.append(HumanMessage(content=user_message))
    db.rollback()
    return saved, messages, previous_message_id


def _lock_chat_writes(db: Session, user_id: Any) -> None:
    # Serialize save and delete operations in short transactions, including across workers.
    db.query(User.id).filter(User.id == user_id).with_for_update(key_share=True).first()


def _save_completed_turn(
    db: Session,
    user_id: Any,
    session_id: str,
    turn_id: str | None,
    user_message: str,
    response: dict,
    route: str,
    previous_message_id: uuid.UUID | None,
    trace_id: str | None = None,
) -> tuple[dict, bool, uuid.UUID]:
    _lock_chat_writes(db, user_id)
    if previous_message_id is not None and db.query(ChatHistory.id).filter(
        ChatHistory.id == previous_message_id,
    ).first() is None:
        raise _ChatTurnError("Conversation has been deleted.")

    # Save both messages in one short transaction so retries never leave duplicate questions.
    completed_at = datetime.now(timezone.utc)
    assistant_message_id = uuid.uuid4()
    stored_trace_id = trace_id if isinstance(trace_id, str) and trace_id else None
    db.add(ChatHistory(
        user_id=user_id, session_id=session_id, turn_id=turn_id,
        role="user", content=user_message, created_at=completed_at,
    ))
    db.add(ChatHistory(
        id=assistant_message_id,
        user_id=user_id, session_id=session_id, turn_id=turn_id,
        role="assistant", content=response["text"], agent_type=route,
        trace_id=stored_trace_id,
        metadata_json=response, created_at=completed_at + timedelta(microseconds=1),
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if turn_id is not None:
            saved = _saved_turn_entry(db, user_id, session_id, turn_id, user_message)
            db.rollback()
            if saved is not None:
                return saved[0], False, saved[1]
        raise
    return response, True, assistant_message_id


def _success_frames(
    telemetry: _StreamTelemetry,
    trace_client: Any | None,
    session_id: str,
    response: dict,
    message_id: uuid.UUID,
) -> Iterator[str]:
    if not _has_answer(response):
        raise _ChatTurnError("Did not receive a valid response from the AI. Please try again.")
    telemetry.complete(response)
    payload = {
        "type": "metadata",
        "conversation_id": session_id,
        "response": response,
        "message_id": str(message_id),
    }
    with _request_stage(trace_client, "sse_finalize"):
        yield f"data: {json_lib.dumps(payload)}\n\n"
        yield "data: [DONE]\n\n"


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_nonblank(value: Any) -> bool:
    return isinstance(value, str) and has_visible_text(value)


def _is_math_data(data: Any) -> bool:
    if not isinstance(data, dict) or not _is_nonblank(data.get("goal")):
        return False
    steps = data.get("steps")
    verification = data.get("verification")
    return (
        isinstance(steps, list)
        and bool(steps)
        and all(
            isinstance(step, dict) and isinstance(step.get("title"), str) and _is_nonblank(step.get("content"))
            for step in steps
        )
        and isinstance(verification, dict)
        and verification.get("status") in ("success", "warning", "error")
        and isinstance(verification.get("details"), str)
    )


def _has_answer(response: Any) -> bool:
    if not isinstance(response, dict):
        return False
    kind = response.get("type")
    text = response.get("text")
    if kind not in ("rag", "quiz", "math", "coding", "direct") or not _is_nonblank(text):
        return False

    urls = response.get("video_url", [])
    if not _is_string_list(urls):
        return False
    for key in ("title", "filename", "start_timestamp", "end_timestamp", "confidence"):
        values = response.get(key, [])
        if not _is_string_list(values) or len(values) != len(urls):
            return False
    if any(level not in ("high", "medium", "low", "zero") for level in response.get("confidence", [])):
        return False

    if kind == "math":
        return _is_math_data(response.get("math_data"))
    if kind == "quiz":
        quizzes = response.get("quizzes")
        return isinstance(quizzes, list) and bool(quizzes) and all(map(normalize_quiz_question, quizzes))
    if kind == "rag":
        quizzes = response.get("quizzes", [])
        return (
            isinstance(quizzes, list) and all(map(normalize_quiz_question, quizzes))
            and all(url == "" or normalize_source_url(url) for url in urls)
        )
    return True


def _is_shareable_rag_answer(response: Any) -> bool:
    return (
        _has_answer(response)
        and response["type"] == "rag"
        and bool(confidence := response.get("confidence"))
        and "zero" not in confidence
    )


async def _generate_chat_stream(
    db: Session,
    user_id: Any,
    session_id: str,
    user_message: str,
    redis_client: Optional[redis.Redis],
    telemetry: _StreamTelemetry,
    callbacks: list,
    trace_client: Any | None,
    turn_id: str | None,
    trace_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """Load history, stream response, and persist both Q&A messages before reporting success."""
    with _request_stage(trace_client, "history_load"):
        saved, langchain_messages, previous_message_id = await _run_db(
            _load_stream_turn, db, user_id, session_id, turn_id, user_message,
        )

    if saved is not None:
        for frame in _success_frames(telemetry, trace_client, session_id, saved[0], saved[1]):
            yield frame
        return

    cache_scope = None
    cache_provider = None
    cached_resp = None
    query_vector = None
    shared_key = None
    # When history loading is disabled, a single message in the workflow cannot prove this is a first turn.
    if (
        SHARED_ANSWER_CACHE_ENABLED and redis_client
        and MAX_HISTORY_MESSAGES > 0 and len(langchain_messages) == 1
    ):
        try:
            with _request_stage(trace_client, "shared_answer_cache_get"):
                shared_key, shared_response = await asyncio.to_thread(get_shared_answer, redis_client, user_message)
            if shared_key:
                telemetry.cache = "miss"
            if _is_shareable_rag_answer(shared_response):
                shared_response["metadata"] = {"cache_hit": True, "cache_hit_type": "shared_exact"}
                cached_resp = shared_response
        except Exception as error:
            logger.warning("Failed to read shared answer cache (%s)", type(error).__name__)

    with _request_stage(trace_client, "semantic_cache_get"):
        if cached_resp is None and SEMANTIC_CACHE_ENABLED and redis_client:
            cache_scope = conversation_cache_scope(user_id, session_id, langchain_messages[:-1])
            if cache_scope:
                telemetry.cache = "miss"
                try:
                    cache_provider = await asyncio.to_thread(SemanticCache, redis_client)
                    cached_resp, query_vector = await cache_provider.get(user_message, scope=cache_scope)
                except Exception as error:
                    logger.warning("Unable to use semantic cache (%s)", type(error).__name__)
                    cache_provider = None

    if _has_answer(cached_resp):
        telemetry.cache = "hit"
        telemetry.route = "cache"
        yield f"data: {json_lib.dumps({'type': 'status', 'status': '✨ Synthesizing a relevant answer...'})}\n\n"

        full_text = cached_resp.get("text", "")
        await asyncio.sleep(0.12)
        for chunk in _split_stream_token(full_text, max_chars=18):
            if chunk.strip():
                telemetry.mark_first_visible()
            yield f"data: {json_lib.dumps({'type': 'token', 'content': chunk})}\n\n"
            await asyncio.sleep(0.018 if chunk.strip() else 0.006)

        with _request_stage(trace_client, "assistant_message_commit"):
            response, _, assistant_message_id = await _run_db(
                _save_completed_turn, db, user_id, session_id, turn_id, user_message, cached_resp, "cache", previous_message_id, trace_id,
            )
        for frame in _success_frames(telemetry, trace_client, session_id, response, assistant_message_id):
            yield frame
        return

    initial_state = {"messages": langchain_messages}
    cleaner = JsonStreamCleaner()

    STATUS_MAPPING = {
        "supervisor": "🤔 Analyzing your request...",
        "tutor": "📚 Retrieving knowledge from lectures...",
        "quiz": "📝 Generating quiz questions...",
        "coding": "💻 Processing coding logic...",
        "math": "🔢 Performing calculations...",
        "direct": "💬 Preparing response...",
        "planner": "🧭 Planning the answer...",
        "specialist": "👥 Specialists are working...",
        "synthesizer": "✍️ Combining the results...",
    }

    final_response = None

    async with aclosing(workflow.astream_events(
        initial_state,
        version="v2",
        config={
            # The supervisor's routing request bypasses these callbacks, so it counts as already used.
            "callbacks": callbacks + [ModelCallLimiter(MAX_MODEL_CALLS, used=1)],
            "run_name": "puq-chat-workflow",
        },
    )) as events:
        async for event in events:
            node_name = event.get("metadata", {}).get("langgraph_node", "")
            event_type = event.get("event")
            if event_type == "on_chat_model_end":
                telemetry.record_model_usage(event)
            if event_type == "on_chain_end" and event.get("name") == "jev_supervisor":
                telemetry.record_unpriced_call(event)
            if event_type == "on_chain_start" and node_name in {
                "tutor", "quiz", "coding", "math", "direct", "team"
            }:
                telemetry.route = node_name

            # Stream Status
            if event_type == "on_chain_start" and node_name in STATUS_MAPPING:
                yield f"data: {json_lib.dumps({'type': 'status', 'status': STATUS_MAPPING[node_name]})}\n\n"

            # Stream Context (Citations)
            if event_type == "on_custom_event" and event.get("name") == TEAM_CONTEXT_EVENT:
                yield f"data: {json_lib.dumps({'type': 'context', 'docs': event['data']})}\n\n"
            if (
                event_type == "on_chain_end" and event.get("name") == "retrieve_context"
                and "internal_query" not in event.get("tags", [])
            ):
                context_docs = _extract_stream_context(event)
                if context_docs:
                    yield f"data: {json_lib.dumps({'type': 'context', 'docs': context_docs})}\n\n"

            # Stream Tokens
            if event_type == "on_chat_model_stream":
                if node_name in ["supervisor", "agent"]:
                    continue

                tags = event.get("tags", [])
                # Stream tokens only from LLM calls tagged as final answers.
                # Internal nodes such as coding.generate/fix/explain produce intermediate data;
                # streaming them would leak raw code before the agent formats the final response.
                is_final_answer_stream = "final_answer" in tags or "final_answer_json" in tags
                if not is_final_answer_stream or "internal_query" in tags:
                    continue
                if node_name in {"tutor", "quiz", "coding", "math", "direct"}:
                    telemetry.route = node_name

                token_text = _extract_stream_token_content(
                    event.get("data", {}).get("chunk")
                )
                if token_text and node_name == "synthesizer":
                    # Plain Markdown: every token counts, including lone brackets and line breaks.
                    async for token_event in _yield_token_events(token_text, telemetry.mark_first_visible):
                        yield token_event
                elif token_text:
                    if "final_answer_json" not in tags and _looks_like_json_fragment(token_text):
                        continue
                    clean_token = cleaner.process_token(token_text)
                    if clean_token:
                        async for token_event in _yield_token_events(
                            clean_token, telemetry.mark_first_visible
                        ):
                            yield token_event

            # Capture Final Output of the winning node
            if event_type == "on_chain_end" and node_name in [
                "tutor",
                "math",
                "quiz",
                "coding",
                "direct",
                "team",
            ]:
                output = event.get("data", {}).get("output")
                if isinstance(output, dict) and "response" in output:
                    final_response = output.get("response")
                    telemetry.route = node_name

    if not _has_answer(final_response):
        if isinstance(final_response, dict) and final_response.get("type") == "error":
            message = final_response.get("text")
            if telemetry.route == "quiz" and message in QUIZ_INPUT_ERRORS.values():
                raise _ChatTurnError(message)
            raise _ChatTurnError("Error processing your question. Please try again.")
        raise _ChatTurnError("Did not receive a response from the AI. Please try again.")

    with _request_stage(trace_client, "assistant_message_commit"):
        response, saved, assistant_message_id = await _run_db(
            _save_completed_turn, db, user_id, session_id, turn_id, user_message, final_response, telemetry.route, previous_message_id, trace_id,
        )

    if (
        shared_key and redis_client and saved and telemetry.route == "tutor"
        and _is_shareable_rag_answer(response) and is_response_cacheable(user_message, response)
    ):
        try:
            with _request_stage(trace_client, "shared_answer_cache_set"):
                await asyncio.to_thread(set_shared_answer, redis_client, shared_key, response)
        except Exception as error:
            logger.warning("Failed to write shared answer cache (%s)", type(error).__name__)

    if cache_provider and cache_scope and query_vector is not None and saved:
        try:
            with _request_stage(trace_client, "semantic_cache_set"):
                await cache_provider.set(
                    user_message, response, scope=cache_scope, query_vector=query_vector,
                )
        except Exception as error:
            logger.warning("Unable to write to semantic cache (%s)", type(error).__name__)

    for frame in _success_frames(telemetry, trace_client, session_id, response, assistant_message_id):
        yield frame


async def generate_chat_stream(
    db: Session,
    user_id: Any,
    session_id: str,
    user_message: str,
    redis_client: Optional[redis.Redis] = None,
    *,
    turn_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """Maintain a single trace and metric set for one SSE turn, including cache hits or cancellations."""
    telemetry = _StreamTelemetry()
    request_id = str(uuid.uuid4())
    CHAT_ACTIVE.inc()
    try:
        client = get_langfuse_client()
        callbacks = [CallbackHandler()] if client is not None else []
        observation = (
            client.start_as_current_observation(as_type="span", name="chat_stream")
            if client is not None else nullcontext()
        )
        with observation as root:
            if root is not None and trace_content_enabled():
                root.update(input={"text": user_message})
            if client is not None:
                trace_session_id = hmac.new(
                    settings.require_jwt_secret().encode("utf-8"),
                    f"{user_id}:{session_id}".encode("utf-8"),
                    hashlib.sha256,
                ).hexdigest()
                attributes = propagate_attributes(
                    trace_name="puq-chat",
                    session_id=trace_session_id,
                    user_id=str(user_id),
                    metadata={"request_id": request_id},
                    tags=["chat"],
                )
            else:
                attributes = nullcontext()
            with attributes:
                try:
                    trace_id = getattr(root, "trace_id", None)
                    stream = _generate_chat_stream(
                        db,
                        user_id,
                        session_id,
                        user_message,
                        redis_client,
                        telemetry,
                        callbacks,
                        client,
                        turn_id,
                        trace_id=trace_id if isinstance(trace_id, str) and trace_id else None,
                    )
                    async with aclosing(stream):
                        async for frame in stream:
                            yield frame
                except (asyncio.CancelledError, GeneratorExit):
                    telemetry.outcome = "cancelled"
                    with CancelScope(shield=True):
                        try:
                            await _run_db(db.rollback)
                        except Exception as rollback_error:
                            logger.warning("Unable to roll back cancelled chat turn (%s)", type(rollback_error).__name__)
                    raise
                except Exception as error:
                    await _run_db(db.rollback)
                    if turn_id is not None and telemetry.response is None:
                        saved = None
                        try:
                            saved = await _run_db(
                                _saved_turn_entry, db, user_id, session_id, turn_id, user_message,
                            )
                        except _ChatTurnError as conflict:
                            error = conflict
                        except Exception as lookup_error:
                            logger.warning("Unable to read saved chat turn (%s)", type(lookup_error).__name__)
                        finally:
                            await _run_db(db.rollback)
                        if saved is not None and _has_answer(saved[0]):
                            for frame in _success_frames(telemetry, client, session_id, saved[0], saved[1]):
                                yield frame
                            return
                    telemetry.outcome = "error"
                    logger.error("Chat stream error (%s)", type(error).__name__)
                    message = (
                        str(error) if isinstance(error, _ChatTurnError)
                        else "Error processing your question. Please try again."
                    )
                    with _request_stage(client, "sse_finalize"):
                        yield f"data: {json_lib.dumps({'type': 'error', 'content': message})}\n\n"
                        yield "data: [DONE]\n\n"
                finally:
                    elapsed = time.perf_counter() - telemetry.started
                    CHAT_REQUESTS.labels(
                        route=telemetry.route,
                        outcome=telemetry.outcome,
                        cache=telemetry.cache,
                    ).inc()
                    CHAT_DURATION.labels(
                        route=telemetry.route,
                        outcome=telemetry.outcome,
                        cache=telemetry.cache,
                    ).observe(elapsed)
                    if root is not None:
                        root.update(metadata={
                            "route": telemetry.route,
                            "cache": telemetry.cache,
                            "outcome": telemetry.outcome,
                            "response_type": telemetry.response_type,
                            "answer_chars": telemetry.answer_chars,
                            "citation_count": telemetry.citation_count,
                            "llm_input_tokens": telemetry.llm_input_tokens,
                            "llm_output_tokens": telemetry.llm_output_tokens,
                            "llm_total_tokens": telemetry.llm_total_tokens,
                            "llm_generation_count": telemetry.llm_generation_count,
                            "unpriced_external_calls": telemetry.unpriced_external_calls,
                            "cost_coverage": (
                                "partial"
                                if telemetry.unpriced_external_calls
                                else (
                                    "full"
                                    if telemetry.llm_generation_count
                                    else "none"
                                )
                            ),
                        })
                        if trace_content_enabled() and telemetry.response is not None:
                            root.update(output={"text": telemetry.response.get("text", "")})
                    logger.info(
                        "chat_stream request_id=%s trace_id=%s route=%s cache=%s outcome=%s elapsed=%.3fs",
                        request_id, getattr(root, "trace_id", None), telemetry.route,
                        telemetry.cache, telemetry.outcome, elapsed,
                    )
    finally:
        CHAT_ACTIVE.dec()


def delete_chat_session(db: Session, user_id: Any, session_id: str) -> bool:
    """Delete messages and saved turns belonging to a user's conversation."""
    _lock_chat_writes(db, user_id)
    deleted = db.query(ChatHistory).filter(
        ChatHistory.user_id == user_id, ChatHistory.session_id == session_id,
    ).delete(synchronize_session=False)
    db.commit()
    return deleted > 0


def attach_feedback(db: Session, user_id: Any, history: List[ChatHistory]) -> List[ChatHistory]:
    """Attach the current user's saved feedback to loaded assistant messages."""
    assistant_ids = [row.id for row in history if row.role == "assistant"]
    feedback_by_message: dict[uuid.UUID, AnswerFeedback] = {}
    if assistant_ids:
        rows = (
            db.query(AnswerFeedback)
            .filter(
                AnswerFeedback.user_id == user_id,
                AnswerFeedback.message_id.in_(assistant_ids),
            )
            .all()
        )
        feedback_by_message = {row.message_id: row for row in rows}
    for row in history:
        setattr(row, "feedback", feedback_by_message.get(row.id))
    return history


def _get_owned_completed_answer(
    db: Session, user_id: Any, message_id: uuid.UUID
) -> ChatHistory | None:
    row = (
        db.query(ChatHistory)
        .filter(
            ChatHistory.id == message_id,
            ChatHistory.user_id == user_id,
            ChatHistory.role == "assistant",
        )
        .first()
    )
    if row is None or not _has_answer(row.metadata_json):
        return None
    return row


def upsert_answer_feedback(
    db: Session,
    user_id: Any,
    message_id: uuid.UUID,
    rating: str,
) -> tuple[AnswerFeedback, str | None] | None:
    """Create or update the user's rating for their own completed assistant answer."""
    _lock_chat_writes(db, user_id)
    message = _get_owned_completed_answer(db, user_id, message_id)
    if message is None:
        db.rollback()
        return None

    feedback = (
        db.query(AnswerFeedback)
        .filter(
            AnswerFeedback.user_id == user_id,
            AnswerFeedback.message_id == message.id,
        )
        .first()
    )
    if feedback is None:
        feedback = AnswerFeedback(
            user_id=user_id,
            message_id=message.id,
            rating=rating,
        )
        db.add(feedback)
    else:
        feedback.rating = rating
        feedback.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(feedback)
    return feedback, message.trace_id


def delete_answer_feedback(
    db: Session,
    user_id: Any,
    message_id: uuid.UUID,
) -> tuple[bool, uuid.UUID | None, str | None]:
    """Delete the user's rating for their own completed answer.

    Returns (answer_exists, deleted_feedback_id, trace_id).
    """
    _lock_chat_writes(db, user_id)
    message = _get_owned_completed_answer(db, user_id, message_id)
    if message is None:
        db.rollback()
        return False, None, None

    feedback = (
        db.query(AnswerFeedback)
        .filter(
            AnswerFeedback.user_id == user_id,
            AnswerFeedback.message_id == message.id,
        )
        .first()
    )
    feedback_id = feedback.id if feedback is not None else None
    if feedback is not None:
        db.delete(feedback)
    db.commit()
    return True, feedback_id, message.trace_id


def _load_feedback_rating(feedback_id: uuid.UUID) -> str | None:
    with SessionLocal() as db:
        return db.query(AnswerFeedback.rating).filter(AnswerFeedback.id == feedback_id).scalar()


def sync_answer_feedback(feedback_id: uuid.UUID, trace_id: str) -> None:
    """Make the Langfuse score match the saved rating, following changes made meanwhile."""
    rating = _load_feedback_rating(feedback_id)
    while sync_feedback_score(score_id=str(feedback_id), trace_id=trace_id, rating=rating):
        latest = _load_feedback_rating(feedback_id)
        if latest == rating:
            return
        rating = latest


def get_chat_history(
    db: Session, user_id: Any, session_id: Optional[str] = None, limit: int = 50
) -> List[ChatHistory]:
    """Fetch the newest page of a session and return messages in reading order."""
    if session_id is None:
        sessions = get_chat_sessions(db, user_id, limit=1)
        if not sessions:
            return []
        session_id = sessions[0]["session_id"]

    newest = (
        db.query(ChatHistory)
        .filter(ChatHistory.user_id == user_id, ChatHistory.session_id == session_id)
        .order_by(ChatHistory.created_at.desc(), ChatHistory.id.desc())
        .limit(limit)
        .all()
    )
    return list(reversed(newest))


def get_chat_sessions(
    db: Session, user_id: Any, limit: int = 20
) -> List[Dict[str, Any]]:
    """Fetch one title per session, ordered by most recent activity."""
    session = (
        db.query(
            ChatHistory.session_id,
            ChatHistory.content,
            ChatHistory.created_at,
            func.row_number().over(
                partition_by=ChatHistory.session_id,
                order_by=(ChatHistory.created_at, ChatHistory.id),
            ).label("message_number"),
            func.max(ChatHistory.created_at).over(
                partition_by=ChatHistory.session_id,
            ).label("last_message_at"),
        )
        .filter(ChatHistory.user_id == user_id)
        .subquery()
    )
    sessions = (
        db.query(session)
        .filter(session.c.message_number == 1)
        .order_by(session.c.last_message_at.desc(), session.c.session_id)
        .limit(limit)
        .all()
    )

    return [
        {
            "session_id": row.session_id,
            "title": row.content[:50] + ("..." if len(row.content) > 50 else ""),
            "created_at": row.created_at,
        }
        for row in sessions
    ]
