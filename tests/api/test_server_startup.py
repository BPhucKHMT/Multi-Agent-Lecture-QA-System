import asyncio
import os
import sys
from base64 import b64encode, encodebytes
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from secrets import token_bytes
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from fastapi.testclient import TestClient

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
