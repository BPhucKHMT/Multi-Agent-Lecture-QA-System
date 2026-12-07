import os
import sys
import asyncio
from hashlib import sha256

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from backend.app import main
from backend.app.core import config
from backend.app.core.config import Settings


@pytest.fixture(autouse=True)
def _disable_optional_observability(monkeypatch):
    monkeypatch.setattr(main, "initialize_langfuse", lambda: None)
    monkeypatch.delenv("PUQ_METRICS_ENABLED", raising=False)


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


def test_api_startup_rejects_public_sample_fingerprint(monkeypatch, jwt_secret):
    fingerprint = sha256(jwt_secret.casefold().encode("utf-8")).hexdigest()
    monkeypatch.setattr(config, "_JWT_PUBLIC_SAMPLE_SHA256", {fingerprint})
    _assert_startup_rejects_jwt(monkeypatch, "HS256", f" {jwt_secret.swapcase()} ")


@pytest.mark.parametrize("algorithm", ["HS256", "RS256"])
def test_api_startup_rejects_public_pem(monkeypatch, algorithm):
    public_key = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    pem = public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("utf-8")
    _assert_startup_rejects_jwt(monkeypatch, algorithm, pem)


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


def test_lifespan_prewarm_runs_in_background(monkeypatch, jwt_secret):
    async def exercise():
        rag_called = asyncio.Event()

        def fake_prewarm():
            rag_called.set()

        monkeypatch.setattr(
            "src.rag_core.resource_manager.prewarm_all_resources", fake_prewarm
        )
        monkeypatch.setattr(
            "backend.app.models.user.Base.metadata.create_all",
            lambda *args, **kwargs: None,
        )
        monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", False)

        async with main.lifespan(main.app):
            await asyncio.wait_for(rag_called.wait(), timeout=1)
        assert rag_called.is_set()

    asyncio.run(exercise())


def test_lifespan_closes_managed_jev_client(monkeypatch, jwt_secret):
    from src.generation import jev_router

    created_clients = []
    original_client = jev_router.httpx.AsyncClient

    def build_client(**kwargs):
        client = original_client(**kwargs)
        created_clients.append(client)
        return client

    monkeypatch.setattr(jev_router.httpx, "AsyncClient", build_client)
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda *args, **kwargs: None)
    monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", False)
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
