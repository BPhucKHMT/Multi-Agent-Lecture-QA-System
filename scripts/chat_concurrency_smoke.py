"""Đo TTFT của các lượt SSE đồng thời qua ASGI, không cần dịch vụ bên ngoài."""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
from math import ceil
from secrets import token_urlsafe
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI
import httpx

from backend.app.core.config import settings
from backend.app.core.security import create_access_token

# URL này chỉ dùng để khởi tạo engine. Các request dùng session giả.
with patch.object(settings, "DATABASE_URL", "postgresql:///chat_smoke"):
    from backend.app import deps
    from backend.app.api.v1.endpoints import chat


DB_MS = 10
REDIS_MS = 5
MODEL_MS = 75
ANSWER = "Câu trả lời thử nghiệm"


def after_delay(ms, value=None):
    sleep(ms / 1000)
    return value


def build_app(user, session):
    def new_db():
        # Mỗi request dùng một session, với độ trễ riêng cho từng lần I/O.
        db = Mock()
        rows = {deps.User: user, deps.UserSession: session}

        def query(model):
            result = Mock()
            result.filter.return_value = result
            result.order_by.return_value = result
            result.limit.return_value = result
            result.first.side_effect = lambda: after_delay(DB_MS, rows[model])
            result.all.side_effect = lambda: after_delay(DB_MS, [])
            return result

        db.query.side_effect = query
        db.rollback.side_effect = db.commit.side_effect = lambda: after_delay(DB_MS)
        yield db

    redis = SimpleNamespace(
        exists=lambda _key: after_delay(REDIS_MS, 0),
        eval=lambda *_args: after_delay(REDIS_MS, 1),
    )
    app = FastAPI()
    app.include_router(chat.router, prefix="/api/v1")
    app.dependency_overrides.update({
        deps.get_db: new_db,
        deps.get_redis_dep: lambda: redis,
        chat.get_redis_binary: lambda: None,
    })
    return app


async def model_events(_state, **_kwargs):
    await asyncio.sleep(MODEL_MS / 1000)
    yield {"event": "on_chat_model_stream", "tags": ["final_answer"], "data": {"chunk": ANSWER}}
    yield {
        "event": "on_chain_end", "metadata": {"langgraph_node": "direct"},
        "data": {"output": {"response": {"type": "direct", "text": ANSWER}}},
    }


async def measure_stream(app, token):
    first_ms = None

    async def timed_app(scope, receive, send):
        async def timed_send(message):
            nonlocal first_ms
            body = message.get("body", b"")
            # ASGITransport gom toàn bộ body, nên đo ở thời điểm ASGI gửi token.
            if first_ms is None and body.startswith(b'data: {'):
                event = json.loads(body[6:])
                if event["type"] == "token" and event["content"].strip():
                    first_ms = (perf_counter() - started) * 1000
            await send(message)

        await app(scope, receive, timed_send)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=timed_app), base_url="http://test") as client:
        started = perf_counter()
        response = await client.post(
            "/api/v1/chat/stream",
            headers={"Authorization": f"Bearer {token}"},
            json={"conversation_id": str(uuid4()), "turn_id": str(uuid4()), "user_message": "Câu hỏi thử nghiệm"},
        )
        done_ms = (perf_counter() - started) * 1000
    response.raise_for_status()
    frames = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    if (first_ms is None or len(frames) < 3 or frames[-1] != "[DONE]"
            or json.loads(frames[-2]).get("response", {}).get("text") != ANSWER):
        raise RuntimeError("Luồng SSE không hoàn tất.")
    return {"ttft_ms": round(first_ms, 2), "done_ms": round(done_ms, 2)}


async def run(concurrency, rounds):
    user = SimpleNamespace(id=uuid4(), email="smoke@example.invalid", is_active=True)
    session = SimpleNamespace(user_id=user.id, revoked_at=None, expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    app = build_app(user, session)
    service = chat.chat_service
    with (
        patch.object(settings, "JWT_SECRET", token_urlsafe(48)),
        patch.object(settings, "JWT_ALGORITHM", "HS256"),
        patch.object(service, "workflow", SimpleNamespace(astream_events=model_events)),
        patch.object(service, "get_langfuse_client", return_value=None),
    ):
        token = create_access_token(user.email, sid=uuid4())
        await asyncio.gather(*(measure_stream(app, token) for _ in range(concurrency)))
        batches = []
        for _ in range(rounds):
            batches.append(await asyncio.gather(*(measure_stream(app, token) for _ in range(concurrency))))
    samples = [sample for batch in batches for sample in batch]
    rank = ceil(len(samples) * 0.95) - 1
    return {
        "concurrency": concurrency, "db_ms": DB_MS, "redis_ms": REDIS_MS, "model_ms": MODEL_MS,
        "ttft_p95_ms": sorted(sample["ttft_ms"] for sample in samples)[rank],
        "done_p95_ms": sorted(sample["done_ms"] for sample in samples)[rank],
        "batches": batches,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if min(args.concurrency, args.rounds) < 1:
        parser.error("Cần số luồng và số đợt dương.")
    print(json.dumps(asyncio.run(run(args.concurrency, args.rounds)), indent=2))


if __name__ == "__main__":
    main()
