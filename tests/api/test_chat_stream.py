import asyncio
import json
import os
import sys
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import numpy as np
from pathlib import Path
import pytest
from prometheus_client import REGISTRY
from langchain_core.messages import AIMessage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))
from src.shared import metrics as shared_metrics

from backend.app.services import chat as chat_service
from backend.app.core.cache import semantic as semantic_cache_module
from backend.app.models.user import ChatHistory
from backend.app.core.cache.semantic import (
    SemanticCache,
    should_use_candidate,
    is_response_cacheable,
    is_cache_lookup_allowed,
    normalize_query,
    same_intent,
)


class _MockQuery:
    def __init__(self, results=None):
        self.results = results or []

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, limit):
        return _MockQuery(list(reversed(self.results))[:limit])

    def all(self):
        return self.results

    def with_for_update(self, **kwargs):
        return self

    def first(self):
        return next(iter(self.results), None)


class _MockDBSession:
    def __init__(self, query_results=None):
        self.query_results = query_results or []
        self.added_items = []
        self.committed = False

    def query(self, model):
        return _MockQuery(self.query_results)

    def add(self, item):
        self.added_items.append(item)

    def commit(self):
        self.committed = True

    def rollback(self):
        pass


async def _collect_stream(gen):
    chunks = []
    async for item in gen:
        chunks.append(item)
    return chunks

def test_stream_telemetry_deduplicates_model_usage_by_run_id():
    telemetry = chat_service._StreamTelemetry()
    first = {
        "run_id": "generation-1",
        "data": {
            "output": AIMessage(
                content="answer",
                usage_metadata={
                    "input_tokens": 120,
                    "output_tokens": 30,
                    "total_tokens": 150,
                },
            )
        },
    }
    duplicate = dict(first)
    second = {
        "run_id": "generation-2",
        "data": {
            "output": AIMessage(
                content="internal",
                usage_metadata={
                    "input_tokens": 20,
                    "output_tokens": 5,
                    "total_tokens": 25,
                },
            )
        },
    }

    telemetry.record_model_usage(first)
    telemetry.record_model_usage(duplicate)
    telemetry.record_model_usage(second)

    assert telemetry.llm_input_tokens == 140
    assert telemetry.llm_output_tokens == 35
    assert telemetry.llm_total_tokens == 175
    assert telemetry.llm_generation_count == 2


def test_usage_metadata_is_fail_safe_and_preserves_total_invariant():
    malformed = SimpleNamespace(
        usage_metadata={
            "input_tokens": "invalid",
            "output_tokens": None,
            "total_tokens": -3,
        }
    )
    missing_total = SimpleNamespace(
        usage_metadata={
            "input_tokens": 20,
            "output_tokens": 5,
            "total_tokens": 0,
        }
    )

    assert chat_service._extract_usage_metadata(malformed) == {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
    }
    assert chat_service._extract_usage_metadata(missing_total) == {
        "input_tokens": 20,
        "output_tokens": 5,
        "total_tokens": 25,
    }



def test_chat_stage_metric_failure_does_not_break_request(monkeypatch):
    class BrokenMetric:
        def labels(self, **_labels):
            return self

        def observe(self, _value):
            raise RuntimeError("metrics unavailable")

    monkeypatch.setattr(shared_metrics, "CHAT_STAGE_DURATION", BrokenMetric())

    with shared_metrics.measure_chat_stage("history_load"):
        pass

def test_semantic_cache_get_keeps_event_loop_responsive():
    cache = SemanticCache.__new__(SemanticCache)
    started = threading.Event()
    release = threading.Event()

    def blocking_get(_prompt, _scope):
        started.set()
        release.wait(timeout=1)
        return {"text": "cached"}, None

    cache._get_sync = blocking_get

    async def exercise():
        lookup = asyncio.create_task(cache.get("query", scope="fixture-scope"))
        await asyncio.sleep(0.01)
        assert started.is_set()
        assert not lookup.done()
        release.set()
        return await asyncio.wait_for(lookup, timeout=1)

    assert asyncio.run(exercise()) == ({"text": "cached"}, None)


@pytest.mark.parametrize("device", [None, "cpu", "cuda"])
def test_concurrent_semantic_cache_initialization_shares_embeddings(monkeypatch, device):
    ready = threading.Barrier(2)
    duplicate = threading.Event()
    instances = []

    def create_embeddings(**kwargs):
        if device is not None:
            assert kwargs["model_kwargs"] == {"device": device}
        instance = object()
        instances.append(instance)
        if len(instances) > 1:
            duplicate.set()
        duplicate.wait(0.2)
        return instance

    monkeypatch.setattr(semantic_cache_module, "_shared_embeddings", {}, raising=False)
    model_name = "text-embedding-fixture" if device is None else "local-fixture-model"
    monkeypatch.setattr(semantic_cache_module.settings, "SEMANTIC_CACHE_EMBEDDING_MODEL", model_name)
    if device is None:
        monkeypatch.setattr(semantic_cache_module, "OpenAIEmbeddings", create_embeddings)
    else:
        import torch
        from langchain_community import embeddings

        monkeypatch.setattr(torch.cuda, "is_available", lambda: device == "cuda")
        monkeypatch.setattr(embeddings, "HuggingFaceEmbeddings", create_embeddings)

    def construct_cache(_):
        ready.wait(timeout=2)
        return SemanticCache(object())

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(construct_cache, range(2))

    assert instances == [first.embeddings]
    assert second.embeddings is first.embeddings


class _BrokenWorkflow:
    async def astream_events(self, *_args, **_kwargs):
        raise RuntimeError("secret-token-canary")
        yield  # pragma: no cover

    async def ainvoke(self, *_args, **_kwargs):
        return {"response": {"text": "fallback"}}


class _SingleRunWorkflow:
    def __init__(self):
        self.ainvoke_calls = 0

    async def astream_events(self, *_args, **_kwargs):
        class _Chunk:
            def __init__(self, content):
                self.content = content

        yield {
            "event": "on_chat_model_stream",
            "metadata": {"langgraph_node": "direct"},
            "tags": ["final_answer"],
            "data": {"chunk": _Chunk("Xin")},
        }
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": "direct"},
            "data": {
                "output": {
                    "response": {
                        "text": "Xin chao",
                        "video_url": [],
                        "title": [],
                        "filename": [],
                        "start_timestamp": [],
                        "end_timestamp": [],
                        "confidence": [],
                        "type": "direct",
                    }
                }
            },
        }

    async def ainvoke(self, *_args, **_kwargs):
        self.ainvoke_calls += 1
        raise AssertionError("ainvoke should not be called in streaming path")


class _EmptyResponseWorkflow:
    async def astream_events(self, *_args, **_kwargs):
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": "direct"},
            "data": {"output": {"response": {}}}
        }

    async def ainvoke(self, *_args, **_kwargs):
        return {"response": {}}


class _EmptyDirectPayloadWorkflow:
    async def astream_events(self, *_args, **_kwargs):
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": "direct"},
            "data": {
                "output": {
                    "response": {
                        "text": "   ",
                        "video_url": [],
                        "title": [],
                        "filename": [],
                        "start_timestamp": [],
                        "end_timestamp": [],
                        "confidence": [],
                        "type": "direct",
                    }
                }
            },
        }

    async def ainvoke(self, *_args, **_kwargs):
        return {"response": {"text": "unused"}}


class _CaptureHistoryWorkflow:
    def __init__(self):
        self.captured_message_count = None
        self.captured_messages = []

    @staticmethod
    def _extract_role(message):
        message_type = getattr(message, "type", "")
        if message_type == "human":
            return "user"
        if message_type == "ai":
            return "assistant"
        return message_type or message.__class__.__name__

    async def astream_events(self, initial_state, *_args, **_kwargs):
        messages = initial_state.get("messages", [])
        self.captured_message_count = len(messages)
        self.captured_messages = [
            {
                "role": self._extract_role(message),
                "content": getattr(message, "content", None),
            }
            for message in messages
        ]
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": "direct"},
            "data": {
                "output": {
                    "response": {
                        "text": "ok",
                        "video_url": [],
                        "title": [],
                        "filename": [],
                        "start_timestamp": [],
                        "end_timestamp": [],
                        "confidence": [],
                        "type": "direct",
                    }
                }
            },
        }

    async def ainvoke(self, *_args, **_kwargs):
        return {"response": {"text": "unused"}}


# --- Adapted Original Tests ---

def test_generate_stream_returns_error_metadata_when_streaming_fails(monkeypatch):
    monkeypatch.setattr(chat_service, "workflow", _BrokenWorkflow(), raising=False)
    db = _MockDBSession()

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(db, "user-1", "conv-1", "create cnn quiz")))
    payloads = [c for c in chunks if c.startswith("data: ") and c != "data: [DONE]\n\n"]

    assert payloads, "Expected at least one SSE payload"
    body = json.loads(payloads[-1][6:])
    assert body["type"] == "error"
    assert body["content"] == "Error processing your question. Please try again."
    assert chunks[-1] == "data: [DONE]\n\n"


def test_generate_stream_uses_single_workflow_execution(monkeypatch):
    workflow = _SingleRunWorkflow()
    monkeypatch.setattr(chat_service, "workflow", workflow, raising=False)
    db = _MockDBSession()

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(db, "user-1", "conv-1", "create cnn quiz")))
    payloads = [c for c in chunks if c.startswith("data: ") and c != "data: [DONE]\n\n"]

    assert payloads, "Expected at least one SSE payload"
    body = json.loads(payloads[-1][6:])
    assert body["type"] == "metadata"
    assert body["response"]["type"] == "direct"
    assert body["response"]["text"] == "Xin chao"
    assert workflow.ainvoke_calls == 0
    assert chunks[-1] == "data: [DONE]\n\n"

def test_generate_stream_records_history_stage_metric(monkeypatch):
    monkeypatch.setattr(chat_service, "workflow", _SingleRunWorkflow(), raising=False)
    labels = {"stage": "history_load", "outcome": "success"}
    before = REGISTRY.get_sample_value(
        "puq_chat_stage_duration_seconds_count", labels=labels
    ) or 0

    asyncio.run(
        _collect_stream(
            chat_service.generate_chat_stream(
                _MockDBSession(), "user-1", "conv-1", "create cnn quiz"
            )
        )
    )

    after = REGISTRY.get_sample_value(
        "puq_chat_stage_duration_seconds_count", labels=labels
    ) or 0
    assert after == before + 1


def test_generate_stream_emits_token_before_metadata(monkeypatch):
    workflow = _SingleRunWorkflow()
    monkeypatch.setattr(chat_service, "workflow", workflow, raising=False)
    db = _MockDBSession()

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(db, "user-1", "conv-1", "create cnn quiz")))
    payloads = [
        json.loads(c[6:])
        for c in chunks
        if c.startswith("data: ") and c != "data: [DONE]\n\n"
    ]

    assert payloads, "Expected SSE payloads"
    assert payloads[0]["type"] == "token"
    assert payloads[0]["content"] == "Xin"
    assert payloads[-1]["type"] == "metadata"
    assert payloads[-1]["response"]["type"] == "direct"


def test_generate_stream_returns_error_when_response_payload_is_empty(monkeypatch):
    monkeypatch.setattr(chat_service, "workflow", _EmptyResponseWorkflow(), raising=False)
    db = _MockDBSession()

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(db, "user-1", "conv-1", "create cnn quiz")))
    payloads = [c for c in chunks if c.startswith("data: ") and c != "data: [DONE]\n\n"]

    assert payloads, "Expected at least one SSE payload"
    body = json.loads(payloads[-1][6:])
    assert body["type"] == "error"
    assert "Did not receive a response from the AI" in body["content"]
    assert not db.added_items


def test_generate_stream_returns_error_when_direct_payload_text_is_empty(monkeypatch):
    monkeypatch.setattr(
        chat_service,
        "workflow",
        _EmptyDirectPayloadWorkflow(),
        raising=False,
    )
    db = _MockDBSession()

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(db, "user-1", "conv-1", "create cnn quiz")))
    payloads = [c for c in chunks if c.startswith("data: ") and c != "data: [DONE]\n\n"]

    assert payloads, "Expected at least one SSE payload"
    body = json.loads(payloads[-1][6:])
    assert body["type"] == "error"
    assert "Did not receive a response from the AI" in body["content"]
    assert not db.added_items


def test_generate_stream_caps_history_before_invoking_workflow(monkeypatch):
    workflow = _CaptureHistoryWorkflow()
    monkeypatch.setattr(chat_service, "workflow", workflow, raising=False)
    monkeypatch.setattr(chat_service, "MAX_HISTORY_MESSAGES", 4, raising=False)

    request_messages = []
    for i in range(12):
        role = "user" if i % 2 == 0 else "assistant"
        request_messages.append({"role": role, "content": f"msg-{i}"})

    db_history = [
        ChatHistory(user_id="user-1", session_id="conv-1", role=msg["role"], content=msg["content"])
        for msg in request_messages
    ]
    db = _MockDBSession(query_results=db_history)

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(db, "user-1", "conv-1", "new-msg")))
    assert chunks[-1] == "data: [DONE]\n\n"
    expected_messages = [
        {"role": "user", "content": "msg-8"},
        {"role": "assistant", "content": "msg-9"},
        {"role": "user", "content": "msg-10"},
        {"role": "assistant", "content": "msg-11"},
        {"role": "user", "content": "new-msg"},
    ]
    assert workflow.captured_message_count == len(expected_messages)
    assert workflow.captured_messages == expected_messages


# --- New Semantic Cache Verification Tests ---

def test_chat_stream_cache_hit_saves_user_and_assistant_to_db(monkeypatch):
    """Verify cache hit still persists both user and assistant messages to DB."""
    # Enable cache
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", True)

    cached_response = {
        "text": "This is a cached answer, returned quickly and accurately.",
        "type": "rag",
        "video_url": ["https://youtube.com/watch?v=abcdef123"],
        "title": ["RAG"],
        "filename": ["rag.json"],
        "start_timestamp": ["00:01"],
        "end_timestamp": ["00:10"],
        "confidence": ["high"],
    }

    class FakeSemanticCache:
        def __init__(self, client):
            self.client = client
        async def get(self, prompt, *, scope):
            return cached_response, None

    monkeypatch.setattr(chat_service, "SemanticCache", FakeSemanticCache)

    db = _MockDBSession()
    fake_redis = object()

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(
        db, "user-100", "session-200", "What is RAG?", redis_client=fake_redis
    )))

    # Verify DB stores both the user prompt and the cached assistant answer
    assert len(db.added_items) == 2
    user_msg, assistant_msg = db.added_items

    assert user_msg.role == "user"
    assert user_msg.content == "What is RAG?"

    assert user_msg.user_id == "user-100"
    assert user_msg.session_id == "session-200"

    assert assistant_msg.role == "assistant"
    assert assistant_msg.content == "This is a cached answer, returned quickly and accurately."
    assert assistant_msg.agent_type == "cache"
    assert assistant_msg.metadata_json == cached_response
    assert db.committed is True

    # Verify SSE events were emitted properly
    payloads = [json.loads(c[6:]) for c in chunks if c.startswith("data: ") and c != "data: [DONE]\n\n"]
    assert any(p.get("type") == "status" for p in payloads)
    assert any(p.get("type") == "token" for p in payloads)
    assert payloads[-1]["type"] == "metadata"
    assert payloads[-1]["response"]["text"] == "This is a cached answer, returned quickly and accurately."
    assert chunks[-1] == "data: [DONE]\n\n"

def test_semantic_cache_openai_embedding_records_usage_without_content(monkeypatch):
    recorded = {}

    class Observation:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def update(self, **kwargs):
            assert "input" not in kwargs
            assert "output" not in kwargs
            recorded["usage"] = kwargs["usage_details"]

    class Client:
        def start_as_current_observation(self, **kwargs):
            recorded["model"] = kwargs["model"]
            return Observation()

    class EmbeddingsClient:
        def create(self, *, input, model):
            assert input == ["private prompt"]
            assert model == "text-embedding-3-small"
            return SimpleNamespace(
                data=[SimpleNamespace(embedding=[0.1, 0.2, 0.3])],
                usage=SimpleNamespace(prompt_tokens=7, total_tokens=7),
            )

    class Embeddings:
        client = EmbeddingsClient()

    monkeypatch.setattr(
        semantic_cache_module,
        "get_langfuse_client",
        lambda: Client(),
    )
    cache = SemanticCache.__new__(SemanticCache)
    cache.model_name = "text-embedding-3-small"
    cache.embeddings = Embeddings()
    cache._uses_openai_embeddings = True

    vector = cache._embed("private prompt")

    assert vector.tolist() == pytest.approx([0.1, 0.2, 0.3])
    assert recorded["usage"] == {"input": 7, "total": 7}
    assert recorded["model"] == "text-embedding-3-small"


def test_semantic_cache_decision_logic():
    """Verify semantic cache decision logic (normalization, quality, intent, threshold)."""
    # 1. Prompt normalization
    assert normalize_query("  What   is RAG? ") == "what is rag?"

    # 2. Cache lookup rules
    assert not is_cache_lookup_allowed("rag").allowed  # Too short
    assert not is_cache_lookup_allowed("write code: ```python\nprint()```").allowed  # Contains code block
    assert not is_cache_lookup_allowed("explain more about the previous answer").allowed  # Context-dependent
    assert is_cache_lookup_allowed("What is RAG and how does it work?").allowed  # Valid

    # 3. Cacheable response quality rules
    assert not is_response_cacheable("What is RAG?", {"text": "System error", "type": "error"})
    assert not is_response_cacheable("What is RAG?", {"text": "Sorry, I could not find that in the lectures.", "type": "rag"})  # Suspected low quality
    assert is_response_cacheable("What is RAG?", {"text": "RAG stands for Retrieval-Augmented Generation, a technique combining retrieval...", "type": "rag"})

    vietnamese_question = "Mạng nơ-ron tích chập là gì?"
    assert not is_cache_lookup_allowed("Giải thích thêm về câu trên").allowed
    assert not is_cache_lookup_allowed("Tạo câu hỏi về CNN").allowed
    assert not is_response_cacheable(vietnamese_question, {"text": "Xin lỗi, không tìm thấy thông tin này trong bài giảng.", "type": "rag"})
    assert is_response_cacheable(vietnamese_question, {"text": "CNN dùng phép tích chập để trích xuất đặc trưng cục bộ của ảnh [0].", "type": "rag"})

    # 4. Intent matching
    assert same_intent("What is RAG?", "Define RAG?")
    assert not same_intent("Compare RAG and Fine-tuning", "What is RAG?")  # Compare vs Definition intent mismatch

    # 5. Similar candidate evaluation
    candidate = {
        "quality_status": "ok",
        "cacheable": True,
        "cache_scope": "fixture-scope",
        "response_text": "RAG stands for Retrieval-Augmented Generation...",
        "response_json": {"text": "RAG stands for Retrieval-Augmented Generation..."},
        "prompt": "What is RAG?",
        "similarity": 0.95,
    }

    # High similarity above threshold -> Hit
    decision = should_use_candidate("Explain to me what is RAG?", candidate, "fixture-scope")
    assert decision.hit is True
    assert decision.reason == "strong_semantic_hit"

    # Low similarity below threshold -> Miss
    low_sim_candidate = dict(candidate, similarity=0.80)
    decision = should_use_candidate("Explain to me what is RAG?", low_sim_candidate, "fixture-scope")
    assert decision.hit is False
    assert decision.reason == "below_vector_threshold"


def test_chat_stream_low_quality_response_not_cached(monkeypatch):
    """Verify error/low-quality responses are not cached in Redis."""
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", True)

    set_called = False
    class TrackingSemanticCache:
        def __init__(self, client):
            self.client = client
        async def get(self, prompt, *, scope):
            return None, np.ones(2, dtype=np.float32)
        async def set(self, prompt, response, *, scope, query_vector):
            nonlocal set_called
            set_called = True

    monkeypatch.setattr(chat_service, "SemanticCache", TrackingSemanticCache)

    # Mock workflow returning an overly short response (fails quality check)
    class LowQualityWorkflow:
        async def astream_events(self, *_args, **_kwargs):
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": "tutor"},
                "data": {
                    "output": {
                        "response": {
                            "text": "Short.",  # Too short (< 40 chars)
                            "type": "rag",
                        }
                    }
                },
            }

    monkeypatch.setattr(chat_service, "workflow", LowQualityWorkflow(), raising=False)

    db = _MockDBSession()
    fake_redis = object()

    # Run stream
    asyncio.run(_collect_stream(chat_service.generate_chat_stream(
        db, "user-100", "session-200", "What is RAG?", redis_client=fake_redis
    )))

    # Still persisted to DB normally
    assert len(db.added_items) == 2
    # Calls cache provider set (whose internal filter prevents writing to Redis)
    assert set_called is True

    # Test SemanticCache directly with a fake Redis client to confirm nothing is written
    redis_write_called = False
    class FakeRedisClient:
        def eval(self, *args):
            nonlocal redis_write_called
            redis_write_called = True
        def ft(self, *args, **kwargs):
            class FakeFt:
                def info(self):
                    pass
            return FakeFt()

    cache = SemanticCache.__new__(SemanticCache)
    cache.redis = FakeRedisClient()
    vector = np.ones(2, dtype=np.float32)
    # Short answer -> Not written
    cache.set_sync("What is RAG?", {"text": "Short.", "type": "rag"}, scope="fixture-scope", query_vector=vector)
    assert redis_write_called is False

    # Good answer -> Written
    cache.set_sync("Explain RAG in detail?", {
        "text": "RAG stands for Retrieval-Augmented Generation, combining external context retrieval with LLM generation.",
        "type": "rag"
    }, scope="fixture-scope", query_vector=vector)
    assert redis_write_called is True


def test_cancelled_stream_closes_request_without_done(monkeypatch):
    class CancelledWorkflow:
        async def astream_events(self, *_args, **_kwargs):
            yield {
                "event": "on_chain_start",
                "metadata": {"langgraph_node": "supervisor"},
            }
            raise asyncio.CancelledError()

    monkeypatch.setattr(chat_service, "workflow", CancelledWorkflow())
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", False)
    labels = {"route": "unknown", "outcome": "cancelled", "cache": "disabled"}
    before = REGISTRY.get_sample_value("puq_chat_requests_total", labels) or 0
    active_before = REGISTRY.get_sample_value("puq_chat_active") or 0
    chunks = []

    async def consume():
        async for chunk in chat_service.generate_chat_stream(
            _MockDBSession(), "user-1", "conv-1", "Explain CNN"
        ):
            chunks.append(chunk)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(consume())

    assert any('"type": "status"' in chunk for chunk in chunks)
    assert "data: [DONE]\n\n" not in chunks
    assert (REGISTRY.get_sample_value("puq_chat_requests_total", labels) or 0) == before + 1
    assert (REGISTRY.get_sample_value("puq_chat_active") or 0) == active_before


def test_cancelled_stream_waits_for_commit_before_session_cleanup(monkeypatch):
    class Workflow:
        async def astream_events(self, *_args, **_kwargs):
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": "direct"},
                "data": {"output": {"response": {"type": "direct", "text": "Answer"}}},
            }

    monkeypatch.setattr(chat_service, "workflow", Workflow())

    async def run():
        started = asyncio.Event()
        release = threading.Event()
        finished = threading.Event()
        loop = asyncio.get_running_loop()

        class DB(_MockDBSession):
            transaction_open = False

            def commit(self):
                self.transaction_open = True
                loop.call_soon_threadsafe(started.set)
                release.wait(timeout=2)
                finished.set()
                raise RuntimeError("fixture commit failure")

            def rollback(self):
                self.transaction_open = False

        db = DB()
        task = asyncio.create_task(_collect_stream(
            chat_service.generate_chat_stream(db, "user-1", "conv-1", "Question")
        ))
        try:
            await asyncio.wait_for(started.wait(), timeout=3)
            assert not finished.is_set()
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            release.set()
            (result,) = await asyncio.gather(task, return_exceptions=True)
        assert isinstance(result, asyncio.CancelledError)
        assert finished.is_set()
        assert not db.transaction_open

    asyncio.run(run())


def test_status_only_stream_does_not_record_first_answer_token(monkeypatch):
    class StatusOnlyWorkflow:
        async def astream_events(self, *_args, **_kwargs):
            yield {
                "event": "on_chain_start",
                "metadata": {"langgraph_node": "supervisor"},
            }
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": "direct"},
                "data": {"output": {"response": {
                    "text": "Hello", "type": "direct", "video_url": [],
                    "title": [], "filename": [], "start_timestamp": [],
                    "end_timestamp": [], "confidence": [],
                }}},
            }

    monkeypatch.setattr(chat_service, "workflow", StatusOnlyWorkflow())
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", False)
    labels = {"route": "direct", "cache": "disabled"}
    before = REGISTRY.get_sample_value("puq_chat_ttft_seconds_count", labels) or 0

    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(
        _MockDBSession(), "user-1", "conv-1", "Hello"
    )))

    assert chunks[-1] == "data: [DONE]\n\n"
    assert not any('"type": "token"' in chunk for chunk in chunks)
    assert (REGISTRY.get_sample_value("puq_chat_ttft_seconds_count", labels) or 0) == before


def test_metadata_only_trace_uses_stable_opaque_session_id(monkeypatch, jwt_secret):
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from src.shared.observability import mask_otel_spans

    monkeypatch.setenv("PUQ_TRACE_CONTENT", "false")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", False)
    monkeypatch.setattr(chat_service, "workflow", _SingleRunWorkflow())
    public_key = f"pk-{uuid.uuid4().hex}"
    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key=public_key,
        secret_key="sk-test",
        base_url="http://langfuse.test",
        tracer_provider=TracerProvider(),
        span_exporter=exporter,
        mask_otel_spans=mask_otel_spans,
        flush_at=1,
    )
    monkeypatch.setattr(chat_service, "get_langfuse_client", lambda: client)
    monkeypatch.setattr(chat_service, "CallbackHandler", lambda: CallbackHandler(public_key=public_key))

    try:
        for user in ("user-one", "user-one", "user-two"):
            asyncio.run(_collect_stream(chat_service.generate_chat_stream(
                _MockDBSession(), user, "secretAccount123", "Hello"
            )))
        client.flush()
        roots = [span for span in exporter.get_finished_spans() if span.name == "chat_stream"]
        assert len(roots) == 3
        session_ids = [span.attributes["session.id"] for span in roots]
        assert session_ids[0] == session_ids[1]
        assert session_ids[0] != session_ids[2]
        assert all(len(session_id) == 64 for session_id in session_ids)
        assert "secretAccount123" not in repr([dict(span.attributes) for span in roots])
    finally:
        client.shutdown()


_LECTURE_DOCS = [
    {
        "video_url": f"https://youtu.be/{name}", "title": name, "filename": f"{name}.txt",
        "start_timestamp": "00:00:01", "end_timestamp": "00:01:00", "content": f"about {name}",
    }
    for name in ("intro", "attention")
]


def _streaming_model(text):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

    return GenericFakeChatModel(messages=iter([AIMessage(content=text)] * 5))


def _use_fake_agents(monkeypatch, effort, route="AskTutor"):
    """Run the real workflow and team graphs with fake models and retrieval; count model calls."""
    from langchain_core.runnables import RunnableLambda
    from src.rag_core import lang_graph_rag, resource_manager
    from src.rag_core.agents import math as math_agent
    from src.rag_core.team import nodes

    async def route_with_jev(query, _history, _criteria):
        return {"name": route, "args": {"query": query, "expand_query": False}, "effort": effort}

    tutor_model = _streaming_model('{"text": "TUTOR_DRAFT [1]"}')
    math_model = _streaming_model(json.dumps({
        "text": "MATH_DRAFT", "goal": "scale", "steps": [{"title": "One", "content": "$x$"}],
    }))
    planner = _streaming_model(json.dumps({"tasks": [
        {"agent": "tutor", "query": "What is attention?", "label": "Theory"},
        {"agent": "math", "query": "Derive the scaling factor", "label": "Derivation"},
    ]}))
    writer = _streaming_model("## Answer\n\nAttention [1], then $\\sqrt{d_k}$.")

    class RagCore:
        async def get_context(self, *_args, **_kwargs):
            return json.dumps(_LECTURE_DOCS)

        def get_answer_chain(self):
            return RunnableLambda(lambda _: "prompt") | tutor_model.with_config(tags=["final_answer_json"])

    async def acquire(_getter):
        return RagCore()

    monkeypatch.setenv("AGENT_TEAM_ENABLED", "true")
    monkeypatch.setattr(lang_graph_rag, "route_with_jev", route_with_jev)
    monkeypatch.setattr(resource_manager, "acquire_resource", acquire)
    monkeypatch.setattr(math_agent, "get_llm", lambda: math_model)
    monkeypatch.setattr(nodes, "get_internal_llm", lambda: planner)
    monkeypatch.setattr(nodes, "get_llm", lambda: writer)
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", False)


def _stream_events(db):
    chunks = asyncio.run(_collect_stream(chat_service.generate_chat_stream(
        db, "user-1", "conv-1", "Explain attention, then derive the scaling factor",
    )))
    assert chunks[-1] == "data: [DONE]\n\n"
    return [json.loads(chunk[6:]) for chunk in chunks[:-1]]


def test_team_streams_only_the_combined_answer(monkeypatch):
    _use_fake_agents(monkeypatch, "team")
    db = _MockDBSession()
    labels = {"route": "team", "outcome": "success", "cache": "disabled"}
    before = REGISTRY.get_sample_value("puq_chat_requests_total", labels) or 0

    events = _stream_events(db)

    answer = "## Answer\n\nAttention [1], then $\\sqrt{d_k}$."
    assert "".join(event["content"] for event in events if event["type"] == "token") == answer
    assert "DRAFT" not in json.dumps(events)
    notice = "⚠️ Not verified: automated Python code execution verification is disabled."
    assert [event["docs"] for event in events if event["type"] == "context"] == [_LECTURE_DOCS]
    statuses = list(dict.fromkeys(event["status"] for event in events if event["type"] == "status"))
    assert statuses == [
        "🤔 Analyzing your request...", "🧭 Planning the answer...",
        "👥 Specialists are working...", "✍️ Combining the results...",
    ]
    response = events[-1]["response"]
    assert response["text"] == f"{answer}\n\n{notice}"
    assert response["type"] == "rag"
    assert response["title"] == ["intro", "attention"]
    assert [item.agent_type for item in db.added_items if item.role == "assistant"] == ["team"]
    assert REGISTRY.get_sample_value("puq_chat_requests_total", labels) == before + 1


def test_easy_question_keeps_the_single_agent_stream(monkeypatch):
    def run(enabled):
        _use_fake_agents(monkeypatch, "single")
        monkeypatch.setenv("AGENT_TEAM_ENABLED", enabled)
        events = _stream_events(_MockDBSession())
        events[-1].pop("message_id")
        return events

    events = run("true")

    assert events == run("false")
    assert "".join(event["content"] for event in events if event["type"] == "token") == "TUTOR_DRAFT [1]"
    assert [event["docs"] for event in events if event["type"] == "context"] == [_LECTURE_DOCS]
    assert "Planning" not in json.dumps(events)


def test_team_stops_at_the_model_call_limit(monkeypatch):
    _use_fake_agents(monkeypatch, "team")
    # Router, planner and both specialists fit; the synthesizer does not.
    from src.rag_core import lang_graph_rag

    monkeypatch.setattr(lang_graph_rag, "MAX_MODEL_CALLS", 4)
    db = _MockDBSession()

    events = _stream_events(db)

    assert events[-1] == {
        "type": "error", "content": "Error processing your question. Please try again.",
    }
    assert db.added_items == []


def test_closing_a_team_stream_cancels_the_specialists(monkeypatch):
    from src.rag_core.team import nodes

    _use_fake_agents(monkeypatch, "team")
    started, cancelled = [], []

    async def hang(payload):
        started.append(payload["task"]["agent"])
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(payload["task"]["agent"])
            raise

    monkeypatch.setattr(nodes, "_call_agent", hang)

    async def consume():
        stream = chat_service.generate_chat_stream(_MockDBSession(), "user-1", "conv-1", "Explain and derive")
        async for chunk in stream:
            if "Specialists" in chunk:
                while len(started) < 2:
                    await asyncio.sleep(0.01)
                break
        await stream.aclose()

    asyncio.run(asyncio.wait_for(consume(), timeout=5))

    assert sorted(cancelled) == ["math", "tutor"]


def test_partial_team_answer_is_not_cached():
    response = {"type": "rag", "text": "Attention weighs every token against every other token. [0]"}

    assert is_response_cacheable("Explain attention in transformers", response)
    assert not is_response_cacheable("Explain attention in transformers", {**response, "incomplete": True})


def test_follow_up_questions_can_refer_to_a_team_quiz():
    quiz = {"question": "What scales the scores?", "options": ["d_k", "n"], "correct_answer": "d_k"}
    row = ChatHistory(role="assistant", content="Attention.", metadata_json={"type": "rag", "quizzes": [quiz]})

    content = chat_service._history_content(row)

    assert content.startswith("Attention.") and "What scales the scores?" in content
    row.metadata_json = {"type": "quiz", "quizzes": [quiz]}
    assert chat_service._history_content(row) == "Attention."


def test_team_answer_with_an_invalid_quiz_is_rejected():
    response = {"type": "rag", "text": "Attention.", "quizzes": [{"question": "Q?", "options": ["A", "B"]}]}

    assert chat_service._has_answer(response)
    assert not chat_service._has_answer({**response, "quizzes": [{"question": "", "options": []}]})
