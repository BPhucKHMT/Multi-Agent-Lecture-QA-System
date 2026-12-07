import asyncio
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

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
def test_lifespan_tears_down_while_prewarm_workers_are_running(monkeypatch, cancel_lifespan):
    from backend.app.core.cache import prewarm, semantic
    from backend.app.db import redis, session

    async def exercise():
        rag_started = asyncio.Event()
        cache_started = asyncio.Event()
        rag_finished = asyncio.Event()
        db_closed = asyncio.Event()
        stop_serving = asyncio.Event()
        finish_prewarm = threading.Event()
        teardown = asyncio.Event()
        loop = asyncio.get_running_loop()
        model = "text-embedding-3-small"
        embeddings = object()
        db = SimpleNamespace(close=lambda: loop.call_soon_threadsafe(db_closed.set))

        def fake_prewarm():
            loop.call_soon_threadsafe(rag_started.set)
            finish_prewarm.wait(timeout=5)
            loop.call_soon_threadsafe(rag_finished.set)

        def fake_cache_prewarm(db_session, cache, limit):
            assert db_session is db
            assert cache.model_name == model
            assert cache.embeddings is embeddings
            assert limit == main.settings.SEMANTIC_CACHE_PREWARM_LIMIT
            loop.call_soon_threadsafe(cache_started.set)
            finish_prewarm.wait(timeout=5)
            return 1

        monkeypatch.setattr(resource_manager, "prewarm_all_resources", fake_prewarm)
        monkeypatch.setattr(main, "shutdown_langfuse", teardown.set)
        monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", True)
        monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_PREWARM_ENABLED", True)
        monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_EMBEDDING_MODEL", model)
        monkeypatch.setattr(semantic, "_get_openai_embeddings", lambda *_args: embeddings)
        monkeypatch.setattr(prewarm, "prewarm_semantic_cache", fake_cache_prewarm)
        monkeypatch.setattr(redis, "get_redis_binary", object)
        monkeypatch.setattr(session, "SessionLocal", lambda: db)

        async def serve():
            async with main.lifespan(main.app):
                await stop_serving.wait()

        server = asyncio.create_task(serve())
        try:
            await asyncio.wait_for(asyncio.gather(rag_started.wait(), cache_started.wait()), timeout=2)
            if cancel_lifespan:
                server.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(asyncio.shield(server), timeout=2)
            else:
                stop_serving.set()
                await asyncio.wait_for(asyncio.shield(server), timeout=2)
            assert teardown.is_set()
            assert not rag_finished.is_set()
            assert not db_closed.is_set()
        finally:
            finish_prewarm.set()
            stop_serving.set()
            await asyncio.gather(server, return_exceptions=True)
            if rag_started.is_set():
                await asyncio.wait_for(rag_finished.wait(), timeout=2)
            if cache_started.is_set():
                await asyncio.wait_for(db_closed.wait(), timeout=2)

    asyncio.run(exercise())


def test_concurrent_tutor_requests_share_cold_prewarm_without_blocking_default_executor(monkeypatch):
    async def exercise():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=2))
        lookup_started = asyncio.Event()
        load_started = asyncio.Event()
        release_load = threading.Event()
        builds = []
        contexts = []
        lookups = []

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
            assert release_load.wait(timeout=5)
            return RagCore()

        get_rag_core = resource_manager.get_rag_core

        def observe_lookup():
            lookups.append(threading.get_ident())
            loop.call_soon_threadsafe(lookup_started.set)
            return get_rag_core()

        monkeypatch.setattr(resource_manager, "_rag_core", None)
        monkeypatch.setattr(resource_manager, "_build_rag_core", build_rag_core)
        monkeypatch.setattr(resource_manager, "get_rag_core", observe_lookup)
        # Giữ đường lấy singleton của startup và bỏ qua inference trong bài kiểm tra này.
        monkeypatch.setattr(resource_manager, "prewarm_all_resources", get_rag_core)

        async with main.lifespan(main.app):
            await asyncio.wait_for(load_started.wait(), timeout=2)
            state = {"messages": [HumanMessage(content="Cây quyết định là gì?")]}
            requests = [asyncio.create_task(tutor.node_tutor(state)) for _ in range(4)]
            try:
                await asyncio.wait_for(lookup_started.wait(), timeout=2)
                requests[0].cancel()
                with pytest.raises(asyncio.CancelledError):
                    await requests[0]
                probe = await asyncio.wait_for(asyncio.to_thread(threading.get_ident), timeout=2)
                assert probe != threading.get_ident()
                assert all(not request.done() for request in requests[1:])
            finally:
                release_load.set()
                await asyncio.gather(*requests, return_exceptions=True)

            for request in requests[1:]:
                assert request.result()["response"]["text"] == "Câu trả lời thử nghiệm."
            assert contexts == [get_rag_core()] * 3
            assert len(lookups) == 1
            assert len(builds) == 1
            assert builds[0] != threading.get_ident()

    asyncio.run(exercise())


def test_lifespan_preserves_resource_manager_readiness(monkeypatch):
    monkeypatch.setattr(resource_manager, "prewarm_all_resources", lambda: None)

    async def exercise():
        async with main.lifespan(main.app):
            assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 1

    previous = REGISTRY.get_sample_value("puq_rag_prewarm_ready")
    RAG_PREWARM_READY.set(1)
    try:
        asyncio.run(exercise())
        assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 1
    finally:
        RAG_PREWARM_READY.set(previous)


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
