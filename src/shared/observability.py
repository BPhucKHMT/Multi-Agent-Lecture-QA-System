"""Langfuse configuration and telemetry privacy guardrails.

By default only metadata is exported; when PUQ_TRACE_CONTENT is enabled, only
the root chat span sends user questions and answers to Langfuse — child spans
never export content.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from langfuse import Langfuse
from langfuse.types import (
    MaskOtelSpansParams,
    MaskOtelSpansResult,
    OtelSpanPatch,
)


logger = logging.getLogger(__name__)


SAFE_ATTRIBUTES = frozenset(
    {
        "langfuse.observation.type",
        "langfuse.observation.level",
        "langfuse.observation.model.name",
        "langfuse.observation.usage_details",
        "langfuse.observation.cost_details",
        "langfuse.observation.completion_start_time",
        "langfuse.observation.metadata.model",
        "langfuse.observation.metadata.route",
        "langfuse.observation.metadata.response_type",
        "langfuse.observation.metadata.answer_chars",
        "langfuse.observation.metadata.citation_count",
        "langfuse.observation.metadata.llm_input_tokens",
        "langfuse.observation.metadata.llm_output_tokens",
        "langfuse.observation.metadata.llm_total_tokens",
        "langfuse.observation.metadata.llm_generation_count",
        "langfuse.observation.metadata.unpriced_external_calls",
        "langfuse.observation.metadata.query_count",
        "langfuse.observation.metadata.raw_docs",
        "langfuse.observation.metadata.capped_docs",
        "langfuse.observation.metadata.unique_docs",
        "langfuse.observation.metadata.rerank_input_docs",
        "langfuse.observation.metadata.rerank_output_docs",
        "langfuse.observation.metadata.context_chars",
        "langfuse.observation.metadata.cost_coverage",
        "langfuse.observation.metadata.expand_query",
        "langfuse.observation.metadata.rerank_backend",
        "langfuse.observation.metadata.outcome",
        "langfuse.observation.metadata.cache",
        "langfuse.trace.name",
        "langfuse.trace.tags",
        "langfuse.trace.metadata.request_id",
        "langfuse.environment",
        "langfuse.internal.as_root",
        "langfuse.internal.is_app_root",
        "user.id",
        "session.id",
    }
)

_TRACE_CONTENT_ATTRIBUTES = frozenset(
    {
        "langfuse.trace.output",
        "langfuse.observation.output",
        "langfuse.trace.input",
        "langfuse.observation.input",
    }
)
_ROOT_MARKER = "langfuse.internal.is_app_root"

_ALLOWED_ROUTES = frozenset(
    {"cache", "tutor", "quiz", "coding", "math", "direct", "unknown"}
)
_ALLOWED_CACHE = frozenset({"hit", "miss", "disabled"})
_ALLOWED_OUTCOMES = frozenset({"success", "error", "cancelled"})
_ALLOWED_RESPONSE_TYPES = frozenset(
    {"rag", "quiz", "math", "coding", "direct", "error"}
)
_COUNT_FIELDS = frozenset(
    {
        "answer_chars",
        "citation_count",
        "llm_input_tokens",
        "llm_output_tokens",
        "llm_total_tokens",
        "llm_generation_count",
        "unpriced_external_calls",
        "query_count",
        "raw_docs",
        "capped_docs",
        "unique_docs",
        "rerank_input_docs",
        "rerank_output_docs",
        "context_chars",
    }
)

# Redacts only credential/token values by field name or Bearer format. This regex
# does not detect arbitrary PII; enabling full output is not a PII policy.
_TOKEN_KEY_PATTERN = re.compile(
    r"""(?ix)(?P<prefix>['"]?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|
    id[_-]?token|auth[_-]?token|secret(?:[_-]?key)?|password|authorization)
    ['"]?\s*[:=]\s*['"]?)(?P<value>[^\s,}\]'" ]+)(?P<quote>['"]?)"""
)
_BEARER_PATTERN = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]+")
_INTERNAL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_SAFE_TEXT_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,256}$")

_LANGFUSE_CLIENT: Any = None
_CLIENT_LOCK = threading.Lock()




def _is_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"


def _credentials() -> tuple[str, str, str] | None:
    values = tuple(
        os.getenv(name, "").strip()
        for name in (
            "LANGFUSE_PUBLIC_KEY",
            "LANGFUSE_SECRET_KEY",
            "LANGFUSE_BASE_URL",
        )
    )
    return values if all(values) else None


def _is_configured() -> bool:
    return _is_enabled("LANGFUSE_TRACING_ENABLED") and _credentials() is not None




def trace_content_enabled() -> bool:
    """Return whether input/output content may be exported to Langfuse."""
    return _is_enabled("PUQ_TRACE_CONTENT") and _is_configured()


def get_langfuse_client() -> Langfuse | None:
    """Return the initialized singleton; never lazy-init the SDK."""
    return _LANGFUSE_CLIENT


def initialize_langfuse() -> Langfuse | None:
    """Initialize a single Langfuse client after checking opt-in and credentials."""
    global _LANGFUSE_CLIENT

    if _LANGFUSE_CLIENT is not None:
        return _LANGFUSE_CLIENT
    if not _is_configured():
        return None

    credentials = _credentials()
    if credentials is None:  # Extra guard in case env changes between reads.
        return None

    with _CLIENT_LOCK:
        if _LANGFUSE_CLIENT is not None:
            return _LANGFUSE_CLIENT
        try:
            public_key, secret_key, base_url = credentials
            _LANGFUSE_CLIENT = Langfuse(
                public_key=public_key,
                secret_key=secret_key,
                base_url=base_url.rstrip("/"),
                tracing_enabled=True,
                mask_otel_spans=mask_otel_spans,
            )
        except Exception:
            logger.exception("Failed to initialize Langfuse; continuing without telemetry")
            return None

    return _LANGFUSE_CLIENT


def shutdown_langfuse() -> None:
    """Close the client and clear the SDK singleton so lifespan can restart cleanly."""
    global _LANGFUSE_CLIENT

    with _CLIENT_LOCK:
        client = _LANGFUSE_CLIENT
        _LANGFUSE_CLIENT = None

    if client is None:
        return

    try:
        # SDK v4.15.6 lacks a public registry reset; use the pinned classmethod
        # via its private module. reset() closes and clears all instances in the
        # process, matching the app contract of owning a single Langfuse singleton.
        from langfuse._client.resource_manager import LangfuseResourceManager

        LangfuseResourceManager.reset()
    except Exception:
        try:
            client.shutdown()
        except Exception:
            logger.exception("Failed to shut down Langfuse client")


def _json_value(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _safe_text(value: Any, *, max_length: int = 256) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= max_length
        and bool(_SAFE_TEXT_PATTERN.fullmatch(value))
    )


def _safe_internal_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_INTERNAL_ID_PATTERN.fullmatch(value))


def _safe_json_numbers(value: Any, *, allow_float: bool) -> bool:
    value = _json_value(value)
    if not isinstance(value, dict) or not value:
        return False
    for key, item in value.items():
        if not isinstance(key, str) or not _safe_text(key, max_length=64):
            return False
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return False
        if not allow_float and not isinstance(item, int):
            return False
        if item < 0:
            return False
    return True


def _safe_attribute_value(key: str, value: Any) -> bool:
    """Validate metadata values at the export boundary rather than trusting key names alone."""
    if key == "langfuse.observation.type":
        return value in {
            "span",
            "generation",
            "agent",
            "chain",
            "tool",
            "retriever",
            "embedding",
            "evaluator",
            "guardrail",
            "event",
        }
    if key == "langfuse.observation.level":
        return value in {"DEBUG", "DEFAULT", "WARNING", "ERROR"}
    if key == "langfuse.observation.model.name":
        return _safe_text(value, max_length=128)
    if key == "langfuse.observation.usage_details":
        return _safe_json_numbers(value, allow_float=False)
    if key == "langfuse.observation.cost_details":
        return _safe_json_numbers(value, allow_float=True)
    if key == "langfuse.observation.completion_start_time":
        return _safe_text(value, max_length=64)
    if key.startswith("langfuse.observation.metadata."):
        field = key.rsplit(".", 1)[-1]
        parsed = _json_value(value)
        if field in _COUNT_FIELDS:
            return (
                isinstance(parsed, int)
                and not isinstance(parsed, bool)
                and 0 <= parsed <= 10_000_000
            )
        if field == "cost_coverage":
            return parsed in {"full", "partial", "none"}
        if field == "expand_query":
            return isinstance(parsed, bool)
        if field == "rerank_backend":
            return parsed in {
                "openvino",
                "onnx",
                "onnx_cuda",
                "tensorrt",
                "torch_fp16",
                "torch_bf16",
                "torch_cpu",
                "none",
            }
        if field == "model":
            return parsed == "jev-latest"
        if field == "route":
            return parsed in _ALLOWED_ROUTES
        if field == "cache":
            return parsed in _ALLOWED_CACHE
        if field == "outcome":
            return parsed in _ALLOWED_OUTCOMES
        if field == "response_type":
            return parsed in _ALLOWED_RESPONSE_TYPES
    if key == "langfuse.trace.name":
        return _safe_text(value, max_length=128)
    if key == "langfuse.trace.tags":
        parsed = _json_value(value)
        return isinstance(parsed, (list, tuple)) and all(
            _safe_text(item, max_length=64) for item in parsed
        )
    if key == "langfuse.trace.metadata.request_id":
        try:
            UUID(str(value))
        except (ValueError, TypeError, AttributeError):
            return False
        return True
    if key == "langfuse.environment":
        return _safe_text(value, max_length=64)
    if key in {"langfuse.internal.as_root", "langfuse.internal.is_app_root"}:
        return isinstance(value, bool)
    if key in {"user.id", "session.id"}:
        return _safe_internal_id(value)
    return False


def _mask_token_key_canaries(value: Any) -> Any:
    """Redact credentials/tokens by key; not a general-purpose PII filter."""
    if isinstance(value, str):
        value = _TOKEN_KEY_PATTERN.sub(
            lambda match: f"{match.group('prefix')}[REDACTED]{match.group('quote')}",
            value,
        )
        return _BEARER_PATTERN.sub(r"\1[REDACTED]", value)
    if isinstance(value, list):
        return [_mask_token_key_canaries(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_mask_token_key_canaries(item) for item in value)
    if isinstance(value, dict):
        return {
            key: "[REDACTED]"
            if isinstance(key, str)
            and re.search(
                r"(?i)(?:api[_-]?key|token|secret|password|authorization)", key
            )
            else _mask_token_key_canaries(item)
            for key, item in value.items()
        }
    return value


def mask_otel_spans(*, params: MaskOtelSpansParams) -> MaskOtelSpansResult:
    """Allowlist span attributes before the SDK exports an OTLP batch to Langfuse."""
    patches: dict[Any, OtelSpanPatch] = {}
    capture_content = trace_content_enabled()

    for identifier, span in params.spans.items():
        attributes = getattr(span, "attributes", {}) or {}
        is_root = attributes.get(_ROOT_MARKER) is True
        delete_attributes: list[str] = []
        set_attributes: dict[str, Any] = {}

        for key, value in attributes.items():
            if not isinstance(key, str):
                continue
            keep = key in SAFE_ATTRIBUTES and _safe_attribute_value(key, value)
            if capture_content and is_root and key in _TRACE_CONTENT_ATTRIBUTES:
                keep = True
                set_attributes[key] = _mask_token_key_canaries(value)
            if not keep:
                delete_attributes.append(key)
        if delete_attributes or set_attributes:
            patches[identifier] = OtelSpanPatch(
                delete_attributes=tuple(delete_attributes),
                set_attributes=set_attributes,
            )

    return MaskOtelSpansResult(span_patches=patches)

def feedback_score_id(user_id: str, message_id: str) -> str:
    """Return a deterministic, opaque Langfuse score ID for one user rating."""
    return str(uuid5(NAMESPACE_URL, f"puq-answer-feedback:{user_id}:{message_id}"))


def submit_feedback_score(
    *, trace_id: str, user_id: str, message_id: str, rating: str
) -> None:
    """Send or update a binary user feedback score without any free-text reason."""
    client = get_langfuse_client()
    if client is None or not _safe_internal_id(trace_id):
        return
    value = 1 if rating == "up" else (0 if rating == "down" else None)
    if value is None:
        return
    try:
        client.create_score(
            name="user_feedback",
            value=value,
            trace_id=trace_id,
            score_id=feedback_score_id(user_id, message_id),
            data_type="BOOLEAN",
        )
    except Exception as error:
        logger.warning(
            "Failed to submit Langfuse feedback score (%s)", type(error).__name__
        )


def delete_feedback_score(*, user_id: str, message_id: str) -> None:
    """Best-effort delete of a user feedback score in Langfuse."""
    client = get_langfuse_client()
    if client is None:
        return
    try:
        # shortcut: Langfuse create_score is buffered asynchronously, so an immediate delete may see 404 before flush; upgrade if the SDK adds queued score-delete events.
        client.api.legacy.score_v1.delete(
            score_id=feedback_score_id(user_id, message_id)
        )
    except Exception as error:
        if getattr(error, "status_code", None) == 404:
            return
        logger.warning(
            "Failed to delete Langfuse feedback score (%s)", type(error).__name__
        )


__all__ = [
    "SAFE_ATTRIBUTES",
    "delete_feedback_score",
    "feedback_score_id",
    "get_langfuse_client",
    "initialize_langfuse",
    "mask_otel_spans",
    "shutdown_langfuse",
    "submit_feedback_score",
    "trace_content_enabled",
]
