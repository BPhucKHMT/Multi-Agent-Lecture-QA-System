import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
import pytest
from fakeredis import FakeRedis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lupa.lua51 import LuaRuntime
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import NoPermissionError, OutOfMemoryError, ResponseError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.api.v1.endpoints import chat as chat_endpoint
from backend.app.core.cache.semantic import SemanticCache
from backend.app.core.config import settings
from backend.app.models.user import Base, ChatHistory, User
from backend.app.services import chat as chat_service
from src.rag_core import resource_manager


PROMPT = "RAG là gì?"
PARAPHRASE = "Định nghĩa RAG là gì?"
VECTOR = np.array([1, 0], dtype=np.float32)


class CacheRedis:
    def __init__(self):
        self.hashes = {}
        self.pointers = {}
        self.answers = FakeRedis()
        self.indexes = {}
        self.expires_at = {}
        self.now = 0
        self.fail_read = False
        self.fail_write = False
        self.denied_command = None
        self.memory_full = False

    def get(self, key):
        if self.fail_read:
            raise ConnectionError("Redis không khả dụng")
        return self.pointers.get(key) or self.answers.get(key)

    def set(self, key, value, *, ex):
        if self.fail_write:
            raise ConnectionError("Redis không khả dụng")
        return self.answers.set(key, value, ex=ex)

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
        write_seen = False

        def call(command, key, *args):
            nonlocal write_seen
            if command == self.denied_command:
                raise ResponseError(f"NOPERM {command.decode()}")
            if command == b"HSET" and self.memory_full and not write_seen:
                raise OutOfMemoryError("OOM command not allowed when used memory > 'maxmemory'.")
            write_seen |= command in (b"HSET", b"EXPIRE")
            return self._command(command, key, *args)

        def pcall(*args):
            try:
                return call(*args)
            except ResponseError as exc:
                return lua.table_from({b"err": str(exc).encode()})

        lua.globals()[b"redis"] = lua.table_from({
            b"replicate_commands": lambda: True,
            b"call": call,
            b"pcall": pcall,
        })
        result = lua.execute(script)
        if not isinstance(result, int):
            raise ResponseError(result[b"err"].decode())
        return result

    def _command(self, command, key, *args):
        key = key.decode()
        if command == b"HSET":
            if len(args) % 2:
                raise ResponseError("ERR wrong number of arguments for 'hset' command")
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
def cache_chat(monkeypatch, chat_body_without_quota):
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine, tables=[User.__table__, ChatHistory.__table__])
    users = [uuid.uuid4(), uuid.uuid4()]
    with Session(engine) as db:
        db.add_all(
            User(id=user_id, email=f"user{index}@example.test", username=f"user{index}", password_hash="unused")
            for index, user_id in enumerate(users)
        )
        db.commit()
    user = SimpleNamespace(id=users[0])
    redis = CacheRedis()
    generated = []

    class Workflow:
        route = "tutor"
        response = {
            "type": "rag",
            "video_url": ["https://example.test/video"],
            "title": ["Bài giảng RAG"],
            "filename": ["lecture"],
            "start_timestamp": ["00:00"],
            "end_timestamp": ["00:30"],
            "confidence": ["high"],
        }

        async def astream_events(self, state, **_kwargs):
            generated.append(state)
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": self.route},
                "data": {"output": {"response": {
                    "text": f"Câu trả lời tổng hợp từ dữ liệu kiểm thử số {len(generated)}.",
                    **self.response,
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
        chat_endpoint.limit_chat_rate: chat_body_without_quota,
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


@pytest.mark.parametrize("boundary", ["user", "conversation"])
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


@pytest.fixture
def shared_corpus(monkeypatch, tmp_path):
    monkeypatch.setattr(chat_service, "SHARED_ANSWER_CACHE_ENABLED", True)
    monkeypatch.setenv("PUQ_CHUNKS_DIR", str(tmp_path))
    chunks = tmp_path / "chunks_recursive.json"
    chunks.write_text('[{"page_content": "Phiên bản A"}]', encoding="utf-8")
    monkeypatch.setattr(resource_manager, "_vector_db", SimpleNamespace(get_documents=list))
    monkeypatch.setattr(resource_manager, "_corpus_revision", None)
    _reload_corpus(monkeypatch)
    return chunks


def _reload_corpus(monkeypatch):
    monkeypatch.setattr(resource_manager, "_documents", None)
    resource_manager.get_documents()


def _publish(chunks, content):
    replacement = chunks.with_suffix(".tmp")
    replacement.write_text(content, encoding="utf-8")
    replacement.replace(chunks)


def test_shared_first_turn_hit_across_users(cache_chat, shared_corpus, monkeypatch):
    request, db, redis, user, users, generated = cache_chat
    monkeypatch.setattr(chat_service, "SEMANTIC_CACHE_ENABLED", False)
    first = request()
    user.id = users[1]

    variant = "rag  LÀ GÌ?"
    second = request(variant, conversation="other-fixture")

    assert second["text"] == first["text"]
    assert second["video_url"] == first["video_url"]
    assert second["metadata"]["cache_hit_type"] == "shared_exact"
    assert len(generated) == 1
    key, = redis.answers.keys()
    assert 0 < redis.answers.ttl(key) <= 86400
    rows = db.scalars(select(ChatHistory).where(ChatHistory.user_id == user.id)).all()
    assert {row.role: row.content for row in rows} == {
        "user": variant, "assistant": first["text"],
    }
    assert {row.session_id for row in rows} == {"other-fixture"}


def test_shared_cache_skips_follow_up_reads_and_writes(cache_chat, shared_corpus):
    request, _, redis, user, users, generated = cache_chat
    first = request()
    user.id = users[1]
    request(PARAPHRASE)

    assert request()["text"] != first["text"]
    assert len(generated[-1]["messages"]) == 3
    follow_up = "BM25 hoạt động như thế nào?"
    request(follow_up)
    assert len(redis.answers.keys()) == 2
    request(follow_up, conversation="new")
    assert len(generated) == 5


@pytest.mark.parametrize("route", ["quiz", "math", "coding", "direct", "tutor"])
def test_shared_cache_skips_ineligible_answers(cache_chat, shared_corpus, route, monkeypatch):
    request, _, redis, user, users, generated = cache_chat
    # Kiểm tra cả trường hợp route khác trả về response giống RAG.
    monkeypatch.setattr(chat_service.workflow, "route", route)
    if route == "tutor":
        monkeypatch.setitem(chat_service.workflow.response, "confidence", ["zero"])

    request()
    user.id = users[1]
    request()

    assert len(generated) == 2
    assert not redis.answers.keys()


def test_shared_cache_misses_after_corpus_publication(cache_chat, shared_corpus, monkeypatch):
    request, _, _, user, users, generated = cache_chat
    first = request()
    user.id = users[1]
    assert request(conversation="before-update")["text"] == first["text"]
    _publish(shared_corpus, '[{"page_content": "Phiên bản B"}]')
    _reload_corpus(monkeypatch)

    assert request(conversation="after-update")["text"] != first["text"]
    assert len(generated) == 2


def test_shared_cache_keys_by_loaded_corpus_not_disk(cache_chat, shared_corpus, monkeypatch):
    request, _, _, user, users, generated = cache_chat
    _publish(shared_corpus, '[{"page_content": "Phiên bản B"}]')
    stale = request()
    _reload_corpus(monkeypatch)
    user.id = users[1]

    assert request()["text"] != stale["text"]
    assert len(generated) == 2


@pytest.mark.parametrize("missing", ["flag", "corpus"])
def test_shared_cache_requires_flag_and_corpus(cache_chat, shared_corpus, missing, monkeypatch):
    request, _, redis, user, users, generated = cache_chat
    if missing == "flag":
        monkeypatch.setattr(chat_service, "SHARED_ANSWER_CACHE_ENABLED", False)
    else:
        shared_corpus.unlink()
        _reload_corpus(monkeypatch)
    first = request()
    user.id = users[1]

    assert request()["text"] != first["text"]
    assert len(generated) == 2
    assert not redis.answers.keys()


@pytest.mark.parametrize("operation", ["read", "write"])
def test_shared_cache_failure_keeps_stream_and_persistence(cache_chat, shared_corpus, operation):
    request, db, redis, _, _, generated = cache_chat
    setattr(redis, f"fail_{operation}", True)

    response = request()

    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory)).all()
    assert {row.role: row.content for row in rows} == {"user": PROMPT, "assistant": response["text"]}
    assert not redis.answers.keys()


@pytest.mark.parametrize("change", ["order", "role", "content"])
@pytest.mark.parametrize("prompt,hit_type", [(PROMPT, "exact"), (PARAPHRASE, "semantic_hybrid")])
def test_cache_misses_when_ordered_nonempty_history_changes(cache_chat, change, prompt, hit_type):
    request, db, _, user, _, generated = cache_chat
    original = [("user", "Câu hỏi trước."), ("assistant", "Câu trả lời trước.")]
    changed = original.copy()
    if change == "order":
        changed.reverse()
    elif change == "role":
        changed[0] = ("assistant", original[0][1])
    else:
        changed[0] = (original[0][0], "Câu hỏi khác.")

    def restore(history):
        db.query(ChatHistory).delete()
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        db.add_all([
            ChatHistory(
                user_id=user.id, session_id="fixture", role=role, content=content,
                created_at=start + timedelta(seconds=offset),
            )
            for offset, (role, content) in enumerate(history)
        ])
        db.commit()

    restore(original)
    first = request()
    restore(original)
    hit = request(prompt)
    assert hit["metadata"]["cache_hit_type"] == hit_type
    assert hit["text"] == first["text"]
    assert len(generated) == 1

    restore(changed)
    assert request(prompt)["text"] != first["text"]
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

    url = os.getenv("TEST_REDIS_URL")
    if not url:
        pytest.skip("Chưa đặt TEST_REDIS_URL cho Redis Stack kiểm thử")

    name = f"puq-ttl-test:{uuid.uuid4().hex}"
    cache.index_name = name
    cache.item_prefix = f"{name}:item:"
    with Redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=2) as client:
        client.execute_command("FT._LIST")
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

    hit, hit_vector = asyncio.run(cache.get(prompt, scope=scope))
    assert hit["metadata"]["cache_hit_type"] == hit_type
    assert hit["text"] == response["text"]
    assert hit_vector is None

    wait_for_expiry(ttl)

    miss, miss_vector = asyncio.run(cache.get(prompt, scope=scope))
    assert miss is None
    assert miss_vector is VECTOR


@pytest.mark.parametrize("command", [b"HSET", b"EXPIRE"])
@pytest.mark.parametrize("existing", [False, True])
def test_denied_cache_write_preserves_record_and_expiry(command, existing):
    cache = SemanticCache.__new__(SemanticCache)
    cache.redis = CacheRedis()
    scope = uuid.uuid4().hex
    original = {"text": "Câu trả lời cũ từ dữ liệu kiểm thử quyền ghi cache.", "type": "rag"}
    if existing:
        cache.set_sync(PROMPT, original, scope=scope, query_vector=VECTOR, expire=10)
        assert len(cache.redis.hashes) == len(cache.redis.expires_at) == 1
    hashes = {key: item.copy() for key, item in cache.redis.hashes.items()}
    expiry = cache.redis.expires_at.copy()
    cache.redis.denied_command = command

    replacement = {"text": "Câu trả lời mới từ dữ liệu kiểm thử quyền ghi cache.", "type": "rag"}
    cache.set_sync(PROMPT, replacement, scope=scope, query_vector=VECTOR, expire=20)

    assert cache.redis.hashes == hashes
    assert cache.redis.expires_at == expiry

    cache.redis.denied_command = None
    cache.set_sync(PROMPT, replacement, scope=scope, query_vector=VECTOR, expire=20)
    key, = cache.redis.hashes
    assert cache.redis.hashes[key]["response_text"] == replacement["text"]
    assert cache.redis.expires_at == {key: 20}


@pytest.fixture
def isolated_redis():
    executable = os.getenv("TEST_REDIS_SERVER")
    if not executable:
        pytest.skip("Chưa đặt TEST_REDIS_SERVER cho Redis kiểm thử cục bộ")

    with TemporaryDirectory(prefix="puq-redis-", dir=".") as directory:
        socket_path = os.path.join(os.path.relpath(directory), "redis.sock")
        with subprocess.Popen(
            [
                os.path.abspath(executable), "--port", "0", "--unixsocket", "redis.sock",
                "--unixsocketperm", "700", "--save", "", "--appendonly", "no",
                "--maxmemory-policy", "noeviction",
            ],
            cwd=directory,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process, Redis(unix_socket_path=socket_path, socket_timeout=1) as client:
            try:
                for _ in range(100):
                    try:
                        client.ping()
                    except RedisConnectionError:
                        if process.poll() is not None:
                            pytest.fail("Tiến trình Redis kiểm thử đã dừng trước khi sẵn sàng")
                        time.sleep(0.02)
                    else:
                        break
                else:
                    pytest.fail("Hết thời gian chờ Redis kiểm thử")

                yield client
            finally:
                process.kill()


def test_cache_insert_and_refresh_without_hget(isolated_redis, monkeypatch):
    cache = SemanticCache.__new__(SemanticCache)
    monkeypatch.setattr(cache, "ensure_index", lambda: None)
    username = "cache-writer"
    password = uuid.uuid4().hex
    scope = uuid.uuid4().hex
    key = cache._exact_key(PROMPT.lower(), scope)
    assert isolated_redis.acl_setuser(
        username,
        enabled=True,
        passwords=[f"+{password}"],
        keys=[f"{cache.item_prefix}*"],
        commands=["+eval", "+hgetall", "+hset", "+expire", "-hget"],
    )

    with Redis(
        unix_socket_path=isolated_redis.connection_pool.connection_kwargs["path"],
        username=username,
        password=password,
        socket_timeout=1,
    ) as client:
        cache.redis = client
        with pytest.raises(NoPermissionError):
            client.hget(key, "quality_status")

        for answer, min_ttl, ttl in [
            ("Câu trả lời lúc tạo mới từ dữ liệu kiểm thử quyền Redis.", 0, 30),
            ("Câu trả lời lúc làm mới từ dữ liệu kiểm thử quyền Redis.", 30, 120),
        ]:
            response = {"text": answer, "type": "rag"}
            cache.set_sync(PROMPT, response, scope=scope, query_vector=VECTOR, expire=ttl)

            cached, _ = asyncio.run(cache.get(PROMPT, scope=scope))
            assert cached is not None
            assert cached["text"] == answer
            assert cached["metadata"]["cache_hit_type"] == "exact"
            assert min_ttl < isolated_redis.ttl(key) <= ttl


@pytest.mark.parametrize("backend", ["fake", "redis-server"])
def test_cache_writer_honors_maxmemory(request, monkeypatch, backend):
    cache = SemanticCache.__new__(SemanticCache)
    cache.redis = CacheRedis() if backend == "fake" else request.getfixturevalue("isolated_redis")
    monkeypatch.setattr(cache, "ensure_index", lambda: None)
    scope = uuid.uuid4().hex
    new_scope = uuid.uuid4().hex
    key = cache._exact_key(PROMPT.lower(), scope)
    new_key = cache._exact_key(PROMPT.lower(), new_scope)
    original = {"text": "Câu trả lời cũ từ dữ liệu kiểm thử giới hạn bộ nhớ.", "type": "rag"}
    replacement = {"text": "Câu trả lời mới từ dữ liệu kiểm thử giới hạn bộ nhớ.", "type": "rag"}
    cache.set_sync(PROMPT, original, scope=scope, query_vector=VECTOR, expire=60)
    stored = cache.redis.hgetall(key).copy()
    assert stored

    if backend == "fake":
        cache.redis.memory_full = True
    else:
        assert cache.redis.config_set("maxmemory", 1)
        with pytest.raises(OutOfMemoryError):
            cache.redis.hset(new_key, "quality_status", "ok")

    cache.set_sync(PROMPT, replacement, scope=new_scope, query_vector=VECTOR, expire=120)
    cache.set_sync(PROMPT, replacement, scope=scope, query_vector=VECTOR, expire=120)

    assert not cache.redis.hgetall(new_key)
    assert cache.redis.hgetall(key) == stored
    if backend == "fake":
        assert cache.redis.expires_at == {key: 60}
    else:
        assert 0 < cache.redis.ttl(key) <= 60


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
