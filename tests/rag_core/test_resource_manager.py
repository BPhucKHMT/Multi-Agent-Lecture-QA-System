import asyncio
import importlib
import os
import sys
import threading
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace

import pytest
from prometheus_client import REGISTRY
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from src.rag_core import resource_manager
from src.generation import llm_model


def _stub_local_retrievers(monkeypatch, rm, retriever, reranker):
    monkeypatch.setattr(rm, "_build_vector_db", lambda: SimpleNamespace(
        get_documents=list, get_retriever=lambda: retriever,
    ))
    monkeypatch.setattr(rm, "_build_bm25_retriever", lambda: retriever)
    monkeypatch.setattr(rm, "_build_hybrid_retriever", lambda: retriever)
    monkeypatch.setattr(rm, "_build_reranker", lambda: reranker)


def test_get_rag_core_builds_once(monkeypatch):
    rm = importlib.reload(resource_manager)
    marker = object()
    calls = {"count": 0}

    def _fake_build_rag_core():
        calls["count"] += 1
        return marker

    monkeypatch.setattr(rm, "_build_rag_core", _fake_build_rag_core)

    assert rm.get_rag_core() is marker
    assert rm.get_rag_core() is marker
    assert calls["count"] == 1

def test_get_reranker_singleton(monkeypatch):
    rm = importlib.reload(resource_manager)
    marker = object()
    calls = {"count": 0}

    def _fake_build_reranker():
        calls["count"] += 1
        return marker

    monkeypatch.setattr(rm, "_build_reranker", _fake_build_reranker)

    assert rm.get_reranker() is marker
    assert calls["count"] == 1


def test_async_waiters_share_initialization_failure_and_can_retry(monkeypatch):
    marker = object()
    failure = RuntimeError("Không thể tải model")
    attempts = []
    finish_initialization = threading.Event()

    def build_rag_core():
        attempts.append(1)
        if len(attempts) == 1:
            assert finish_initialization.wait(timeout=5)
            raise failure
        return marker

    monkeypatch.setattr(resource_manager, "_rag_core", None)
    monkeypatch.setattr(resource_manager, "_build_rag_core", build_rag_core)

    async def exercise():
        requests = [
            asyncio.create_task(resource_manager.acquire_resource(resource_manager.get_rag_core))
            for _ in range(3)
        ]
        await asyncio.sleep(0)
        finish_initialization.set()
        assert await asyncio.gather(*requests, return_exceptions=True) == [failure] * 3
        assert await resource_manager.acquire_resource(resource_manager.get_rag_core) is marker

    asyncio.run(exercise())
    assert len(attempts) == 2


def test_ready_retrievers_and_reranker_bypass_blocked_cold_load(monkeypatch):
    rm = resource_manager
    ready_resources = (
        (rm.get_vector_retriever, "_vector_retriever", "_build_vector_retriever"),
        (rm.get_hybrid_retriever, "_hybrid_retriever", "_build_hybrid_retriever"),
        (rm.get_reranker, "_reranker", "_build_reranker"),
    )
    ready = {}
    for getter, resource_name, builder_name in ready_resources:
        monkeypatch.setattr(rm, resource_name, None)
        monkeypatch.setattr(rm, builder_name, object)
        ready[getter] = getter()

    async def exercise():
        loop = asyncio.get_running_loop()
        build_started = asyncio.Event()
        finish_build = threading.Event()

        def build_rag_core():
            loop.call_soon_threadsafe(build_started.set)
            assert finish_build.wait(timeout=5)
            return object()

        monkeypatch.setattr(rm, "_rag_core", None)
        monkeypatch.setattr(rm, "_build_rag_core", build_rag_core)
        tutor_load = asyncio.create_task(rm.acquire_resource(rm.get_rag_core))
        try:
            await asyncio.wait_for(build_started.wait(), timeout=2)
            for getter, resource in ready.items():
                assert await asyncio.wait_for(rm.acquire_resource(getter), timeout=2) is resource
            assert not tutor_load.done()
        finally:
            finish_build.set()
            await tutor_load

    asyncio.run(exercise())


def test_async_initialization_does_not_inherit_request_context(monkeypatch):
    request_id = ContextVar("request_id", default=None)
    observed = []

    def build_rag_core():
        observed.append(request_id.get())
        return object()

    monkeypatch.setattr(resource_manager, "_rag_core", None)
    monkeypatch.setattr(resource_manager, "_build_rag_core", build_rag_core)

    async def exercise():
        request_id.set("request-1")
        await resource_manager.acquire_resource(resource_manager.get_rag_core)
        assert request_id.get() == "request-1"

    asyncio.run(exercise())
    assert observed == [None]


def test_prewarm_runs_local_retrieval_and_reranker(monkeypatch):
    rm = importlib.reload(resource_manager)

    class Retriever:
        def __init__(self):
            self.invoke_calls = []

        def invoke(self, query):
            self.invoke_calls.append(query)
            return ["Tài liệu khởi động cho bộ tái xếp hạng."]

    class Reranker:
        def __init__(self):
            self.score_calls = []

        def score_pairs(self, query, passages):
            self.score_calls.append((query, list(passages)))
            return [0.5 for _ in passages]

    retriever = Retriever()
    reranker = Reranker()
    # Các client giả không hỗ trợ bất kỳ lệnh gọi provider nào.
    monkeypatch.setattr(llm_model, "get_llm", object)
    monkeypatch.setattr(llm_model, "get_internal_llm", object)
    _stub_local_retrievers(monkeypatch, rm, retriever, reranker)

    rm.prewarm_all_resources()

    assert retriever.invoke_calls == ["khởi động hệ thống"]
    assert reranker.score_calls == [
        (
            "khởi động hệ thống",
            ["Tài liệu khởi động cho bộ tái xếp hạng."],
        )
    ]
    assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 1.0


def test_failed_prewarm_allows_lazy_retry_without_marking_warm(monkeypatch):
    rm = importlib.reload(resource_manager)
    marker = object()
    calls = []

    def build_rag_core():
        calls.append("build")
        if len(calls) == 1:
            raise RuntimeError("Không thể tải model")
        return marker

    _stub_local_retrievers(monkeypatch, rm, object(), object())
    monkeypatch.setattr(rm, "_build_rag_core", build_rag_core)
    rm.RAG_PREWARM_READY.set(1)

    with pytest.raises(RuntimeError, match="Không thể tải model"):
        rm.prewarm_all_resources()
    assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 0
    assert rm.get_rag_core() is marker
    assert rm.get_rag_core() is marker
    assert len(calls) == 2
    assert REGISTRY.get_sample_value("puq_rag_prewarm_ready") == 0
