import asyncio
import logging
import os
import sys
import threading
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from prometheus_client import REGISTRY

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from backend.app import main
from src.rag_core import resource_manager
from src.rag_core.agents import tutor
from src.shared.metrics import RAG_PREWARM_READY


@pytest.fixture(autouse=True)
def _patch_lightweight_startup(monkeypatch):
    monkeypatch.setattr(main, "initialize_langfuse", lambda: None)
    monkeypatch.setattr(main, "shutdown_langfuse", lambda: None)
    monkeypatch.delenv("PUQ_METRICS_ENABLED", raising=False)
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda **kwargs: None)
    monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", False)


@pytest.mark.parametrize("cancel_lifespan", [False, True])
def test_lifespan_drains_prewarm_before_teardown(monkeypatch, cancel_lifespan):
    async def exercise():
        worker_started = asyncio.Event()
        serving = asyncio.Event()
        stop_serving = asyncio.Event()
        finish_prewarm = threading.Event()
        order = []
        loop = asyncio.get_running_loop()

        def fake_prewarm():
            loop.call_soon_threadsafe(worker_started.set)
            assert finish_prewarm.wait(timeout=3)
            RAG_PREWARM_READY.set(1)
            order.append("prewarm")

        monkeypatch.setattr(resource_manager, "prewarm_all_resources", fake_prewarm)
        monkeypatch.setattr(main, "shutdown_langfuse", lambda: order.append("teardown"))

        async def serve():
            async with main.lifespan(main.app):
                await asyncio.wait_for(worker_started.wait(), timeout=2)
                serving.set()
                await stop_serving.wait()

        RAG_PREWARM_READY.set(1)
        server = asyncio.create_task(serve())
        try:
            await asyncio.wait_for(serving.wait(), timeout=2)
            assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 0
            if cancel_lifespan:
                server.cancel()
            else:
                stop_serving.set()
            await asyncio.sleep(0)
            assert order == []
        finally:
            finish_prewarm.set()
            if cancel_lifespan:
                with pytest.raises(asyncio.CancelledError):
                    await server
            else:
                await server

        assert order == ["prewarm", "teardown"]
        assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 0

    asyncio.run(exercise())


def test_concurrent_tutor_requests_share_cold_prewarm_without_blocking_health(monkeypatch):
    async def exercise():
        loop = asyncio.get_running_loop()
        attempts = asyncio.Queue()
        load_started = asyncio.Event()
        release_load = threading.Event()
        load_timed_out = threading.Event()
        builds = []
        contexts = []

        class RagCore:
            async def get_context(self, *_args, **_kwargs):
                contexts.append(self)
                return "[]"

            def get_answer_chain(self):
                return self

            async def ainvoke(self, _inputs):
                return AIMessage(content='{"text": "Câu trả lời thử nghiệm."}')

        def build_rag_core():
            builds.append(threading.get_ident())
            loop.call_soon_threadsafe(load_started.set)
            if not release_load.wait(timeout=3):
                load_timed_out.set()
            return RagCore()

        get_rag_core = resource_manager.get_rag_core

        def observe_lookup():
            loop.call_soon_threadsafe(attempts.put_nowait, None)
            return get_rag_core()

        monkeypatch.setattr(resource_manager, "_rag_core", None)
        monkeypatch.setattr(resource_manager, "_build_rag_core", build_rag_core)
        monkeypatch.setattr(resource_manager, "get_rag_core", observe_lookup)
        # Giữ đường lấy singleton của startup và bỏ qua inference trong bài kiểm tra này.
        monkeypatch.setattr(resource_manager, "prewarm_all_resources", get_rag_core)

        async with main.lifespan(main.app):
            await asyncio.wait_for(load_started.wait(), timeout=2)
            state = {"messages": [HumanMessage(content="Cây quyết định là gì?")]}
            first = asyncio.create_task(tutor.node_tutor(state))
            second = asyncio.create_task(tutor.node_tutor(state))
            try:
                for _ in range(2):
                    await asyncio.wait_for(attempts.get(), timeout=2)
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app), base_url="http://test"
                ) as client:
                    response = await client.get("/health")
                assert response.status_code == 200
                assert not load_timed_out.is_set()
                assert not second.done()
            finally:
                release_load.set()
                await asyncio.gather(first, second, return_exceptions=True)

            assert second.result()["response"]["text"] == "Câu trả lời thử nghiệm."
            assert contexts == [resource_manager._rag_core]
            assert len(builds) == 1
            assert builds[0] != threading.get_ident()

    asyncio.run(exercise())


def test_startup_skips_paid_semantic_cache_prewarm(monkeypatch, caplog):
    from backend.app.core.cache import semantic

    provider_calls = []

    def build_paid_client(*_args):
        provider_calls.append("OpenAI")
        raise AssertionError("Không gọi provider trả phí khi khởi động")

    monkeypatch.setattr(semantic, "_get_openai_embeddings", build_paid_client)
    monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", True)
    monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_PREWARM_ENABLED", True)
    monkeypatch.setattr(
        main.settings, "SEMANTIC_CACHE_EMBEDDING_MODEL", "text-embedding-3-small"
    )
    monkeypatch.setattr(resource_manager, "prewarm_all_resources", lambda: None)

    async def exercise():
        async with main.lifespan(main.app):
            await asyncio.sleep(0)

    with caplog.at_level(logging.INFO):
        asyncio.run(exercise())

    assert "Semantic cache prewarm skipped for OpenAI embeddings" in caplog.text
    assert provider_calls == []


def test_lifespan_closes_managed_jev_client(monkeypatch):
    from src.generation import jev_router

    created_clients = []
    original_client = jev_router.httpx.AsyncClient

    def build_client(**kwargs):
        client = original_client(**kwargs)
        created_clients.append(client)
        return client

    monkeypatch.setattr(jev_router.httpx, "AsyncClient", build_client)
    monkeypatch.setattr(
        "src.rag_core.resource_manager.prewarm_all_resources",
        lambda: None,
    )

    async def exercise_lifespan():
        async with main.lifespan(main.app):
            assert len(created_clients) == 1
            assert not created_clients[0].is_closed

    asyncio.run(exercise_lifespan())
    assert created_clients[0].is_closed
