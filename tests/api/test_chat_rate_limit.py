import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from redis import ConnectionError

from backend.app import deps
from backend.app.api.v1.endpoints import chat
from backend.app.core.config import settings
from backend.app.core.security import create_access_token


class QuotaRedis:
    def __init__(self):
        self.entries = defaultdict(dict)
        self.pipeline_error = False
        self.cleanup_error = False

    def exists(self, key):
        return 0

    def pipeline(self):
        commands = []
        pipe = MagicMock()
        pipe.__enter__.return_value = pipe
        for command in (self.zremrangebyscore, self.zadd, self.zcard, self.expire, self.zrange):
            getattr(pipe, command.__name__).side_effect = (
                lambda *args, command=command, **kwargs: commands.append((command, args, kwargs))
            )

        def execute():
            if self.pipeline_error:
                raise ConnectionError("quota store unavailable")
            return [command(*args, **kwargs) for command, args, kwargs in commands]

        pipe.execute.side_effect = execute
        return pipe

    def zremrangebyscore(self, key, lower, upper):
        for member, score in list(self.entries[key].items()):
            if lower <= score <= upper:
                del self.entries[key][member]

    def zadd(self, key, scores):
        self.entries[key].update(scores)

    def zcard(self, key):
        return len(self.entries[key])

    def expire(self, key, seconds):
        pass

    def zrange(self, key, start, stop, *, withscores):
        assert withscores
        return sorted(self.entries[key].items(), key=lambda item: item[1])[start : stop + 1]

    def zrem(self, key, member):
        if self.cleanup_error:
            raise ConnectionError("quota cleanup unavailable")
        del self.entries[key][member]


@pytest.fixture
def chat_quota(monkeypatch):
    app = FastAPI()
    app.include_router(chat.router, prefix="/api/v1")
    redis = QuotaRedis()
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

    async def post(token, address, headers):
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(address, 1234)),
            base_url="http://test",
        ) as client:
            return await client.post(
                "/api/v1/chat/stream",
                json={"user_message": "Câu hỏi thử nghiệm"},
                headers=headers,
            )

    def send(token=None, *, address="192.0.2.10", **headers):
        return asyncio.run(post(token, address, headers))

    return SimpleNamespace(
        send=send,
        alice=login(alice),
        alice_other_session=login(alice),
        bob=login(bob),
        redis=redis,
        clock=clock,
    )


def test_chat_quota_is_per_account_across_addresses_and_sessions(chat_quota):
    quota = chat_quota
    for _ in range(10):
        assert quota.send(quota.alice).status_code == 200

    # Tài khoản khác dùng chung địa chỉ vẫn gửi được tin nhắn.
    assert quota.send(quota.bob).status_code == 200

    quota.clock.now += 12.5
    response = quota.send(
        quota.alice_other_session,
        address="198.51.100.20",
        **{"X-Forwarded-For": "203.0.113.8", "X-Real-IP": "203.0.113.9"},
    )
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "588"
    assert "Bạn đã vượt quá giới hạn gửi 10 tin nhắn trong 10 phút" in response.json()["detail"]

    quota.clock.now += 587.5
    for _ in range(10):
        assert quota.send(quota.alice_other_session, address="198.51.100.20").status_code == 200


@pytest.mark.parametrize("token", [None, "invalid-fixture-token"])
def test_chat_requires_authentication_before_consuming_quota(chat_quota, token):
    response = chat_quota.send(token)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert not chat_quota.redis.entries


def test_chat_continues_when_redis_cannot_check_quota(chat_quota, caplog):
    quota = chat_quota
    quota.redis.pipeline_error = True
    response = quota.send(quota.alice)
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/event-stream")
    assert response.text == "data: [DONE]\n\n"
    assert "quota store unavailable" in caplog.text


def test_chat_preserves_quota_rejection_when_redis_cleanup_fails(chat_quota, caplog):
    quota = chat_quota
    for _ in range(10):
        assert quota.send(quota.alice).status_code == 200
    quota.redis.cleanup_error = True

    response = quota.send(quota.alice)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "600"
    assert "quota cleanup unavailable" in caplog.text
