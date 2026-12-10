import asyncio
import os
import sys
import threading
from base64 import b64encode, encodebytes
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from secrets import token_bytes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from prometheus_client import REGISTRY
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from backend.app import main
from backend.app.core import config
from backend.app.core.config import Settings
from backend.app.db import redis as redis_db
from src.rag_core import resource_manager
from src.rag_core.agents import tutor
from src.shared.metrics import RAG_PREWARM_READY


@pytest.fixture(autouse=True)
def _patch_lightweight_startup(monkeypatch, jwt_secret):
    monkeypatch.setattr(resource_manager, "_request_loads_stop", threading.Event())
    monkeypatch.setattr(main, "initialize_langfuse", lambda: None)
    monkeypatch.setattr(main, "shutdown_langfuse", lambda: None)
    monkeypatch.delenv("PUQ_METRICS_ENABLED", raising=False)
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda **kwargs: None)
    monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", False)


@pytest.mark.parametrize(
    ("database_ready", "redis_ready", "prewarm_ready", "expected_status"),
    [
        pytest.param(True, True, True, 200, id="ready"),
        pytest.param(False, True, True, 503, id="database-down"),
        pytest.param(True, False, True, 503, id="redis-down"),
        pytest.param(True, True, False, 503, id="prewarm-incomplete"),
        pytest.param(False, False, False, 503, id="all-checks-failed"),
    ],
)
def test_readiness_reports_each_dependency(
    monkeypatch, database_ready, redis_ready, prewarm_ready, expected_status
):
    def execute(statement):
        assert str(statement) == "SELECT 1"
        if not database_ready:
            raise OperationalError(None, None, OSError("database offline"))

    def ping():
        if not redis_ready:
            raise RedisConnectionError("Redis offline")
        return True

    monkeypatch.setattr(main.engine, "connect", lambda: nullcontext(SimpleNamespace(execute=execute)))
    monkeypatch.setattr(redis_db, "_redis_client", SimpleNamespace(ping=ping))
    previous = REGISTRY.get_sample_value("puq_rag_prewarm_ready")
    RAG_PREWARM_READY.set(int(prewarm_ready))
    try:
        with closing(TestClient(main.app)) as client:
            response = client.get("/health/ready")
            liveness = client.get("/health")
    finally:
        RAG_PREWARM_READY.set(previous)

    assert response.status_code == expected_status
    assert response.json() == {
        "status": "ready" if expected_status == 200 else "not_ready",
        "checks": {"database": database_ready, "redis": redis_ready, "rag_prewarm": prewarm_ready},
    }
    assert liveness.status_code == 200
    assert liveness.json() == {"status": "ok", "version": main.settings.APP_VERSION}


@pytest.mark.parametrize(
    ("algorithm", "value"),
    [
        pytest.param("HS256", None, id="missing"),
        pytest.param("HS256", "", id="empty"),
        pytest.param("HS256", " \t", id="whitespace"),
        pytest.param("HS256", " CHANGEME ", id="legacy-default"),
        pytest.param("HS256", "replace-with-a-unique-random-secret", id="example-placeholder"),
        pytest.param("HS256", "a" * 31, id="short-hs256"),
        pytest.param("HS384", "a" * 47, id="short-hs384"),
        pytest.param("HS512", "a" * 63, id="short-hs512"),
        pytest.param("none", "a" * 64, id="unsupported-algorithm"),
        pytest.param("HS256", '"' + "a" * 64 + '"', id="verification-key-mismatch"),
    ],
)
def test_api_startup_rejects_invalid_jwt_secret(monkeypatch, algorithm, value):
    _assert_startup_rejects_jwt(monkeypatch, algorithm, value)


@pytest.mark.parametrize(
    "fingerprint",
    [
        "5756b8ddadae1b86b934e5c1bc6c483ff0c723ddf746ee94afc155a9b99ea855",
        "570dad43de1af4c925f92c16a68a50936da42b7dd6fdeb24850507a1199aac89",
    ],
    ids=["e194232", "05997c5"],
)
def test_api_startup_rejects_exact_public_sample_fingerprint(monkeypatch, jwt_secret, fingerprint):
    stand_in = f"sample-{jwt_secret.lower()}"
    stand_in_bytes = stand_in.encode("utf-8")

    def sample_hash(value):
        if value == stand_in_bytes:
            return SimpleNamespace(hexdigest=lambda: fingerprint)
        return sha256(value)

    monkeypatch.setattr(config, "sha256", sample_hash)
    _assert_startup_rejects_jwt(monkeypatch, "HS256", stand_in)

    for variant in (stand_in.upper(), f" {stand_in} "):
        configured = Settings(JWT_SECRET=variant, JWT_ALGORITHM="HS256", _env_file=None)
        configured.validate_jwt_signing_key()


@pytest.mark.parametrize("algorithm", ["HS256", "RS256"])
def test_api_startup_rejects_public_pem(monkeypatch, algorithm):
    public_key = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    pem = public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("utf-8")
    _assert_startup_rejects_jwt(monkeypatch, algorithm, pem)


@pytest.mark.parametrize(
    ("algorithm", "generate_key", "prefix"),
    [
        ("HS256", lambda: ec.generate_private_key(ec.SECP256R1()), ""),
        ("HS384", ed25519.Ed25519PrivateKey.generate, "restrict "),
        ("HS512", ed25519.Ed25519PrivateKey.generate, "example.test "),
    ],
    ids=["ecdsa", "authorized-key", "known-host"],
)
def test_api_startup_rejects_openssh_public_key(monkeypatch, algorithm, generate_key, prefix):
    public_key = generate_key().public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
    ).decode("utf-8")
    _assert_startup_rejects_jwt(monkeypatch, algorithm, f"{prefix}{public_key} fixture")


@pytest.mark.parametrize(
    ("algorithm", "encode_certificate"),
    [("HS256", b64encode), ("HS384", encodebytes), ("HS512", b64encode)],
    ids=["hs256-x5c", "hs384-wrapped", "hs512-x5c"],
)
def test_api_startup_rejects_base64_der_certificate(monkeypatch, algorithm, encode_certificate):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "jwt-test.invalid")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    encoded = encode_certificate(certificate.public_bytes(serialization.Encoding.DER))
    _assert_startup_rejects_jwt(monkeypatch, algorithm, encoded.decode("ascii"))


def test_jwt_validation_accepts_random_base64_secret():
    secret = b64encode(token_bytes(48)).decode("ascii")
    configured = Settings(JWT_SECRET=secret, JWT_ALGORITHM="HS512", _env_file=None)
    configured.validate_jwt_signing_key()


def _assert_startup_rejects_jwt(monkeypatch, algorithm, value):
    if value is None:
        monkeypatch.delenv("JWT_SECRET", raising=False)
    else:
        monkeypatch.setenv("JWT_SECRET", value)
    monkeypatch.setenv("JWT_ALGORITHM", algorithm)
    configured = Settings(_env_file=None)
    monkeypatch.setattr(main.settings, "JWT_SECRET", configured.JWT_SECRET)
    monkeypatch.setattr(main.settings, "JWT_ALGORITHM", configured.JWT_ALGORITHM)

    def unexpected_startup():
        pytest.fail("JWT validation must run before startup side effects")

    monkeypatch.setattr(main, "_start_metrics_exporter", unexpected_startup)
    with pytest.raises(RuntimeError, match="JWT_SECRET") as error:
        with TestClient(main.app):
            pytest.fail("The API started with an invalid JWT secret")
    if value and value.strip():
        assert value.strip().lower() not in str(error.value).lower()


@pytest.mark.parametrize("cancel_lifespan", [False, True])
@pytest.mark.parametrize("blocked_rag_phase", ["vector_db", "bm25", "retrieve"])
def test_lifespan_stops_prewarm_after_active_operations(
    monkeypatch, cancel_lifespan, blocked_rag_phase
):
    from backend.app.core.cache import semantic
    from backend.app.db import redis, session
    from src.generation import llm_model
    from src.retrieval import keyword_search

    async def exercise():
        rag_started = asyncio.Event()
        rag_finished = asyncio.Event()
        stop_serving = asyncio.Event()
        finish_prewarm = threading.Event()
        teardown = asyncio.Event()
        loop = asyncio.get_running_loop()
        rag_phases = []
        open_history = Mock(side_effect=AssertionError("Startup accessed chat history"))
        get_cache_redis = Mock(side_effect=AssertionError("Startup accessed Redis chat cache"))
        get_cache_embeddings = Mock(side_effect=AssertionError("Startup requested cache embeddings"))

        def run_rag_phase(phase):
            rag_phases.append(phase)
            if phase == blocked_rag_phase:
                loop.call_soon_threadsafe(rag_started.set)
                assert finish_prewarm.wait(timeout=5)

        class VectorDB:
            def __init__(self):
                run_rag_phase("vector_db")

            def get_retriever(self):
                run_rag_phase("vector_retriever")
                return RunnableLambda(lambda _query: run_rag_phase("retrieve"))

            def get_documents(self):
                run_rag_phase("documents")
                return []

        def build_bm25(_documents):
            run_rag_phase("bm25")
            return SimpleNamespace(get_retriever=lambda: RunnableLambda(lambda _query: []))

        def build_reranker():
            run_rag_phase("reranker")
            return SimpleNamespace(score_pairs=lambda *_args: run_rag_phase("score"))

        def build_llm():
            run_rag_phase("rag_core")
            return object()

        prewarm = resource_manager.prewarm_all_resources

        def observe_prewarm(should_stop):
            try:
                prewarm(should_stop)
            finally:
                loop.call_soon_threadsafe(rag_finished.set)

        for name in (
            "_vector_db", "_vector_retriever", "_documents", "_bm25_retriever",
            "_hybrid_retriever", "_reranker", "_rag_core",
        ):
            monkeypatch.setattr(resource_manager, name, None)
        monkeypatch.setattr(resource_manager, "_build_vector_db", VectorDB)
        monkeypatch.setattr(resource_manager, "_build_reranker", build_reranker)
        monkeypatch.setattr(keyword_search, "BM25KeywordSearch", build_bm25)
        monkeypatch.setattr(llm_model, "get_llm", build_llm)
        monkeypatch.setattr(llm_model, "get_internal_llm", object)
        monkeypatch.setattr(resource_manager, "prewarm_all_resources", observe_prewarm)
        monkeypatch.setattr(main, "shutdown_langfuse", teardown.set)
        monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", True)
        monkeypatch.setattr(semantic, "_get_embeddings", get_cache_embeddings)
        monkeypatch.setattr(redis, "get_redis_binary", get_cache_redis)
        monkeypatch.setattr(session, "SessionLocal", open_history)

        async def serve():
            async with main.lifespan(main.app):
                await stop_serving.wait()

        server = asyncio.create_task(serve())
        try:
            await asyncio.wait_for(rag_started.wait(), timeout=2)
            if cancel_lifespan:
                server.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(asyncio.shield(server), timeout=2)
            else:
                stop_serving.set()
                await asyncio.wait_for(asyncio.shield(server), timeout=2)
            assert teardown.is_set()
            assert not rag_finished.is_set()
        finally:
            finish_prewarm.set()
            stop_serving.set()
            await asyncio.gather(server, return_exceptions=True)
            if rag_started.is_set():
                await asyncio.wait_for(rag_finished.wait(), timeout=2)

        phases = ["vector_db", "vector_retriever", "documents", "bm25", "reranker", "rag_core", "retrieve"]
        assert rag_phases == phases[:phases.index(blocked_rag_phase) + 1]
        open_history.assert_not_called()
        get_cache_redis.assert_not_called()
        get_cache_embeddings.assert_not_called()

    asyncio.run(exercise())


def test_concurrent_tutor_requests_share_cold_prewarm_without_blocking_default_executor(monkeypatch):
    async def exercise():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=2))
        load_started = asyncio.Event()
        release_load = threading.Event()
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
            assert release_load.wait(timeout=5)
            return RagCore()

        monkeypatch.setattr(resource_manager, "_rag_core", None)
        monkeypatch.setattr(resource_manager, "_build_rag_core", build_rag_core)
        # Giữ đường lấy singleton của startup và bỏ qua inference trong bài kiểm tra này.
        monkeypatch.setattr(resource_manager, "prewarm_all_resources", lambda _stop: resource_manager.get_rag_core())

        async with main.lifespan(main.app):
            await asyncio.wait_for(load_started.wait(), timeout=2)
            state = {"messages": [HumanMessage(content="Cây quyết định là gì?")]}
            requests = [asyncio.create_task(tutor.node_tutor(state)) for _ in range(4)]
            try:
                await asyncio.sleep(0)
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
            assert contexts == [resource_manager.get_rag_core()] * 3
            assert len(builds) == 1
            assert builds[0] != threading.get_ident()

    asyncio.run(exercise())


def test_lifespan_cancels_queued_resource_loads_and_allows_restart(monkeypatch):
    async def exercise():
        loop = asyncio.get_running_loop()
        vector_started = asyncio.Event()
        finish_vector = threading.Event()
        vector_retriever = object()
        hybrid_retriever = object()
        hybrid_loads = []

        def build_vector():
            loop.call_soon_threadsafe(vector_started.set)
            assert finish_vector.wait(timeout=5)
            return vector_retriever

        def build_hybrid():
            hybrid_loads.append(1)
            return hybrid_retriever

        monkeypatch.setattr(resource_manager, "prewarm_all_resources", lambda _stop: None)
        monkeypatch.setattr(resource_manager, "_vector_retriever", None)
        monkeypatch.setattr(resource_manager, "_hybrid_retriever", None)
        monkeypatch.setattr(resource_manager, "_build_vector_retriever", build_vector)
        monkeypatch.setattr(resource_manager, "_build_hybrid_retriever", build_hybrid)

        loads = []
        try:
            async with main.lifespan(main.app):
                active = asyncio.create_task(resource_manager.acquire_resource(resource_manager.get_vector_retriever))
                loads.append(active)
                await asyncio.wait_for(vector_started.wait(), timeout=2)
                abandoned, queued = [
                    asyncio.create_task(resource_manager.acquire_resource(resource_manager.get_hybrid_retriever))
                    for _ in range(2)
                ]
                loads.extend((abandoned, queued))
                await asyncio.sleep(0)
                abandoned.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await abandoned
                assert not queued.done()

            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(queued), timeout=2)
            with pytest.raises(asyncio.CancelledError):
                await resource_manager.acquire_resource(resource_manager.get_hybrid_retriever)
            assert not active.done()
        finally:
            finish_vector.set()
            await asyncio.gather(*loads, return_exceptions=True)

        assert active.result() is vector_retriever
        assert hybrid_loads == []
        async with main.lifespan(main.app):
            assert await resource_manager.acquire_resource(resource_manager.get_hybrid_retriever) is hybrid_retriever
        assert hybrid_loads == [1]

    asyncio.run(exercise())


def test_last_waiter_cancels_queued_load_before_lifespan_shutdown(monkeypatch):
    rm = resource_manager

    async def exercise():
        loop = asyncio.get_running_loop()
        vector_started = asyncio.Event()
        release_vector = threading.Event()
        vector_finished = threading.Event()
        hybrid = object()
        hybrid_loads = []

        def build_vector():
            loop.call_soon_threadsafe(vector_started.set)
            assert release_vector.wait(timeout=5)
            vector_finished.set()
            return object()

        def build_hybrid():
            hybrid_loads.append(hybrid)
            return hybrid

        monkeypatch.setattr(rm, "prewarm_all_resources", lambda _stop: None)
        monkeypatch.setattr(rm, "_vector_retriever", None)
        monkeypatch.setattr(rm, "_hybrid_retriever", None)
        monkeypatch.setattr(rm, "_reranker", None)
        monkeypatch.setattr(rm, "_build_vector_retriever", build_vector)
        monkeypatch.setattr(rm, "_build_hybrid_retriever", build_hybrid)
        monkeypatch.setattr(rm, "_build_reranker", object)

        async with main.lifespan(main.app):
            active = asyncio.create_task(rm.acquire_resource(rm.get_vector_retriever))
            queued = []
            try:
                await asyncio.wait_for(vector_started.wait(), timeout=2)
                queued = [asyncio.create_task(rm.acquire_resource(rm.get_hybrid_retriever)) for _ in range(2)]
                await asyncio.sleep(0)
                for task in (*queued, active):
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                assert not vector_finished.is_set()
            finally:
                release_vector.set()
                await asyncio.gather(active, *queued, return_exceptions=True)

            await asyncio.wait_for(rm.acquire_resource(rm.get_reranker), timeout=2)
            assert vector_finished.is_set()
            assert hybrid_loads == []
            assert await rm.acquire_resource(rm.get_hybrid_retriever) is hybrid
            assert hybrid_loads == [hybrid]

    asyncio.run(exercise())


@pytest.mark.parametrize("keep_waiter", [False, True])
def test_request_load_rechecks_waiters_after_startup_fails(monkeypatch, keep_waiter):
    rm = resource_manager

    async def exercise():
        loop = asyncio.get_running_loop()
        startup_building = asyncio.Event()
        release_startup = threading.Event()
        request_waiting = asyncio.Event()
        hybrid = object()
        hybrid_loads = []
        startup_lock = rm._LOCK

        def fail_vector_db():
            loop.call_soon_threadsafe(startup_building.set)
            assert release_startup.wait(timeout=5)
            raise RuntimeError("Không thể tải vector DB lúc khởi động")

        class ObservedLock:
            def __enter__(self):
                if not startup_lock.acquire(blocking=False):
                    loop.call_soon_threadsafe(request_waiting.set)
                    startup_lock.acquire()

            def __exit__(self, *_exc):
                startup_lock.release()

        def build_hybrid():
            hybrid_loads.append(hybrid)
            return hybrid

        monkeypatch.setattr(rm, "_vector_db", None)
        monkeypatch.setattr(rm, "_hybrid_retriever", None)
        monkeypatch.setattr(rm, "_reranker", None)
        monkeypatch.setattr(rm, "_build_vector_db", fail_vector_db)
        monkeypatch.setattr(rm, "_build_hybrid_retriever", build_hybrid)
        monkeypatch.setattr(rm, "_build_reranker", object)
        monkeypatch.setattr(rm, "_LOCK", ObservedLock())

        async with main.lifespan(main.app):
            requests = []
            try:
                await asyncio.wait_for(startup_building.wait(), timeout=2)
                requests = [
                    asyncio.create_task(rm.acquire_resource(rm.get_hybrid_retriever))
                    for _ in range(2 if keep_waiter else 1)
                ]
                await asyncio.wait_for(request_waiting.wait(), timeout=2)
                requests[0].cancel()
                with pytest.raises(asyncio.CancelledError):
                    await requests[0]

                release_startup.set()
                if keep_waiter:
                    assert await asyncio.wait_for(requests[1], timeout=2) is hybrid
                else:
                    await asyncio.wait_for(rm.acquire_resource(rm.get_reranker), timeout=2)
                    assert hybrid_loads == []
                    assert await asyncio.wait_for(rm.acquire_resource(rm.get_hybrid_retriever), timeout=2) is hybrid
                assert hybrid_loads == [hybrid]
            finally:
                release_startup.set()
                await asyncio.gather(*requests, return_exceptions=True)

    asyncio.run(exercise())


def test_lifespan_preserves_resource_manager_readiness(monkeypatch):
    monkeypatch.setattr(resource_manager, "prewarm_all_resources", lambda _stop: None)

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
        lambda _stop: None,
    )

    async def exercise_lifespan():
        async with main.lifespan(main.app):
            assert len(created_clients) == 1
            assert not created_clients[0].is_closed

    asyncio.run(exercise_lifespan())
    assert created_clients[0].is_closed
