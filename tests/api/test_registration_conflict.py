"""Kiểm thử đăng ký song song với một PostgreSQL tạm trên loopback.

Chạy với PUQ_TEST_POSTGRES_BIN trỏ đến thư mục chứa initdb và pg_ctl.
"""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
from threading import Barrier

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import psycopg2
from psycopg2.errors import UniqueViolation
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


REGISTER = "/api/v1/auth/register"
ACCOUNT = {
    "email": "first@example.com",
    "username": "first_user",
    "password": "synthetic-password",
}


@pytest.fixture(scope="module")
def postgres_url(tmp_path_factory):
    bin_dir = os.environ.get("PUQ_TEST_POSTGRES_BIN")
    if not bin_dir:
        pytest.skip("Cần PUQ_TEST_POSTGRES_BIN để chạy PostgreSQL tạm")

    data = tmp_path_factory.mktemp("registration-postgres")
    url = URL.create(
        "postgresql+psycopg2", username="test", password=token_hex(32),
        host="127.0.0.1", database="postgres",
    )

    def pg_ctl(*args):
        subprocess.run(
            [Path(bin_dir) / "pg_ctl", *args],
            check=True,
            timeout=20,
        )

    try:
        subprocess.run(
            [
                Path(bin_dir) / "initdb", "-D", data, "-U", "test", "--no-locale",
                "-E", "UTF8", "--auth-host=scram-sha-256", "--pwfile=/dev/stdin",
            ],
            input=f"{url.password}\n".encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"initdb thất bại ({type(exc).__name__})") from None

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    try:
        pg_ctl(
            "-D", data, "-l", data / "server.log", "-t", "10",
            "-o", f"-h 127.0.0.1 -p {port} -k '' -c statement_timeout=10000",
            "-w", "start",
        )
        yield url.set(port=port)
    finally:
        if (data / "postmaster.pid").exists():
            pg_ctl("-D", data, "-m", "immediate", "-w", "stop")


@pytest.fixture
def registration(postgres_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", postgres_url.render_as_string(hide_password=True))
    from backend.app.api.v1.endpoints.auth import get_db, router
    from backend.app.models.user import User

    def connect():
        try:
            return psycopg2.connect(
                **postgres_url.translate_connect_args(username="user", database="dbname")
            )
        except psycopg2.OperationalError as exc:
            error_type = type(exc).__name__
        raise RuntimeError(f"Không thể kết nối PostgreSQL tạm ({error_type})")

    engine = create_engine(postgres_url, creator=connect)
    User.__table__.create(engine)
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    def get_test_db():
        with Session(engine, autoflush=False) as db:
            try:
                yield db
            except HTTPException as exc:
                if exc.status_code == 409:
                    # Dùng lại chính session thua tranh chấp trước khi đóng.
                    assert db.scalar(select(func.count()).select_from(User)) == 1
                raise

    app.dependency_overrides[get_db] = get_test_db
    try:
        with TestClient(app) as client:
            yield client, engine, User
    finally:
        User.__table__.drop(engine)
        engine.dispose()


@pytest.mark.parametrize(
    ("field", "detail"),
    [
        ("email", "Email đã được đăng ký"),
        ("username", "Username đã được sử dụng"),
    ],
)
def test_concurrent_registration_conflict(registration, monkeypatch, field, detail):
    from backend.app.services import auth

    client, engine, user = registration
    barrier = Barrier(2, timeout=5)
    hash_password = auth.get_password_hash

    def hash_after_prechecks(password):
        barrier.wait()
        return hash_password(password)

    other = {**ACCOUNT, "email": "second@example.com", "username": "second_user"}
    other[field] = ACCOUNT[field]
    with monkeypatch.context() as patch:
        patch.setattr(auth, "get_password_hash", hash_after_prechecks)
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(client.post, REGISTER, json=ACCOUNT)
            second = executor.submit(client.post, REGISTER, json=other)
            winner, conflict = sorted(
                (first.result(), second.result()), key=lambda response: response.status_code
            )

    assert winner.status_code == 201
    assert winner.json()[field] == ACCOUNT[field]
    assert winner.json()["role"] == "user"
    assert winner.json()["is_active"] is True
    assert "password_hash" not in winner.json()
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": detail}
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(user)) == 1

    duplicate = {
        **ACCOUNT,
        "email": "duplicate@example.com",
        "username": "duplicate_user",
        field: ACCOUNT[field],
    }
    existing = client.post(REGISTER, json=duplicate)
    assert existing.status_code == 409
    assert existing.json() == conflict.json()

    clean = {**ACCOUNT, "email": "next@example.com", "username": "next_user"}
    response = client.post(REGISTER, json=clean)
    assert response.status_code == 201
    assert response.json()["username"] == clean["username"]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(user)) == 2


def test_registration_propagates_unrelated_unique_violation(registration):
    client, engine, _ = registration

    with engine.begin() as db:
        db.execute(text("CREATE UNIQUE INDEX test_users_role ON users (role)"))
    assert client.post(REGISTER, json=ACCOUNT).status_code == 201

    other = {**ACCOUNT, "email": "other@example.com", "username": "other_user"}
    with pytest.raises(IntegrityError) as failure:
        client.post(REGISTER, json=other)
    assert isinstance(failure.value.orig, UniqueViolation)
    assert failure.value.orig.diag.constraint_name == "test_users_role"
