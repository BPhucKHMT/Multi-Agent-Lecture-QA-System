"""Test concurrent user registration against a temporary loopback PostgreSQL.

Run with PUQ_TEST_POSTGRES_BIN pointing to the directory containing initdb and pg_ctl.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg2
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from psycopg2.errors import UniqueViolation
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from scripts.temporary_postgres import temporary_postgres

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
        pytest.skip("PUQ_TEST_POSTGRES_BIN is required to run temporary PostgreSQL")

    with temporary_postgres(bin_dir, tmp_path_factory.mktemp("registration-postgres")) as url:
        yield url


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
        raise RuntimeError(f"Failed to connect to temporary PostgreSQL ({error_type})")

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
                    # Reuse the losing session before closing it.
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
        ("email", "Email is already registered"),
        ("username", "Username is already taken"),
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
