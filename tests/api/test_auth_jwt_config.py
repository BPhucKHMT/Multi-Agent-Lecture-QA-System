import secrets
import subprocess
import sys
import uuid
from datetime import timezone
from pathlib import Path
from threading import Event

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import DateTime, Integer, Uuid, create_engine
from sqlalchemy.dialects.sqlite import DATETIME
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app import main
from backend.app.api.v1.endpoints import auth
from backend.app.core.config import Settings
from backend.app.deps import get_redis_dep
from backend.app.models.user import AuditLog


def test_security_library_imports_without_jwt_secret(tmp_path):
    env = {
        "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    result = subprocess.run(
        [sys.executable, "-c", (
            "from backend.app.core import security; "
            "assert security.settings.JWT_SECRET is None"
        )],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_jwt_secret_prefers_process_env_to_working_directory_dotenv(tmp_path, jwt_secret):
    dotenv = tmp_path / ".env"
    dotenv.write_text("JWT_SECRET=replace-with-a-unique-random-secret\n", encoding="utf-8")
    assert Settings(_env_file=dotenv).JWT_SECRET == jwt_secret


class _SQLiteUuid(Uuid):
    def bind_processor(self, dialect):
        process = super().bind_processor(dialect)
        return lambda value: process(uuid.UUID(value) if isinstance(value, str) else value)


class _SQLiteUtcDateTime(DATETIME):
    def result_processor(self, dialect, coltype):
        process = super().result_processor(dialect, coltype)

        def to_utc(value):
            value = process(value)
            return value and value.replace(tzinfo=timezone.utc)

        return to_utc


class _MemoryRedis:
    def __init__(self):
        self.revoked = set()

    def setex(self, key, ttl, value):
        self.revoked.add(key)

    def exists(self, key):
        return int(key in self.revoked)


@pytest.mark.parametrize("algorithm", ["HS256", "HS384", "HS512", "RS256"])
def test_login_access_refresh_and_logout_with_configured_secret(monkeypatch, algorithm):
    if algorithm.startswith("HS"):
        jwt_secret = secrets.token_hex(int(algorithm[2:]) // 16)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwt_secret = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode("utf-8")

    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    def get_db():
        with Session(engine) as db:
            yield db

    # Preserve PostgreSQL UUID, UTC, and autoincrement semantics in the SQLite fixture.
    # Set types on this engine: the ORM memoizes column types once any earlier test uses them.
    engine.dialect.colspecs = {
        **engine.dialect.colspecs, Uuid: _SQLiteUuid, DateTime: _SQLiteUtcDateTime
    }
    monkeypatch.setattr(AuditLog.__table__.c.id, "type", Integer())
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main.settings, "JWT_SECRET", jwt_secret)
    monkeypatch.setattr(main.settings, "JWT_ALGORITHM", algorithm)
    monkeypatch.setattr(main.settings, "SEMANTIC_CACHE_ENABLED", False)
    monkeypatch.delenv("PUQ_METRICS_ENABLED", raising=False)
    monkeypatch.setattr(main, "initialize_langfuse", lambda: None)
    monkeypatch.setattr(main.resource_manager, "_request_loads_stop", Event())
    monkeypatch.setattr(main.resource_manager, "prewarm_all_resources", lambda _stop: None)
    redis = _MemoryRedis()
    monkeypatch.setitem(main.app.dependency_overrides, auth.get_db, get_db)
    monkeypatch.setitem(main.app.dependency_overrides, auth.get_redis, lambda: redis)
    monkeypatch.setitem(main.app.dependency_overrides, get_redis_dep, lambda: redis)

    credentials = {"email": "student@example.com", "password": "test-only-password"}
    try:
        with TestClient(main.app, base_url="http://test/api/v1/auth/") as client:
            response = client.post("register", json={**credentials, "username": "student"})
            assert response.status_code == 201
            response = client.post("login", json=credentials)
            assert response.status_code == 200
            tokens = response.json()
            headers = {"Authorization": f"Bearer {tokens['access_token']}"}
            access = jwt.decode(tokens["access_token"], jwt_secret, algorithms=[algorithm])
            refresh = jwt.decode(tokens["refresh_token"], jwt_secret, algorithms=[algorithm])
            assert access["type"] == "access"
            assert refresh["type"] == "refresh"
            assert access["sid"] == refresh["sid"]
            response = client.get("me", headers=headers)
            assert response.status_code == 200
            assert response.json()["email"] == credentials["email"]

            original_refresh = {"refresh_token": tokens["refresh_token"]}
            response = client.post("refresh", json=original_refresh)
            assert response.status_code == 200
            rotated = response.json()
            assert rotated["refresh_token"] != tokens["refresh_token"]
            assert client.post("refresh", json=original_refresh).status_code == 401
            rotated_headers = {"Authorization": f"Bearer {rotated['access_token']}"}
            assert client.get("me", headers=rotated_headers).status_code == 200

            assert client.post("logout", headers=rotated_headers).status_code == 204
            assert client.get("me", headers=rotated_headers).status_code == 401
            assert client.get("me", headers=headers).status_code == 401
    finally:
        engine.dispose()
