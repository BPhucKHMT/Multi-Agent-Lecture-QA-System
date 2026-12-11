"""Đo tải chat SSE trên ứng dụng FastAPI thử nghiệm chỉ nghe loopback."""

import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import partial
import json
from math import ceil
from secrets import token_urlsafe
import socket
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI


CHAT_PATH = "/api/v1/chat/stream"
QUESTION = "Câu hỏi thử nghiệm"
ANSWER_PARTS = ("Câu trả lời", " thử nghiệm")
ANSWER = "".join(ANSWER_PARTS)
DB_MS = 10
REDIS_MS = 5
MODEL_MS = 75
TOKEN_GAP_MS = 25
REQUEST_TIMEOUT = 10
SERVER_TIMEOUT = 5


def after_delay(ms, value=None):
    sleep(ms / 1000)
    return value


def build_app(users, sessions, redis):
    from backend.app import deps
    from backend.app.api.v1.endpoints import chat

    records = {deps.User: users, deps.UserSession: sessions}

    def new_db():
        # Phiên giả riêng cho từng request, với bảng tài khoản và phiên chỉ đọc.
        db = Mock()

        def query(model):
            result = Mock()
            result.filter.return_value = result
            result.order_by.return_value = result
            result.limit.return_value = result
            result.with_for_update.return_value = result
            if model in records:
                def lookup(expression):
                    row = records[model].get(expression.right.value)
                    result.first.side_effect = lambda: after_delay(DB_MS, row)
                    return result

                result.filter.side_effect = lookup
            else:
                result.first.side_effect = lambda: after_delay(DB_MS)
            result.all.side_effect = lambda: after_delay(DB_MS, [])
            return result

        db.query.side_effect = query
        db.rollback.side_effect = db.commit.side_effect = lambda: after_delay(DB_MS)
        yield db

    def redis_call(operation, *args):
        after_delay(REDIS_MS)
        return operation(*args)

    text_redis = SimpleNamespace(
        exists=partial(redis_call, redis.exists),
        eval=partial(redis_call, redis.eval),
    )
    app = FastAPI()
    app.include_router(chat.router, prefix="/api/v1")
    app.dependency_overrides.update({
        deps.get_db: new_db,
        deps.get_redis_dep: lambda: text_redis,
        chat.get_redis_binary: lambda: None,
    })
    return app


async def model_events(_state, **_kwargs):
    yield {"event": "on_chain_start", "metadata": {"langgraph_node": "supervisor"}}
    for delay, part in zip((MODEL_MS, TOKEN_GAP_MS), ANSWER_PARTS):
        await asyncio.sleep(delay / 1000)
        yield {"event": "on_chat_model_stream", "tags": ["final_answer"], "data": {"chunk": part}}
    yield {
        "event": "on_chain_end", "metadata": {"langgraph_node": "direct"},
        "data": {"output": {"response": {"type": "direct", "text": ANSWER}}},
    }


@dataclass
class StreamResult:
    http_status: int | None = None
    outcome: str = "invalid_sse"
    first_text_ms: float | None = None
    completion_ms: float | None = None


async def read_sse(response, result, started, conversation_id):
    data_lines = []
    tokens = []
    metadata = False
    server_error = False
    done = False

    async for line in response.aiter_lines():
        if line.startswith(":"):
            continue
        if line:
            if not line.startswith("data:"):
                return "invalid_sse"
            data_lines.append(line[5:].removeprefix(" "))
            continue
        if not data_lines:
            continue

        data = "\n".join(data_lines)
        data_lines.clear()
        if done:
            return "invalid_sse"
        if data == "[DONE]":
            done = True
            continue
        if metadata or server_error:
            return "invalid_sse"

        event = json.loads(data)
        if not isinstance(event, dict):
            return "invalid_sse"
        kind = event.get("type")
        if kind == "token":
            content = event.get("content")
            if not isinstance(content, str):
                return "invalid_sse"
            if result.first_text_ms is None and content.strip():
                result.first_text_ms = (perf_counter() - started) * 1000
            tokens.append(content)
        elif kind == "metadata":
            answer = event.get("response")
            if (
                event.get("conversation_id") != conversation_id
                or not isinstance(answer, dict)
                or answer.get("type") != "direct"
                or answer.get("text") != ANSWER
            ):
                return "invalid_sse"
            metadata = True
        elif kind == "error":
            server_error = True
        elif kind not in {"status", "context"}:
            return "invalid_sse"

    if server_error:
        return "sse_error"
    if data_lines or not (metadata and done):
        return "incomplete_sse"
    if "".join(tokens) != ANSWER:
        return "invalid_sse"
    return "success"


async def measure_stream(client, token, conversation_id, turn_id):
    result = StreamResult()
    started = perf_counter()
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT), client.stream(
            "POST",
            CHAT_PATH,
            headers={"Authorization": f"Bearer {token}"} if token else {},
            json={"conversation_id": conversation_id, "turn_id": turn_id, "user_message": QUESTION},
        ) as response:
            result.http_status = response.status_code
            content_type = response.headers.get("content-type", "").partition(";")[0]
            if not response.is_success:
                result.outcome = "http_error"
            elif content_type.lower() == "text/event-stream":
                result.outcome = await read_sse(response, result, started, conversation_id)
        if result.outcome == "success":
            result.completion_ms = (perf_counter() - started) * 1000
    except (TimeoutError, httpx.TimeoutException):
        result.outcome = "timeout"
    except httpx.RequestError:
        result.outcome = "transport_error"
    except json.JSONDecodeError:
        result.outcome = "invalid_sse"
    return result


def percentiles(samples):
    samples = sorted(samples)

    def rank(fraction):
        return round(samples[ceil(len(samples) * fraction) - 1], 2) if samples else None

    return {"samples": len(samples), "p50": rank(0.5), "p95": rank(0.95)}


def summarize(results, elapsed):
    outcomes = Counter(result.outcome for result in results)
    http_status = Counter(result.http_status for result in results if result.http_status is not None)
    return {
        "requests": len(results),
        "http_status": dict(sorted(http_status.items())),
        "no_http_response": len(results) - sum(http_status.values()),
        "outcomes": dict(sorted(outcomes.items())),
        "elapsed_seconds": round(elapsed, 3),
        "successful_per_second": round(outcomes["success"] / elapsed, 2),
        "first_text_ms": percentiles(
            result.first_text_ms for result in results if result.first_text_ms is not None
        ),
        "completion_ms": percentiles(
            result.completion_ms for result in results if result.completion_ms is not None
        ),
    }


@asynccontextmanager
async def serve_loopback(app):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            app, http="h11", lifespan="off", access_log=False, log_level="warning",
            timeout_graceful_shutdown=3,
        ))
        runner = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(SERVER_TIMEOUT):
                while not server.started:
                    if runner.done():
                        await runner
                        raise RuntimeError("Máy chủ loopback đã dừng khi khởi động.")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(runner, timeout=SERVER_TIMEOUT)


async def run(levels, rounds):
    from fakeredis import FakeRedis

    from backend.app.api.v1.endpoints import chat
    from backend.app.core.security import create_access_token

    users, sessions = {}, {}
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)

    async def batch(clients):
        requests = []
        for client in clients:
            email = f"{uuid4()}@example.invalid"
            user = SimpleNamespace(id=uuid4(), email=email, is_active=True)
            sid = str(uuid4())
            users[email] = user
            sessions[sid] = SimpleNamespace(user_id=user.id, revoked_at=None, expires_at=expires_at)
            token = create_access_token(email, sid=sid)
            requests.append(measure_stream(client, token, str(uuid4()), str(uuid4())))

        started = perf_counter()
        results = await asyncio.gather(*requests)
        return results, perf_counter() - started

    summaries = []
    with (
        FakeRedis(decode_responses=True) as redis,
        patch.object(chat.chat_service, "get_langfuse_client", return_value=None),
    ):
        app = build_app(users, sessions, redis)
        async with serve_loopback(app) as origin, AsyncExitStack() as stack:
            # Mỗi vị trí tải dùng một kết nối riêng, tránh tranh chấp pool phía client.
            clients = [
                await stack.enter_async_context(httpx.AsyncClient(
                    base_url=origin, trust_env=False, timeout=REQUEST_TIMEOUT,
                    limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
                ))
                for _ in range(max(levels))
            ]
            # Kiểm tra auth và làm nóng một lượt trước khi đo.
            denied = await measure_stream(clients[0], None, "auth-check", "auth-check")
            if denied.http_status != 401:
                raise RuntimeError(f"Kiểm tra xác thực không trả HTTP 401 ({denied.http_status}, {denied.outcome}).")
            (warmup,), _ = await batch(clients[:1])
            if warmup.outcome != "success":
                raise RuntimeError(f"Lượt làm nóng thất bại ({warmup.http_status}, {warmup.outcome}).")
            for concurrency in levels:
                results = []
                elapsed = 0.0
                for _ in range(rounds):
                    batch_results, batch_elapsed = await batch(clients[:concurrency])
                    results.extend(batch_results)
                    elapsed += batch_elapsed
                summaries.append({"concurrency": concurrency, **summarize(results, elapsed)})
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, choices=range(1, 101), metavar="1..100", nargs="+")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Cần số đợt dương.")

    # Cô lập cấu hình trước khi import route, kể cả khi có .env hoặc biến môi trường cục bộ.
    with (
        TemporaryDirectory(prefix="puq-chat-smoke-") as scratch,
        patch("dotenv.main.DotEnv.dict", return_value={}),
        patch.dict("sys.modules", {
            "src.rag_core.lang_graph_rag": SimpleNamespace(
                workflow=SimpleNamespace(astream_events=model_events)
            ),
        }),
        patch.dict("os.environ", {
            "DATABASE_URL": f"sqlite:///{scratch}/unused.sqlite",
            "REDIS_URL": f"unix://{scratch}/unused.sock",
            "JWT_SECRET": token_urlsafe(48),
        }, clear=True),
    ):
        summaries = asyncio.run(run(args.concurrency or (1, 50, 100), args.rounds))

    print(json.dumps({
        "rounds": args.rounds,
        "request_timeout_seconds": REQUEST_TIMEOUT,
        "simulated_delays_ms": {
            "db_operation": DB_MS, "redis_operation": REDIS_MS,
            "model_first_token": MODEL_MS, "model_next_token": TOKEN_GAP_MS,
        },
        "results": summaries,
    }, indent=2))
    return int(any(row["outcomes"].get("success") != row["requests"] for row in summaries))


if __name__ == "__main__":
    raise SystemExit(main())
