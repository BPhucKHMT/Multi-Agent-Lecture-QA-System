import asyncio
import hashlib
import json
import os
import re
import time
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lupa.lua51 import LuaRuntime
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError, ResponseError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.api.v1.endpoints import chat as chat_endpoint
from backend.app.core.cache.semantic import SemanticCache
from backend.app.core.config import settings
from backend.app.models.user import Base, ChatHistory
from backend.app.services import chat as chat_service


PROMPT = "RAG là gì?"
PARAPHRASE = "Định nghĩa RAG là gì?"
VECTOR = np.array([1, 0], dtype=np.float32)


class CacheRedis:
    def __init__(self):
        self.hashes = {}
        self.pointers = {}
        self.indexes = {}
        self.expires_at = {}
        self.now = 0
        self.fail_read = False
        self.fail_write = False

    def get(self, key):
        return self.pointers.get(key)

    def hgetall(self, key):
        if self.fail_read:
            raise ConnectionError("Redis không khả dụng")
        if key in self.expires_at and self.expires_at[key] <= self.now:
            del self.expires_at[key]
            del self.hashes[key]
        return self.hashes.get(key, {})

    def eval(self, script, key_count, key, *args):
        if self.fail_write:
            raise ConnectionError("Redis không khả dụng")
        assert key_count == 1
        lua = LuaRuntime(encoding=None, unpack_returned_tuples=True)
        lua.globals()[b"KEYS"] = lua.table_from([key.encode()])
        lua.globals()[b"ARGV"] = lua.table_from([
            arg if isinstance(arg, bytes) else str(arg).encode() for arg in args
        ])
        lua.globals()[b"redis"] = lua.table_from({
            b"acl_check_cmd": lambda *_: True,
            b"call": self._command,
            b"pcall": self._command,
            b"error_reply": ResponseError,
        })
        result = lua.execute(script)
        if isinstance(result, ResponseError):
            raise result
        return result

    def _command(self, command, key, *args):
        key = key.decode()
        if command == b"HSET":
            fields = {
                field.decode(): value if field == b"embedding" else value.decode()
                for field, value in zip(args[::2], args[1::2], strict=True)
            }
            self.hashes.setdefault(key, {}).update(fields)
            return len(fields)
        if command == b"EXPIRE":
            if key not in self.hashes:
                return 0
            self.expires_at[key] = self.now + int(args[0])
            return 1
        if command == b"DEL":
            self.expires_at.pop(key, None)
            return int(self.hashes.pop(key, None) is not None)
        raise AssertionError(command)

    def ft(self, index_name):
        return CacheIndex(self, index_name)


class CacheIndex:
    def __init__(self, redis, name):
        self.redis = redis
        self.name = name

    def info(self):
        return self.redis.indexes[self.name]

    def create_index(self, _schema, *, definition):
        args = definition.args
        self.redis.indexes[self.name] = args[args.index("PREFIX") + 2]

    def search(self, query, *, query_params):
        assert query_params["vector"] == VECTOR.tobytes()
        scope = re.search(r"@cache_scope:\{([^}]+)\}", query.get_args()[0])[1]
        scope = query_params[scope[1:]] if scope.startswith("$") else scope
        prefix = self.redis.indexes[self.name]
        return SimpleNamespace(docs=[
            SimpleNamespace(id=key, distance="0", **item)
            for key in list(self.redis.hashes)
            if key.startswith(prefix)
            if (item := self.redis.hgetall(key))
            if item["cache_scope"] == scope
        ])


@pytest.fixture
def cache_chat(monkeypatch):
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine, tables=[ChatHistory.__table__])
    users = [uuid.uuid4(), uuid.uuid4()]
    user = SimpleNamespace(id=users[0])
    redis = CacheRedis()
    generated = []

    class Workflow:
        async def astream_events(self, state, **_kwargs):
            generated.append(state)
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": "tutor"},
                "data": {"output": {"response": {
                    "text": f"Câu trả lời tổng hợp từ dữ liệu kiểm thử số {len(generated)}.",
                    "type": "rag",
                }}},
            }

    def session():
        with Session(engine) as db:
            yield db

    monkeypatch.setattr(chat_service, "workflow", Workflow())
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", True)
    monkeypatch.setattr(SemanticCache, "__init__", lambda cache, client: setattr(cache, "redis", client))
    monkeypatch.setattr(SemanticCache, "_embed", lambda *_: VECTOR)
    app = FastAPI()
    app.include_router(chat_endpoint.router, prefix="/api/v1")
    app.dependency_overrides = {
        chat_endpoint.get_db: session,
        chat_endpoint.get_current_user: lambda: user,
        chat_endpoint.get_redis_binary: lambda: redis,
        chat_endpoint.limit_chat_rate: lambda: None,
    }

    with TestClient(app) as client, Session(engine) as db:
        def request(prompt=PROMPT, conversation="fixture"):
            response = client.post("/api/v1/chat/stream", json={
                "user_message": prompt,
                "conversation_id": conversation,
            })
            assert response.status_code == 200
            frames = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
            assert frames[-1] == "[DONE]"
            metadata = json.loads(frames[-2])
            assert metadata["type"] == "metadata"
            return metadata["response"]

        yield request, db, redis, user, users, generated
    engine.dispose()


@pytest.mark.parametrize("boundary", ["user", "conversation", "history"])
@pytest.mark.parametrize("prompt", [PROMPT, PARAPHRASE], ids=["exact", "vector"])
def test_cache_misses_outside_originating_context(cache_chat, boundary, prompt):
    request, _, _, user, users, generated = cache_chat
    first = request()

    if boundary == "user":
        user.id = users[1]
    conversation = "other-fixture" if boundary == "conversation" else "fixture"

    second = request(prompt, conversation)
    assert second["text"] != first["text"]
    assert len(generated) == 2


@pytest.mark.parametrize("prompt,hit_type", [(PROMPT, "exact"), (PARAPHRASE, "semantic_hybrid")])
def test_cache_hit_in_same_context_persists_both_messages(cache_chat, prompt, hit_type):
    request, db, redis, user, _, generated = cache_chat
    first = request()
    assert len(redis.hashes) == 1
    assert not redis.pointers
    # Khôi phục snapshot trước lượt đầu để chạy lại với cùng ngữ cảnh.
    db.query(ChatHistory).delete()
    db.commit()

    second = request(prompt)
    assert second["text"] == first["text"]
    assert second["metadata"]["cache_hit_type"] == hit_type
    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory)).all()
    assert len(rows) == 2
    assert {row.role: row.content for row in rows} == {"user": prompt, "assistant": first["text"]}
    assert [(row.user_id, row.session_id) for row in rows] == [(user.id, "fixture")] * 2
    assistant = next(row for row in rows if row.role == "assistant")
    assert assistant.agent_type == "cache"
    assert assistant.metadata_json == second


def test_repeated_prompt_embeds_once_per_turn(cache_chat, monkeypatch):
    request, _, redis, _, _, generated = cache_chat
    embedded = []

    def embed(_cache, prompt):
        embedded.append(prompt)
        return VECTOR

    monkeypatch.setattr(SemanticCache, "_embed", embed)

    assert request()["text"] != request()["text"]
    assert len(generated) == 2
    assert embedded == [PROMPT, PROMPT]
    assert len(redis.hashes) == 2
    assert all(item["embedding"] == VECTOR.tobytes() for item in redis.hashes.values())


@pytest.fixture(params=["fake", "redis-stack"])
def expiring_cache(request, monkeypatch):
    monkeypatch.setattr(SemanticCache, "_embed", lambda *_: VECTOR)
    monkeypatch.setattr(settings, "SEMANTIC_CACHE_VECTOR_DIM", VECTOR.size)
    cache = SemanticCache.__new__(SemanticCache)
    if request.param == "fake":
        cache.redis = CacheRedis()

        def wait_for_expiry(ttl):
            cache.redis.now += ttl

        yield cache, wait_for_expiry
        return

    name = f"puq-ttl-test:{uuid.uuid4().hex}"
    cache.index_name = name
    cache.item_prefix = f"{name}:item:"
    url = os.getenv("TEST_REDIS_URL", "redis://127.0.0.1:6379/0")
    with Redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=2) as client:
        try:
            client.execute_command("FT._LIST")
        except (RedisConnectionError, ResponseError) as exc:
            if isinstance(exc, RedisConnectionError) or "unknown command" in str(exc).lower():
                if "TEST_REDIS_URL" not in os.environ:
                    pytest.skip("Redis Stack không khả dụng trên cổng local 6379")
            raise

        cache.redis = client

        def wait_for_expiry(ttl):
            time.sleep(ttl + 0.1)

        try:
            yield cache, wait_for_expiry
        finally:
            if name.encode() in client.execute_command("FT._LIST"):
                client.ft(name).dropindex(delete_documents=True)


@pytest.mark.parametrize("prompt,hit_type", [(PROMPT, "exact"), (PARAPHRASE, "semantic_hybrid")])
def test_exact_and_semantic_hits_share_expiry(expiring_cache, prompt, hit_type):
    cache, wait_for_expiry = expiring_cache
    response = {"text": "Câu trả lời tổng hợp từ dữ liệu kiểm thử thời gian hết hạn.", "type": "rag"}
    scope = uuid.uuid4().hex
    ttl = 2
    cache.set_sync(PROMPT, response, scope=scope, query_vector=VECTOR, expire=ttl)

    hit, _ = asyncio.run(cache.get(prompt, scope=scope))
    assert hit["metadata"]["cache_hit_type"] == hit_type
    assert hit["text"] == response["text"]

    wait_for_expiry(ttl)

    miss, _ = asyncio.run(cache.get(prompt, scope=scope))
    assert miss is None


@pytest.mark.parametrize("prompt", [PROMPT, PARAPHRASE], ids=["exact", "vector"])
def test_legacy_global_entries_are_ignored(cache_chat, prompt):
    request, _, redis, _, _, generated = cache_chat
    legacy_key = "semantic_cache:item:legacy"
    legacy_answer = "Câu trả lời cũ từ dữ liệu kiểm thử của tài khoản khác."
    digest = hashlib.sha256(PROMPT.lower().encode()).hexdigest()
    redis.indexes["idx:semantic_cache"] = "semantic_cache:item:"
    redis.pointers[f"semantic_cache:exact:{digest}"] = legacy_key
    redis.hashes[legacy_key] = {
        "cache_scope": "global",
        "quality_status": "ok",
        "prompt": PROMPT,
        "response_text": legacy_answer,
        "response_json": json.dumps({"text": legacy_answer, "type": "rag"}),
    }

    assert request(prompt)["text"] != legacy_answer
    assert len(generated) == 1


@pytest.mark.parametrize("operation", ["read", "write"])
def test_cache_failure_keeps_stream_and_persistence(cache_chat, operation):
    request, db, redis, _, _, generated = cache_chat
    setattr(redis, f"fail_{operation}", True)

    response = request()
    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory)).all()
    assert len(rows) == 2
    assert {row.role: row.content for row in rows} == {"user": PROMPT, "assistant": response["text"]}
    assert not redis.hashes
    assert not redis.pointers
    assert not redis.expires_at


def test_cache_initialization_failure_keeps_stream_and_persistence(cache_chat, monkeypatch):
    request, db, _, _, _, generated = cache_chat

    def fail_init(*_):
        raise RuntimeError("Không khởi tạo được cache")

    monkeypatch.setattr(SemanticCache, "__init__", fail_init)

    response = request()
    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory)).all()
    assert len(rows) == 2
    assert {row.role: row.content for row in rows} == {"user": PROMPT, "assistant": response["text"]}
