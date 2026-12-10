import asyncio
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import sys
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fakeredis import FakeRedis
from fastapi import FastAPI
from redis import ConnectionError, ResponseError, TimeoutError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app import deps
from backend.app.api.v1.endpoints import chat
from backend.app.core.config import settings
from backend.app.core.security import create_access_token

CHAT_MESSAGE = "Câu hỏi thử nghiệm"


@pytest.fixture
def chat_quota(monkeypatch):
    app = FastAPI()
    app.include_router(chat.router, prefix="/api/v1")
    redis = FakeRedis(decode_responses=True)
    clock = SimpleNamespace(now=1_000.0)
    monkeypatch.setattr(deps, "time", SimpleNamespace(time=lambda: clock.now))
    monkeypatch.setattr(settings, "JWT_SECRET", "synthetic-chat-quota-fixture")

    alice = deps.User(id=uuid4(), email="alice@example.invalid", is_active=True)
    bob = deps.User(id=uuid4(), email="bob@example.invalid", is_active=True)
    records = {deps.User: {user.email: user for user in (alice, bob)}, deps.UserSession: {}}

    def login(user):
        session_id = str(uuid4())
        records[deps.UserSession][session_id] = SimpleNamespace(
            user_id=user.id,
            revoked_at=None,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        return create_access_token(user.email, sid=session_id)

    db = Mock()
    db.query.side_effect = lambda model: SimpleNamespace(
        filter=lambda expression: SimpleNamespace(
            first=lambda: records[model].get(expression.right.value)
        )
    )

    async def stream(**kwargs):
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(chat.chat_service, "generate_chat_stream", stream)
    app.dependency_overrides[deps.get_db] = lambda: db
    app.dependency_overrides[deps.get_redis_dep] = lambda: redis
    app.dependency_overrides[chat.get_redis_binary] = lambda: None

    async def post(token, address, headers, payload):
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(address, 1234)),
            base_url="http://test",
        ) as client:
            return await client.post(
                "/api/v1/chat/stream",
                json={"user_message": CHAT_MESSAGE, **payload},
                headers=headers,
            )

    def send(token=None, *, address="192.0.2.10", payload=None, **headers):
        return asyncio.run(post(token, address, headers, payload or {}))

    return SimpleNamespace(
        send=send,
        alice=login(alice),
        alice_id=alice.id,
        alice_other_session=login(alice),
        bob=login(bob),
        bob_id=bob.id,
        redis=redis,
        clock=clock,
    )


def test_chat_quota_is_per_account_across_addresses_and_sessions(chat_quota):
    quota = chat_quota
    started_at = monotonic()
    for _ in range(10):
        assert quota.send(quota.alice).status_code == 200

    # Tài khoản khác dùng chung địa chỉ vẫn gửi được tin nhắn.
    assert quota.send(quota.bob).status_code == 200

    keys = quota.redis.keys()
    assert len(keys) == 2
    for key in keys:
        ttl = quota.redis.ttl(key)
        elapsed = monotonic() - started_at
        assert 600 - elapsed - 1 <= ttl <= 600
        members = quota.redis.zrange(key, 0, -1, withscores=True)
        stored_quota = str((key, members))
        for account_id in (quota.alice_id, quota.bob_id):
            assert str(account_id) not in stored_quota
            assert account_id.hex not in stored_quota
        assert CHAT_MESSAGE not in stored_quota

    quota.clock.now += 12.5
    response = quota.send(
        quota.alice_other_session,
        address="198.51.100.20",
        **{"X-Forwarded-For": "203.0.113.8", "X-Real-IP": "203.0.113.9"},
    )
    assert response.status_code == 429
    assert "Retry-After" not in response.headers
    assert response.json() == {
        "detail": "Bạn đã vượt quá giới hạn gửi 10 tin nhắn trong 10 phút. Vui lòng thử lại sau.",
    }

    quota.clock.now += 587.5
    for _ in range(10):
        assert quota.send(quota.alice_other_session, address="198.51.100.20").status_code == 200


@pytest.mark.parametrize("token", [None, "invalid-fixture-token"])
def test_chat_requires_authentication_before_consuming_quota(chat_quota, token):
    response = chat_quota.send(token)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert chat_quota.redis.dbsize() == 0


def test_chat_replays_share_one_quota_slot(chat_quota):
    quota = chat_quota
    turn = {"conversation_id": "first", "turn_id": "original"}
    for _ in range(11):
        assert quota.send(quota.alice, payload=turn).status_code == 200

    for index in range(8):
        distinct_turn = {**turn, "turn_id": f"turn-{index}"}
        assert quota.send(quota.alice, payload=distinct_turn).status_code == 200

    other_conversation_turn = {**turn, "conversation_id": "second"}
    assert quota.send(quota.alice, payload=other_conversation_turn).status_code == 200
    assert quota.send(quota.alice, payload={**turn, "turn_id": "new"}).status_code == 429
    assert quota.send(quota.alice_other_session, payload=turn).status_code == 200


def test_invalid_chat_turn_does_not_consume_quota(chat_quota):
    response = chat_quota.send(chat_quota.alice, payload={"turn_id": "missing-conversation"})
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["body"]
    assert chat_quota.redis.dbsize() == 0


@pytest.mark.parametrize("error_type", [ConnectionError, TimeoutError, ResponseError])
def test_chat_continues_when_redis_cannot_check_quota(chat_quota, monkeypatch, caplog, error_type):
    quota = chat_quota
    failure = error_type(f"EVAL rate_limit:chat:user:{quota.alice_id} synthetic-payload")
    monkeypatch.setattr(quota.redis, "eval", Mock(side_effect=failure))
    response = quota.send(quota.alice)
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/event-stream")
    assert response.text == "data: [DONE]\n\n"
    [record] = [record for record in caplog.records if record.name == deps.__name__]
    assert record.levelno == logging.ERROR
    assert record.getMessage() == "Lỗi Redis khi kiểm tra hạn mức chat"
    assert record.exc_info is None


@pytest.mark.parametrize("prior_admissions", [0, 9])
def test_chat_admission_survives_redis_command_replay(chat_quota, monkeypatch, prior_admissions):
    quota = chat_quota
    for _ in range(prior_admissions):
        assert quota.send(quota.alice).status_code == 200

    original_eval = quota.redis.eval

    def replay_after_lost_reply(*args):
        original_eval(*args)
        return original_eval(*args)

    with monkeypatch.context() as replay:
        replay.setattr(quota.redis, "eval", replay_after_lost_reply)
        assert quota.send(quota.alice).status_code == 200

    for _ in range(9 - prior_admissions):
        assert quota.send(quota.alice).status_code == 200
    assert quota.send(quota.alice_other_session).status_code == 429


def test_rejected_chat_leaves_room_when_oldest_admission_expires(chat_quota, monkeypatch):
    quota = chat_quota
    assert quota.send(quota.alice).status_code == 200
    quota.clock.now += 1
    for _ in range(9):
        assert quota.send(quota.alice).status_code == 200

    quota.clock.now = 1599.5
    with monkeypatch.context() as rejected_request:
        rejected_request.setattr(quota.redis, "zrem", Mock(side_effect=ConnectionError("Redis unavailable")))
        assert quota.send(quota.alice).status_code == 429

    quota.clock.now = 1600.0
    assert quota.send(quota.alice_other_session, address="198.51.100.20").status_code == 200
    assert quota.send(quota.alice).status_code == 429
