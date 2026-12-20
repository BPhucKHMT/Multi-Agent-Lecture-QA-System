"""Benchmark SSE chat load on a loopback-only test FastAPI app."""

import argparse
import asyncio
import json
import socket
from collections import Counter
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from math import ceil
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import quote
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI

CHAT_PATH = "/api/v1/chat/stream"
QUESTION = "Test question"
ANSWER_PARTS = ("Test", " answer")
ANSWER = "".join(ANSWER_PARTS)
DB_MS = 10
REDIS_MS = 5
MODEL_MS = 75
TOKEN_GAP_MS = 25
REQUEST_TIMEOUT = 10
SERVER_TIMEOUT = 5
DB_SAMPLES = ContextVar("chat_db_samples", default=None)


def after_delay(ms, value=None):
    sleep(ms / 1000)
    return value


def build_app(users, sessions, fake_redis, *, mock_db):
    from backend.app import deps
    from backend.app.api.v1.endpoints import chat

    records = {deps.User: users, deps.UserSession: sessions}

    def new_db():
        # Separate mock session per request with read-only user and session maps.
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

    app = FastAPI()
    app.include_router(chat.router, prefix="/api/v1")
    app.dependency_overrides[chat.get_redis_binary] = lambda: None
    if fake_redis is not None:
        text_redis = SimpleNamespace(
            exists=partial(redis_call, fake_redis.exists),
            eval=partial(redis_call, fake_redis.eval),
        )
        app.dependency_overrides[deps.get_redis_dep] = lambda: text_redis
    if mock_db:
        app.dependency_overrides[deps.get_db] = new_db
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


@contextmanager
def measure_db_stages(service, pool):
    run_db = service._run_db
    stages = {
        service._load_stream_turn: "history_load",
        service._save_completed_turn: "history_save",
    }

    async def timed_run_db(operation, *args):
        samples = DB_SAMPLES.get()
        stage = stages.get(operation)
        if samples is None or stage is None:
            return await run_db(operation, *args)

        scheduled = perf_counter()

        def timed_operation(*args):
            started = perf_counter()
            samples[f"{stage}_schedule_ms"].append((started - scheduled) * 1000)
            try:
                return operation(*args)
            finally:
                samples[f"{stage}_worker_ms"].append((perf_counter() - started) * 1000)

        return await run_db(timed_operation, *args)

    with ExitStack() as stack:
        stack.enter_context(patch.object(service, "_run_db", timed_run_db))
        if pool is not None:
            connect = pool.connect

            def timed_checkout():
                samples = DB_SAMPLES.get()
                if samples is None:
                    return connect()
                started = perf_counter()
                try:
                    return connect()
                finally:
                    samples["pool_checkout_ms"].append((perf_counter() - started) * 1000)

            stack.enter_context(patch.object(pool, "connect", timed_checkout))
        yield


def seed_postgres(identities, expires_at):
    from backend.app.db.session import SessionLocal
    from backend.app.models.user import User, UserSession

    with SessionLocal.begin() as db:
        db.add_all([
            UserSession(
                id=sid, device_id="chat-smoke", refresh_token_hash="0" * 64,
                token_family_id=sid, expires_at=expires_at,
                user=User(id=user_id, email=email, username=user_id.hex, password_hash="unused"),
            )
            for email, user_id, sid in identities
        ])


@asynccontextmanager
async def serve_loopback(app):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            app, http="h11", workers=1, lifespan="off", access_log=False, log_level="warning",
            timeout_graceful_shutdown=3,
        ))
        runner = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(SERVER_TIMEOUT):
                while not server.started:
                    if runner.done():
                        await runner
                        raise RuntimeError("Loopback server exited during startup.")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(runner, timeout=SERVER_TIMEOUT)


async def run(levels, rounds, fake_redis, *, pool=None):
    from backend.app.api.v1.endpoints import chat
    from backend.app.core.security import create_access_token
    from backend.app.db.redis import get_redis

    users, sessions = {}, {}
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    samples = None

    async def batch(clients):
        identities = []
        requests = []
        for client in clients:
            email = f"{uuid4()}@example.invalid"
            user_id, sid = uuid4(), uuid4()
            identities.append((email, user_id, sid))
            token = create_access_token(email, sid=str(sid))
            requests.append((client, token, str(uuid4()), str(uuid4())))

        if pool is not None:
            await asyncio.to_thread(seed_postgres, identities, expires_at)
        else:
            for email, user_id, sid in identities:
                users[email] = SimpleNamespace(id=user_id, email=email, is_active=True)
                sessions[str(sid)] = SimpleNamespace(
                    user_id=user_id, revoked_at=None, expires_at=expires_at,
                )

        started = perf_counter()
        results = await asyncio.gather(*(measure_stream(*request) for request in requests))
        return results, perf_counter() - started

    # Attach sample bucket at the ASGI entry so late workers stay tagged to their concurrency level.
    async def measured_app(scope, receive, send):
        marker = DB_SAMPLES.set(samples)
        try:
            await app(scope, receive, send)
        finally:
            DB_SAMPLES.reset(marker)

    summaries = []
    with (
        patch.object(chat.chat_service, "get_langfuse_client", return_value=None),
        measure_db_stages(chat.chat_service, pool),
    ):
        app = build_app(users, sessions, fake_redis, mock_db=pool is None)
        async with serve_loopback(measured_app) as origin, AsyncExitStack() as stack:
            # One dedicated connection per concurrency slot to avoid client pool contention.
            clients = [
                await stack.enter_async_context(httpx.AsyncClient(
                    base_url=origin, trust_env=False, timeout=REQUEST_TIMEOUT,
                    limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
                ))
                for _ in range(max(levels))
            ]
            # Check auth and run one warmup turn before measuring.
            denied = await measure_stream(clients[0], None, "auth-check", "auth-check")
            if denied.http_status != 401:
                raise RuntimeError(f"Auth check did not return HTTP 401 ({denied.http_status}, {denied.outcome}).")
            (warmup,), _ = await batch(clients[:1])
            if warmup.outcome != "success":
                raise RuntimeError(f"Warmup turn failed ({warmup.http_status}, {warmup.outcome}).")
            # Route may still succeed when Redis fails, so verify the rate-limit key was created.
            if fake_redis is None and get_redis().dbsize() != 1:
                raise RuntimeError("Warmup turn did not create the Redis rate-limit key.")
            for concurrency in levels:
                samples = {
                    "history_load_schedule_ms": [], "history_load_worker_ms": [],
                    "history_save_schedule_ms": [], "history_save_worker_ms": [],
                }
                if pool is not None:
                    samples["pool_checkout_ms"] = []
                results = []
                elapsed = 0.0
                for _ in range(rounds):
                    batch_results, batch_elapsed = await batch(clients[:concurrency])
                    results.extend(batch_results)
                    elapsed += batch_elapsed
                summaries.append({
                    "concurrency": concurrency, **summarize(results, elapsed),
                    **{name: percentiles(values) for name, values in samples.items()},
                })
    return summaries


def run_postgres(levels, rounds, fake_redis):
    from alembic import command
    from alembic.config import Config

    from backend.app.db.session import engine
    from backend.app.models.user import Base

    try:
        # Create tables like real lifespan, then apply existing migrations.
        Base.metadata.create_all(engine)
        command.upgrade(Config(Path(__file__).resolve().parents[1] / "backend/alembic.ini"), "head")
        return asyncio.run(run(levels, rounds, fake_redis, pool=engine.pool))
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, choices=range(1, 101), metavar="1..100", nargs="+")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--postgres-bin", type=Path, help="Directory containing initdb and pg_ctl.")
    parser.add_argument("--redis-server", type=Path, help="Path to the redis-server executable.")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive.")

    levels = args.concurrency or (1, 50, 100)
    redis_version = None
    with TemporaryDirectory(prefix="puq-chat-smoke-") as scratch, ExitStack() as stack:
        database_url = f"sqlite:///{scratch}/unused.sqlite"
        if args.postgres_bin is not None:
            from scripts.temporary_postgres import temporary_postgres

            url = stack.enter_context(temporary_postgres(args.postgres_bin, Path(scratch) / "postgres"))
            database_url = url.render_as_string(hide_password=False)

        redis_socket = Path(scratch) / "unused.sock"
        if args.redis_server is not None:
            from scripts.temporary_redis import temporary_redis

            redis_socket = stack.enter_context(temporary_redis(args.redis_server))

        # Isolate config before importing routes, even when local .env or env vars exist.
        with (
            patch("dotenv.main.DotEnv.dict", return_value={}),
            patch.dict("sys.modules", {
                "src.rag_core.lang_graph_rag": SimpleNamespace(
                    workflow=SimpleNamespace(astream_events=model_events)
                ),
            }),
            patch.dict("os.environ", {
                "DATABASE_URL": database_url,
                "REDIS_URL": f"unix://{quote(str(redis_socket))}",
                "JWT_SECRET": token_urlsafe(48),
            }, clear=True),
            ExitStack() as clients,
        ):
            fake_redis = None
            if args.redis_server is None:
                from fakeredis import FakeRedis

                fake_redis = clients.enter_context(FakeRedis(decode_responses=True))
            else:
                from backend.app.db.redis import get_redis

                redis = clients.enter_context(get_redis())
                redis_version = redis.info("server")["redis_version"]

            if args.postgres_bin is not None:
                summaries = run_postgres(levels, args.rounds, fake_redis)
            else:
                summaries = asyncio.run(run(levels, args.rounds, fake_redis))

    print(json.dumps({
        "database": "postgres" if args.postgres_bin is not None else "mock",
        "redis": "redis-server" if args.redis_server is not None else "fake",
        "redis_transport": "unix" if args.redis_server is not None else "in-process",
        "redis_server_version": redis_version,
        "rounds": args.rounds,
        "request_timeout_seconds": REQUEST_TIMEOUT,
        "simulated_delays_ms": {
            "db_operation": DB_MS if args.postgres_bin is None else None,
            "redis_operation": REDIS_MS if args.redis_server is None else None,
            "model_first_token": MODEL_MS, "model_next_token": TOKEN_GAP_MS,
        },
        "results": summaries,
    }, indent=2))
    return int(any(row["outcomes"].get("success") != row["requests"] for row in summaries))


if __name__ == "__main__":
    raise SystemExit(main())
