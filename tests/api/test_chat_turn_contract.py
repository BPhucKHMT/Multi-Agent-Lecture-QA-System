import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from backend.app.api.v1.endpoints import chat
from backend.app.models.user import Base, ChatHistory, User

service = chat.chat_service


@pytest.fixture
def chat_api(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'chat.sqlite'}")
    Base.metadata.create_all(engine)
    user_id = uuid.uuid4()
    with Session(engine) as db:
        db.add(User(id=user_id, email="chat@example.test", username="chat", password_hash="unused"))
        db.commit()

    def get_db():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(chat.router)
    app.dependency_overrides.update({
        chat.get_db: get_db,
        chat.get_current_user: lambda: SimpleNamespace(id=user_id),
        chat.get_redis_binary: lambda: None,
        chat.limit_chat_rate: lambda: None,
    })
    monkeypatch.setattr(service, "get_langfuse_client", lambda: None)
    monkeypatch.setattr(service, "SEMANTIC_CACHE_ENABLED", False)
    with TestClient(app) as client:
        yield client, engine, user_id
    engine.dispose()


def events(response):
    assert response.status_code == 200
    return [
        json.loads(line[6:]) if line[6:] != "[DONE]" else "[DONE]"
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


class Workflow:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.inputs = []

    async def astream_events(self, state, **_kwargs):
        self.inputs.append([message.content for message in state["messages"]])
        answer = next(self.answers)
        if answer is None:
            raise RuntimeError("fixture failure")
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": "direct"},
            "data": {"output": {"response": {"text": answer, "type": "direct"}}},
        }


def test_api_retries_and_recovers_a_saved_turn(chat_api, monkeypatch):
    client, _, _ = chat_api
    workflow = Workflow(None, "Câu trả lời đã lưu")
    monkeypatch.setattr(service, "workflow", workflow)
    payload = {"conversation_id": "first", "turn_id": str(uuid.uuid4()), "user_message": "Câu hỏi"}

    failure = events(client.post("/chat/stream", json=payload))
    assert failure[0]["type"] == "error"
    success = events(client.post("/chat/stream", json=payload))
    assert success[-1] == "[DONE]"
    assert success[-2]["response"]["text"] == "Câu trả lời đã lưu"
    assert events(client.post("/chat/stream", json=payload)) == success
    assert workflow.inputs == [["Câu hỏi"], ["Câu hỏi"]]
    history = client.get("/chat/history", params={"session_id": "first"}).json()
    assert [(row["role"], row["content"]) for row in history] == [
        ("user", "Câu hỏi"), ("assistant", "Câu trả lời đã lưu"),
    ]


def test_api_history_returns_newest_page_of_one_session(chat_api, monkeypatch):
    client, engine, user_id = chat_api
    with Session(engine) as db:
        db.add_all([
            ChatHistory(user_id=user_id, session_id="first", role="user", content=f"Tin {i}")
            for i in range(55)
        ] + [ChatHistory(user_id=user_id, session_id="second", role="user", content="Phiên khác")])
        db.commit()

    assert [row["content"] for row in client.get("/chat/history").json()] == ["Phiên khác"]
    first = client.get("/chat/history", params={"session_id": "first"}).json()
    assert [row["content"] for row in first] == [f"Tin {i}" for i in range(5, 55)]
    workflow = Workflow("OK")
    monkeypatch.setattr(service, "workflow", workflow)
    monkeypatch.setattr(service, "MAX_HISTORY_MESSAGES", 4)
    client.post("/chat/stream", json={"conversation_id": "first", "user_message": "Câu mới"})
    assert workflow.inputs == [[*(f"Tin {i}" for i in range(51, 55)), "Câu mới"]]


def test_api_sends_sse_error_on_history_failure(chat_api):
    client, engine, _ = chat_api

    @event.listens_for(engine, "before_cursor_execute")
    def fail_history(*_args):
        raise RuntimeError("fixture history read failure")

    frames = events(client.post("/chat/stream", json={"conversation_id": "first", "user_message": "Hỏi"}))
    assert frames[0]["type"] == "error"
    assert len(frames) == 2 and frames[-1] == "[DONE]"


def test_api_cache_hit_commit_failure_is_retriable(chat_api, monkeypatch):
    client, engine, user_id = chat_api
    response = {"text": "Câu trả lời trong cache", "type": "direct"}

    class Cached:
        def __init__(self, _client):
            pass

        async def get(self, _prompt, *, scope):
            assert scope == service.conversation_cache_scope(user_id, "first", [])
            return response, None

    workflow = Workflow()
    monkeypatch.setattr(service, "workflow", workflow)
    monkeypatch.setattr(service, "SEMANTIC_CACHE_ENABLED", True)
    monkeypatch.setattr(service, "SemanticCache", Cached)
    client.app.dependency_overrides[chat.get_redis_binary] = lambda: object()
    payload = {"conversation_id": "first", "turn_id": str(uuid.uuid4()), "user_message": "Hỏi"}

    def fail_insert(_connection, _cursor, statement, *_args):
        if statement.startswith("INSERT INTO chat_history"):
            raise RuntimeError("fixture write failure")

    event.listen(engine, "before_cursor_execute", fail_insert)
    try:
        frames = events(client.post("/chat/stream", json=payload))
    finally:
        event.remove(engine, "before_cursor_execute", fail_insert)
    assert frames[-2]["type"] == "error"
    assert any(frame.get("type") == "token" for frame in frames[:-1])
    assert not any(frame.get("type") == "metadata" for frame in frames[:-1])
    assert client.get("/chat/history").json() == []

    frames = events(client.post("/chat/stream", json=payload))
    assert frames[-2]["response"] == response
    assert not workflow.inputs
    assert len(client.get("/chat/history").json()) == 2


def test_api_uses_stable_session_when_only_turn_id_is_supplied(chat_api, monkeypatch):
    client, _, _ = chat_api
    workflow = Workflow("OK")
    monkeypatch.setattr(service, "workflow", workflow)
    turn_id = str(uuid.uuid4())
    payload = {"turn_id": turn_id, "user_message": "Câu hỏi"}
    first = events(client.post("/chat/stream", json=payload))

    assert first[-2]["conversation_id"] == turn_id
    assert events(client.post("/chat/stream", json=payload)) == first
    different = events(client.post("/chat/stream", json={**payload, "user_message": "Khác"}))
    assert different[-2]["type"] == "error"
    assert workflow.inputs == [["Câu hỏi"]]


@pytest.mark.parametrize("key", ["conversation_id", "turn_id"])
def test_api_rejects_an_id_wider_than_storage(chat_api, key):
    client, _, _ = chat_api
    response = client.post("/chat/stream", json={"user_message": "Hỏi", key: "a" * 101})
    assert response.status_code == 422


def test_api_concurrent_attempts_share_one_committed_answer(chat_api, monkeypatch):
    client, _, _ = chat_api
    barrier = threading.Barrier(2)

    class ConcurrentWorkflow:
        async def astream_events(self, *_args, **_kwargs):
            attempt = await asyncio.to_thread(barrier.wait, 5)
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": "direct"},
                "data": {"output": {"response": {"text": f"Đáp án {attempt}", "type": "direct"}}},
            }

    monkeypatch.setattr(service, "workflow", ConcurrentWorkflow())
    payload = {"conversation_id": "first", "turn_id": str(uuid.uuid4()), "user_message": "Câu hỏi"}

    def send():
        with TestClient(client.app) as worker:
            return events(worker.post("/chat/stream", json=payload))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: send(), range(2))

    assert first == second
    answer = first[-2]["response"]["text"]
    history = client.get("/chat/history", params={"session_id": "first"}).json()
    assert [row["content"] for row in history] == ["Câu hỏi", answer]
