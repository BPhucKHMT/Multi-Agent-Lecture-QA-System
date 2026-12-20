"""Shared Prometheus metrics for the API process."""

import logging
from contextlib import contextmanager
from time import perf_counter

from prometheus_client import Counter, Gauge, Histogram


# Shared latency histogram buckets include long upper bounds so slow requests are not truncated.
_DURATION_BUCKETS = (
    0.05,
    0.1,
    0.25,
    0.5,
    1,
    2,
    5,
    10,
    15,
    30,
    60,
    120,
    300,
    600,
)
_TTFT_BUCKETS = (
    0.05,
    0.1,
    0.25,
    0.5,
    1,
    2,
    5,
    10,
    30,
    60,
    120,
    300,
    600,
)

CHAT_REQUESTS = Counter(
    "puq_chat_requests_total",
    "Completed chat turns",
    labelnames=("route", "outcome", "cache"),
)
CHAT_DURATION = Histogram(
    "puq_chat_duration_seconds",
    "Chat turn processing duration",
    labelnames=("route", "outcome", "cache"),
    buckets=_DURATION_BUCKETS,
)
CHAT_TTFT = Histogram(
    "puq_chat_ttft_seconds",
    "Time to first visible answer token",
    labelnames=("route", "cache"),
    buckets=_TTFT_BUCKETS,
)
CHAT_ACTIVE = Gauge("puq_chat_active", "Active chat streams")
CHAT_STAGE_DURATION = Histogram(
    "puq_chat_stage_duration_seconds",
    "Duration of chat stream stages outside LangGraph",
    labelnames=("stage", "outcome"),
    buckets=_DURATION_BUCKETS,
)

JEV_REQUESTS = Counter(
    "puq_jev_requests_total",
    "Jev call count",
    labelnames=("outcome",),
)
JEV_DURATION = Histogram(
    "puq_jev_duration_seconds",
    "Jev call duration",
    labelnames=("outcome",),
    buckets=_DURATION_BUCKETS,
)
SUPERVISOR_FALLBACKS = Counter(
    "puq_supervisor_fallbacks_total",
    "Supervisor fallbacks to Luna",
    labelnames=("reason",),
)
AGENT_NODE_DURATION = Histogram(
    "puq_agent_node_duration_seconds",
    "Agent node processing duration",
    labelnames=("node", "outcome"),
    buckets=_DURATION_BUCKETS,
)
RAG_STAGE_DURATION = Histogram(
    "puq_rag_stage_duration_seconds",
    "RAG stage processing duration",
    labelnames=("stage", "outcome"),
    buckets=_DURATION_BUCKETS,
)
RAG_QUERY_EXPANSION_DECISIONS = Counter(
    "puq_rag_query_expansion_decisions_total",
    "Decisions to run or skip query expansion",
    labelnames=("decision",),
)
RAG_RERANK_INPUT_DOCUMENTS = Histogram(
    "puq_rag_rerank_input_documents",
    "Documents passed into the reranker per query",
    labelnames=("backend",),
    buckets=(10, 16, 24, 32, 40, 48, 60, 80),
)
RAG_PREWARM_READY = Gauge(
    "puq_rag_prewarm_ready",
    "1 when local retrieval/reranker warm-up has completed",
)


@contextmanager
def measure_chat_stage(stage: str):
    started = perf_counter()
    outcome = "error"
    try:
        yield
        outcome = "success"
    finally:
        try:
            CHAT_STAGE_DURATION.labels(stage=stage, outcome=outcome).observe(
                perf_counter() - started
            )
        except Exception as error:
            logging.getLogger(__name__).warning(
                "Failed to record chat metric (%s)", type(error).__name__
            )


@contextmanager
def measure_rag_stage(stage: str):
    """Measure RAG stage duration for Prometheus without creating a Langfuse span."""
    started = perf_counter()
    outcome = "error"
    try:
        yield
        outcome = "success"
    finally:
        try:
            RAG_STAGE_DURATION.labels(stage=stage, outcome=outcome).observe(
                perf_counter() - started
            )
        except Exception as error:
            logging.getLogger(__name__).warning(
                "Failed to record RAG metric (%s)", type(error).__name__
            )


__all__ = [
    "CHAT_REQUESTS",
    "CHAT_DURATION",
    "CHAT_TTFT",
    "CHAT_ACTIVE",
    "JEV_REQUESTS",
    "JEV_DURATION",
    "SUPERVISOR_FALLBACKS",
    "AGENT_NODE_DURATION",
    "RAG_STAGE_DURATION",
    "RAG_QUERY_EXPANSION_DECISIONS",
    "RAG_RERANK_INPUT_DOCUMENTS",
    "RAG_PREWARM_READY",
    "CHAT_STAGE_DURATION",
    "measure_chat_stage",
    "measure_rag_stage",
]
