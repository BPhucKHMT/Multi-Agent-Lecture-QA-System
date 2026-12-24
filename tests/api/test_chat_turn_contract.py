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
from src.rag_core.agents.quiz import node_quiz

service = chat.chat_service


@pytest.fixture
def chat_api(monkeypatch, tmp_path, chat_body_without_quota):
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
        chat.limit_chat_rate: chat_body_without_quota,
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
    def __init__(self, *answers, route="direct"):
        self.answers = iter(answers)
        self.inputs = []
        self.route = route

    async def astream_events(self, state, **_kwargs):
        self.inputs.append([message.content for message in state["messages"]])
        answer = next(self.answers)
        if answer is None:
            raise RuntimeError("fixture failure")
        if isinstance(answer, str):
            answer = {"text": answer, "type": "direct"}
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": self.route},
            "data": {"output": {"response": answer}},
        }


def test_api_retries_and_recovers_a_saved_turn(chat_api, monkeypatch):
    client, _, _ = chat_api
    workflow = Workflow(None, "Saved answer")
    monkeypatch.setattr(service, "workflow", workflow)
    payload = {"conversation_id": "first", "turn_id": str(uuid.uuid4()), "user_message": "Question"}

    failure = events(client.post("/chat/stream", json=payload))
    assert failure[0]["type"] == "error"
    success = events(client.post("/chat/stream", json=payload))
    assert success[-1] == "[DONE]"
    assert success[-2]["response"]["text"] == "Saved answer"
    assert events(client.post("/chat/stream", json=payload)) == success
    different = events(client.post("/chat/stream", json={**payload, "user_message": "Different"}))
    assert different[-2]["type"] == "error"
    assert workflow.inputs == [["Question"], ["Question"]]
    history = client.get("/chat/history", params={"session_id": "first"}).json()
    assert [(row["role"], row["content"]) for row in history] == [
        ("user", "Question"), ("assistant", "Saved answer"),
    ]
    assert all(set(row) == {
        "id", "user_id", "session_id", "role", "content", "agent_type", "metadata_json", "created_at", "feedback",
    } for row in history)
    assert all(row["feedback"] is None for row in history)
    assert history[1]["metadata_json"] == success[-2]["response"]


def test_api_history_returns_newest_page_of_one_session(chat_api, monkeypatch):
    client, engine, user_id = chat_api
    with Session(engine) as db:
        db.add_all([
            ChatHistory(user_id=user_id, session_id="first", role="user", content=f"Message {i}")
            for i in range(55)
        ] + [ChatHistory(user_id=user_id, session_id="second", role="user", content="Other session")])
        db.commit()

    assert [row["content"] for row in client.get("/chat/history").json()] == ["Other session"]
    first = client.get("/chat/history", params={"session_id": "first"}).json()
    assert [row["content"] for row in first] == [f"Message {i}" for i in range(5, 55)]
    workflow = Workflow("OK")
    monkeypatch.setattr(service, "workflow", workflow)
    monkeypatch.setattr(service, "MAX_HISTORY_MESSAGES", 4)
    client.post("/chat/stream", json={"conversation_id": "first", "user_message": "New question"})
    assert workflow.inputs == [[*(f"Message {i}" for i in range(51, 55)), "New question"]]


def test_api_deletes_only_the_current_users_session(chat_api):
    client, engine, user_id = chat_api
    other_id = uuid.uuid4()
    session_id = "course/week 1"
    with Session(engine) as db:
        db.add(User(id=other_id, email="other@example.test", username="other", password_hash="unused"))
        db.add_all([
            ChatHistory(user_id=user_id, session_id=session_id, turn_id=f"turn-{index}", role=role, content="Tin")
            for index in range(26)
            for role in ("user", "assistant")
        ])
        db.add_all([
            ChatHistory(user_id=user_id, session_id="keep", role="user", content="Other session"),
            ChatHistory(user_id=other_id, session_id=session_id, role="user", content="Same session id"),
            ChatHistory(user_id=other_id, session_id="private", role="user", content="Private session"),
        ])
        db.commit()

    missing = client.delete("/chat/sessions/missing")
    assert missing.status_code == 404
    private = client.delete("/chat/sessions/private")
    assert private.status_code == 404
    assert private.json() == missing.json()

    result = client.delete("/chat/sessions/course%2Fweek%201")
    assert result.status_code == 204
    assert result.content == b""
    assert client.delete("/chat/sessions/course%2Fweek%201").status_code == 404
    assert client.get("/chat/history", params={"session_id": session_id}).json() == []
    assert [row["session_id"] for row in client.get("/chat/sessions").json()] == ["keep"]

    with Session(engine) as db:
        assert {row.content for row in db.query(ChatHistory).all()} == {
            "Other session", "Same session id", "Private session",
        }


@pytest.mark.parametrize("history_limit", [0, 8])
def test_api_does_not_restore_a_session_deleted_during_a_turn(chat_api, monkeypatch, history_limit):
    client, engine, user_id = chat_api
    with Session(engine) as db:
        db.add(ChatHistory(user_id=user_id, session_id="first", role="user", content="Old message"))
        db.commit()

    class WorkflowWithDelete(Workflow):
        async def astream_events(self, state, **kwargs):
            async for event in super().astream_events(state, **kwargs):
                yield event
            with Session(engine) as db:
                assert service.delete_chat_session(db, user_id, "first")

    workflow = WorkflowWithDelete("Must not save")
    monkeypatch.setattr(service, "workflow", workflow)
    monkeypatch.setattr(service, "MAX_HISTORY_MESSAGES", history_limit)
    frames = events(client.post("/chat/stream", json={
        "conversation_id": "first", "turn_id": "new", "user_message": "New question",
    }))

    assert frames[-2]["type"] == "error"
    assert "deleted" in frames[-2]["content"]
    expected_messages = ["Old message", "New question"] if history_limit else ["New question"]
    assert workflow.inputs == [expected_messages]
    assert client.get("/chat/sessions").json() == []


def test_api_sends_sse_error_on_history_failure(chat_api):
    client, engine, _ = chat_api

    @event.listens_for(engine, "before_cursor_execute")
    def fail_history(*_args):
        raise RuntimeError("fixture history read failure")

    frames = events(client.post("/chat/stream", json={"conversation_id": "first", "user_message": "Ask"}))
    assert frames[0]["type"] == "error"
    assert len(frames) == 2 and frames[-1] == "[DONE]"


def test_api_cache_hit_commit_failure_is_retriable(chat_api, monkeypatch):
    client, engine, user_id = chat_api
    response = {"text": "Cached answer", "type": "direct"}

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
    payload = {"conversation_id": "first", "turn_id": str(uuid.uuid4()), "user_message": "Ask"}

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


@pytest.mark.parametrize("conversation", [{}, {"conversation_id": None}, {"conversation_id": ""}, {"conversation_id": "  "}])
def test_api_rejects_turn_id_without_conversation(chat_api, monkeypatch, conversation):
    client, engine, _ = chat_api
    workflow = Workflow()
    monkeypatch.setattr(service, "workflow", workflow)

    result = client.post("/chat/stream", json={"turn_id": "one", "user_message": "Ask", **conversation})

    assert result.status_code == 422
    assert "conversation_id is required when turn_id is provided." in result.json()["detail"][0]["msg"]
    assert not workflow.inputs
    with Session(engine) as db:
        assert db.query(ChatHistory).count() == 0


@pytest.mark.parametrize("conversation", [{}, {"conversation_id": "existing"}])
def test_api_preserves_turnless_chat_requests(chat_api, monkeypatch, conversation):
    client, _, _ = chat_api
    workflow = Workflow("OK")
    monkeypatch.setattr(service, "workflow", workflow)

    first = events(client.post("/chat/stream", json={"user_message": "Question", **conversation}))
    session_id = first[-2]["conversation_id"]
    if conversation:
        assert session_id == conversation["conversation_id"]
    else:
        assert str(uuid.UUID(session_id)) == session_id
    assert first[-1] == "[DONE]"
    assert workflow.inputs == [["Question"]]


def math_response(content, goal="Find x"):
    return {
        "math_data": {
            "goal": goal,
            "steps": [{"title": "", "content": content}],
            "verification": {"status": "warning", "details": "Not verified."},
        },
    }


def quiz_response(**fields):
    return {
        "quizzes": [{
            "question": "Which calculation is correct?", "options": ["A", "B"],
            "video_url": "", "timestamp": "", **fields,
        }],
    }


def tutor_response(urls, text):
    return {
        "type": "rag", "text": text, "video_url": urls,
        "title": [""] * len(urls), "filename": [""] * len(urls),
        "start_timestamp": [""] * len(urls), "end_timestamp": [""] * len(urls),
        "confidence": ["zero"] * len(urls),
    }


@pytest.mark.parametrize(("route", "metadata"), [
    ("math", {}),
    ("math", {"math_data": {"goal": {"bad": True}, "steps": []}}),
    ("math", math_response(" \n ")),
    ("math", math_response("\ufeff")),
    ("math", math_response("\u2060")),
    ("math", math_response("\u2066\u2069")),
    ("math", math_response("$x=1$", goal="\u0085\ufeff")),
    ("math", math_response("$x=1$", goal="\u2060")),
    ("math", math_response("$x=1$", goal="\u061c")),
    ("direct", {"text": "\u200b\ufeff"}),
    ("direct", {"text": "\u2060"}),
    ("direct", {"text": "\u200e\u200f"}),
    ("quiz", {"quizzes": [{"question": "Ask?", "options": [{"bad": True}]}]}),
    ("quiz", quiz_response(question=" ")),
    ("quiz", quiz_response(options=["", "B"])),
    ("quiz", quiz_response(options=[])),
    ("quiz", quiz_response(video_url="example.test/video", timestamp="01:20")),
    ("quiz", quiz_response(video_url="https://example.test/video", timestamp="01:70")),
    ("quiz", quiz_response(question_type="short_answer", options=[], correct_answer=" ")),
    ("tutor", {"type": "rag", "video_url": ["https://example.test"]}),
    ("tutor", tutor_response([" "], "Read lecture [0].")),
    ("tutor", tutor_response(["javascript:alert(1)"], "Read lecture.")),
    ("tutor", tutor_response(["example.test/video"], "Read lecture [0].")),
    ("tutor", tutor_response(["//example.test/video"], "Read lecture [0].")),
    ("tutor", tutor_response(["https://example.test:443\u0085"], "Read lecture [0].")),
    ("quiz", quiz_response(question="\ufeff\u0085")),
    ("quiz", quiz_response(question="\u200b")),
    ("quiz", quiz_response(options=["\u200b", "Sai"])),
    ("quiz", quiz_response(question_type="short_answer", options=[], correct_answer="\u200b")),
    ("quiz", quiz_response(question="\u2060")),
    ("quiz", quiz_response(options=["\u2060", "Sai"])),
    ("quiz", quiz_response(question_type="short_answer", options=[], correct_answer="\u2060")),
    ("quiz", quiz_response(question="\u200e")),
    ("quiz", quiz_response(options=["\u200f", "Sai"])),
    ("quiz", quiz_response(question_type="short_answer", options=[], correct_answer="\u202a\u202c")),
    ("quiz", quiz_response(question="\u200d")),
    ("quiz", quiz_response(options=["\u200c", "Sai"])),
    ("quiz", quiz_response(question_type="short_answer", options=[], correct_answer="\u200c\u200d")),
    ("quiz", quiz_response(video_url="https://example.test:443\u0085")),
])
def test_api_rejects_unusable_answers_before_committing(chat_api, monkeypatch, route, metadata):
    client, _, _ = chat_api
    workflow = Workflow({"type": route, "text": "Error result", **metadata}, "OK", route=route)
    monkeypatch.setattr(service, "workflow", workflow)
    payload = {"conversation_id": "first", "turn_id": "one", "user_message": "Ask"}

    frames = events(client.post("/chat/stream", json=payload))
    assert [frame["type"] for frame in frames[:-1]] == ["error"]
    assert frames[-1] == "[DONE]"
    assert client.get("/chat/history").json() == []

    retry = events(client.post("/chat/stream", json=payload))
    assert retry[-2]["response"]["text"] == "OK"
    assert events(client.post("/chat/stream", json=payload)) == retry


@pytest.mark.parametrize(("route", "metadata"), [
    ("math", math_response("$x=1$")),
    ("quiz", quiz_response()),
    ("quiz", quiz_response(correct_answer="B")),
    ("quiz", quiz_response(options=["False", "F\u200dalse"], correct_answer="False")),
    ("quiz", quiz_response(options=["True", " True ", "False"], correct_answer="C")),
    ("quiz", quiz_response(question="Select \u2067True\u2069", options=["\u200eTrue", "F\u200dalse"], correct_answer="\u200fTrue")),
    ("quiz", quiz_response(question="\u2067اِختر\u2069", options=["نَعَ\u200dم", "لا"], correct_answer="نَعَ\u200dم")),
    ("quiz", quiz_response(question_type="short_answer", options=[], correct_answer="Addition")),
    ("quiz", quiz_response(options=[" A ", "B"], correct_answer="A ", video_url="https://example.test/video")),
    ("tutor", tutor_response(["", "https://example.test/video"], "Use `a[100]` [1].\n\n~~~js\narr[200]\n~~~~\n\n    arr[300]\n")),
    ("tutor", tutor_response(["https://example.test/video"], "- ```js\n  a[42]\n  ```\n\n> - ~~~js\n>   a[43]\n>   ~~~\n\nRead [0].")),
    ("tutor", tutor_response(["https://example.test/video"], "Use $a[42]$ then read lecture [0].")),
    ("tutor", tutor_response(["https://example.test/video"], "> - $$\n>   a[42]\n>   $$$\n\nPrice $5, read [0].")),
    ("tutor", tutor_response(["https://example.test/video?price=$5"], "Price $5, read [0].")),
    ("tutor", tutor_response(["https://example.test/video"], "See [https://example.test/a?$filter=x] then read [0] and set $a[42]$.")),
    ("tutor", tutor_response([], "Read lecture [2].")),
])
def test_api_commits_and_replays_usable_answers(chat_api, monkeypatch, route, metadata):
    client, _, _ = chat_api
    response = {"type": route, "text": "Result", **metadata}
    workflow = Workflow(response, route=route)
    monkeypatch.setattr(service, "workflow", workflow)
    payload = {"conversation_id": "first", "turn_id": "one", "user_message": "Ask"}

    frames = events(client.post("/chat/stream", json=payload))
    assert frames[-2]["response"] == response
    assert frames[-1] == "[DONE]"
    assert events(client.post("/chat/stream", json=payload)) == frames
    assert workflow.inputs == [["Ask"]]


@pytest.mark.parametrize(("field", "expected_message"), [
    ("num_questions", "Could not determine the requested number of questions."),
    ("options_per_question", "Could not determine the requested number of options."),
])
def test_api_reports_deliberate_quiz_input_errors(chat_api, monkeypatch, field, expected_message):
    client, _, _ = chat_api

    class QuizWorkflow:
        async def astream_events(self, state, **_kwargs):
            output = await node_quiz({
                **state,
                "tool_calls": [{"name": "GenerateQuiz", "args": {f"{field}_from_query": True}}],
            })
            yield {"event": "on_chain_end", "metadata": {"langgraph_node": "quiz"}, "data": {"output": output}}

    monkeypatch.setattr(service, "workflow", QuizWorkflow())
    frames = events(client.post("/chat/stream", json={"user_message": "Create quiz"}))
    assert frames == [{"type": "error", "content": f"Quiz error: {expected_message}"}, "[DONE]"]
    assert client.get("/chat/history").json() == []


def test_api_refuses_to_replay_unusable_saved_metadata(chat_api, monkeypatch):
    client, engine, _ = chat_api
    workflow = Workflow("OK")
    monkeypatch.setattr(service, "workflow", workflow)
    payload = {"conversation_id": "first", "turn_id": "one", "user_message": "Ask"}
    assert events(client.post("/chat/stream", json=payload))[-2]["type"] == "metadata"
    with Session(engine) as db:
        assistant = db.query(ChatHistory).filter_by(role="assistant").one()
        assistant.metadata_json = {"type": "math", "text": "Error result", **math_response("\ufeff")}
        db.commit()

    frames = events(client.post("/chat/stream", json=payload))
    assert [frame["type"] for frame in frames[:-1]] == ["error"]
    assert workflow.inputs == [["Ask"]]


def test_api_ignores_unusable_cached_metadata(chat_api, monkeypatch):
    client, _, _ = chat_api

    class InvalidCache:
        def __init__(self, _client):
            pass

        async def get(self, _prompt, *, scope):
            return tutor_response(["https://example.test:443\u0085"], "Error result"), None

    workflow = Workflow("OK")
    monkeypatch.setattr(service, "workflow", workflow)
    monkeypatch.setattr(service, "SEMANTIC_CACHE_ENABLED", True)
    monkeypatch.setattr(service, "SemanticCache", InvalidCache)
    client.app.dependency_overrides[chat.get_redis_binary] = lambda: object()

    payload = {"conversation_id": "first", "turn_id": "one", "user_message": "Ask"}
    assert events(client.post("/chat/stream", json=payload))[-2]["response"]["text"] == "OK"
    assert workflow.inputs == [["Ask"]]


@pytest.mark.parametrize("key", ["conversation_id", "turn_id"])
def test_api_rejects_an_id_wider_than_storage(chat_api, key):
    client, _, _ = chat_api
    response = client.post("/chat/stream", json={"user_message": "Ask", key: "a" * 101})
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
                "data": {"output": {"response": {"text": f"Answer {attempt}", "type": "direct"}}},
            }

    monkeypatch.setattr(service, "workflow", ConcurrentWorkflow())
    payload = {"conversation_id": "first", "turn_id": str(uuid.uuid4()), "user_message": "Question"}

    def send():
        with TestClient(client.app) as worker:
            return events(worker.post("/chat/stream", json=payload))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: send(), range(2))

    assert first == second
    answer = first[-2]["response"]["text"]
    history = client.get("/chat/history", params={"session_id": "first"}).json()
    assert [row["content"] for row in history] == ["Question", answer]


@pytest.mark.parametrize("provider_raises", [False, True])
def test_api_overlapping_failed_retry_replays_the_committed_winner(chat_api, monkeypatch, provider_raises):
    client, _, _ = chat_api
    both_generating = threading.Barrier(2)
    winner_finished = threading.Event()

    class OverlappingWorkflow:
        async def astream_events(self, *_args, **_kwargs):
            attempt = await asyncio.to_thread(both_generating.wait, 5)
            response = {"text": "Saved answer", "type": "direct"}
            if attempt == 1:
                assert await asyncio.to_thread(winner_finished.wait, 10)
                if provider_raises:
                    raise RuntimeError("fixture provider failure")
                response = {"type": "direct", "text": ""}
            yield {
                "event": "on_chain_end",
                "metadata": {"langgraph_node": "direct"},
                "data": {"output": {"response": response}},
            }

    monkeypatch.setattr(service, "workflow", OverlappingWorkflow())
    payload = {"conversation_id": "first", "turn_id": "one", "user_message": "Ask"}

    def send():
        with TestClient(client.app) as worker:
            frames = events(worker.post("/chat/stream", json=payload))
            winner_finished.set()
            return frames

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: send(), range(2))

    assert first == second
    assert first[-2]["response"]["text"] == "Saved answer"
    assert len(client.get("/chat/history").json()) == 2
