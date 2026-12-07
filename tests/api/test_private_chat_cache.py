import hashlib
import json
import re
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.api.v1.endpoints import chat as chat_endpoint
from backend.app.core.cache.semantic import SemanticCache
from backend.app.models.user import Base, ChatHistory
from backend.app.services import chat as chat_service


PROMPT = "RAG là gì?"
PARAPHRASE = "Định nghĩa RAG là gì?"


class CacheRedis:
    def __init__(self):
        self.hashes = {}
        self.pointers = {}
        self.indexes = {}
        self.ttls = {}
        self.fail_read = False
        self.fail_write = False

    def get(self, key):
        return self.pointers.get(key)

    def hgetall(self, key):
        if self.fail_read:
            raise ConnectionError("Redis không khả dụng")
        return self.hashes.get(key, {})

    def eval(self, _script, key_count, key, ttl, *fields):
        if self.fail_write:
            raise ConnectionError("Redis không khả dụng")
        assert key_count == 1
        self.hashes[key] = dict(zip(fields[::2], fields[1::2], strict=True))
        self.ttls[key] = ttl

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
        assert query_params["vector"] == b"\x00" * 8
        scope = re.search(r"@cache_scope:\{([^}]+)\}", query.get_args()[0])[1]
        scope = query_params[scope[1:]] if scope.startswith("$") else scope
        prefix = self.redis.indexes[self.name]
        return SimpleNamespace(docs=[
            SimpleNamespace(id=key, distance="0", **item)
            for key, item in self.redis.hashes.items()
            if key.startswith(prefix) and item["cache_scope"] == scope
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
    monkeypatch.setattr(SemanticCache, "_embed", lambda *_: np.zeros(2, dtype=np.float32))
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
    assert redis.ttls.keys() == redis.hashes.keys()
    assert next(iter(redis.ttls.values())) > 0
    assert not redis.pointers
    # Khôi phục snapshot trước lượt đầu để chạy lại với cùng ngữ cảnh.
    db.query(ChatHistory).delete()
    db.commit()

    second = request(prompt)
    assert second["text"] == first["text"]
    assert second["metadata"]["cache_hit_type"] == hit_type
    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory).order_by(ChatHistory.created_at)).all()
    assert [(row.role, row.content) for row in rows] == [
        ("user", prompt),
        ("assistant", first["text"]),
    ]
    assert [(row.user_id, row.session_id) for row in rows] == [(user.id, "fixture")] * 2
    assert rows[1].agent_type == "cache"
    assert rows[1].metadata_json == second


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


def test_cache_failure_keeps_stream_and_persistence(cache_chat):
    request, db, redis, _, _, generated = cache_chat
    redis.fail_read = redis.fail_write = True

    response = request()
    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory).order_by(ChatHistory.created_at)).all()
    assert [row.content for row in rows] == [PROMPT, response["text"]]
    assert not redis.hashes
    assert not redis.pointers
    assert not redis.ttls


def test_cache_initialization_failure_keeps_stream_and_persistence(cache_chat, monkeypatch):
    request, db, _, _, _, generated = cache_chat

    def fail_init(*_):
        raise RuntimeError("Không khởi tạo được cache")

    monkeypatch.setattr(SemanticCache, "__init__", fail_init)

    response = request()
    assert len(generated) == 1
    rows = db.scalars(select(ChatHistory).order_by(ChatHistory.created_at)).all()
    assert [row.content for row in rows] == [PROMPT, response["text"]]
