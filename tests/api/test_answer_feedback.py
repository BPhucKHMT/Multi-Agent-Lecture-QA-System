import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from backend.app.api.v1.endpoints import chat
from backend.app.models.user import AnswerFeedback, Base, ChatHistory, User
from src.shared import observability

service = chat.chat_service


def _sse_events(response):
    assert response.status_code == 200
    return [
        json.loads(line[6:]) if line[6:] != "[DONE]" else "[DONE]"
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


class _FakeRootObservation:
    def __init__(self, trace_id: str):
        self.trace_id = trace_id

    def update(self, **_kwargs):
        pass


class _FakeLangfuseClient:
    def __init__(self, trace_ids=None, *, fail_create=False, fail_delete=None):
        self.trace_ids = iter(trace_ids or [])
        self.fail_create = fail_create
        self.fail_delete = fail_delete
        self.created_scores = []
        self.deleted_score_ids = []
        self.queued_scores = []
        self.scores = {}
        self.on_flush = None
        self.api = SimpleNamespace(
            legacy=SimpleNamespace(score_v1=SimpleNamespace(delete=self._delete_score))
        )

    @contextmanager
    def start_as_current_observation(self, *, as_type="span", name=""):
        if name == "chat_stream":
            yield _FakeRootObservation(next(self.trace_ids))
        else:
            yield None

    def create_score(self, **kwargs):
        if self.fail_create:
            raise RuntimeError("langfuse create failure")
        self.created_scores.append(kwargs)
        self.queued_scores.append(kwargs)

    def flush(self):
        on_flush, self.on_flush = self.on_flush, None
        if on_flush is not None:
            on_flush()
        for score in self.queued_scores:
            self.scores[score["score_id"]] = score
        self.queued_scores = []

    def _delete_score(self, *, score_id):
        if self.fail_delete is not None:
            raise self.fail_delete
        self.deleted_score_ids.append(score_id)
        if self.scores.pop(score_id, None) is None:
            error = RuntimeError("not found")
            error.status_code = 404
            raise error


class _DirectWorkflow:
    def __init__(self, text="Helpful answer"):
        self.text = text

    async def astream_events(self, _state, **_kwargs):
        yield {
            "event": "on_chain_end",
            "metadata": {"langgraph_node": "direct"},
            "data": {"output": {"response": {"text": self.text, "type": "direct"}}},
        }


@pytest.fixture
def feedback_api(monkeypatch, tmp_path, chat_body_without_quota):
    engine = create_engine(f"sqlite:///{tmp_path / 'feedback.sqlite'}")

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    user_id = uuid.uuid4()
    other_user_id = uuid.uuid4()
    with Session(engine) as db:
        db.add_all([
            User(id=user_id, email="student@example.test", username="student", password_hash="unused"),
            User(id=other_user_id, email="other@example.test", username="other", password_hash="unused"),
        ])
        db.commit()

    active_user = {"id": user_id}

    def get_db():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(chat.router)
    app.dependency_overrides.update({
        chat.get_db: get_db,
        chat.get_current_user: lambda: SimpleNamespace(id=active_user["id"]),
        chat.get_redis_binary: lambda: None,
        chat.limit_chat_rate: chat_body_without_quota,
    })
    monkeypatch.setattr(service, "get_langfuse_client", lambda: None)
    monkeypatch.setattr(observability, "get_langfuse_client", lambda: None)
    monkeypatch.setattr(service, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(service, "SEMANTIC_CACHE_ENABLED", False)
    monkeypatch.setattr(service, "SHARED_ANSWER_CACHE_ENABLED", False)
    with TestClient(app) as client:
        yield client, engine, user_id, other_user_id, active_user
    engine.dispose()


def _insert_answer(engine, user_id, *, session_id="s1", role="assistant", metadata_json=None, trace_id=None):
    message_id = uuid.uuid4()
    with Session(engine) as db:
        db.add(ChatHistory(
            id=message_id,
            user_id=user_id,
            session_id=session_id,
            role=role,
            content="Sample content",
            agent_type="direct" if role == "assistant" else None,
            metadata_json=metadata_json,
            trace_id=trace_id,
        ))
        db.commit()
    return message_id


def test_feedback_ownership_and_completed_answer_guards(feedback_api):
    client, engine, user_id, other_user_id, _ = feedback_api
    other_answer_id = _insert_answer(
        engine, other_user_id, metadata_json={"type": "direct", "text": "Other"}
    )
    user_msg_id = _insert_answer(engine, user_id, role="user")
    error_answer_id = _insert_answer(
        engine, user_id, metadata_json={"type": "error", "text": "Boom"}
    )
    incomplete_id = _insert_answer(engine, user_id, metadata_json=None)
    missing_id = uuid.uuid4()

    for target_id in (other_answer_id, user_msg_id, error_answer_id, incomplete_id, missing_id):
        put_res = client.put(f"/chat/messages/{target_id}/feedback", json={"rating": "up"})
        del_res = client.delete(f"/chat/messages/{target_id}/feedback")
        assert put_res.status_code == 404
        assert put_res.json() == {"detail": "Answer not found."}
        assert del_res.status_code == 404
        assert del_res.json() == {"detail": "Answer not found."}


def test_feedback_create_change_remove_and_history_contract(feedback_api, monkeypatch):
    client, engine, user_id, _, _ = feedback_api
    monkeypatch.setattr(service, "workflow", _DirectWorkflow("Great explanation"))
    payload = {"conversation_id": "conv-1", "turn_id": str(uuid.uuid4()), "user_message": "What is BFS?"}

    frames = _sse_events(client.post("/chat/stream", json=payload))
    metadata_event = frames[-2]
    assert metadata_event["type"] == "metadata"
    message_id = metadata_event["message_id"]
    assert uuid.UUID(message_id)
    assert "feedback" not in metadata_event

    for rating in ("up", "down"):
        res = client.put(f"/chat/messages/{message_id}/feedback", json={"rating": rating})
        assert res.status_code == 200
        assert set(res.json()) == {"rating", "updated_at"}
        assert res.json()["rating"] == rating

    # History reflects saved feedback; older messages without feedback return null.
    older_id = _insert_answer(
        engine, user_id, session_id="conv-1", metadata_json={"type": "direct", "text": "Old"}
    )
    history = client.get("/chat/history", params={"session_id": "conv-1"}).json()
    by_id = {row["id"]: row for row in history}
    assert by_id[message_id]["feedback"]["rating"] == "down"
    assert by_id[str(older_id)]["feedback"] is None

    # Replay returns same message_id; saved ratings come only from history.
    replay = _sse_events(client.post("/chat/stream", json=payload))[-2]
    assert replay["message_id"] == message_id
    assert "feedback" not in replay

    assert client.put(f"/chat/messages/{message_id}/feedback", json={"rating": "meh"}).status_code == 422

    # Remove rating (idempotent 204).
    assert client.delete(f"/chat/messages/{message_id}/feedback").status_code == 204
    assert client.delete(f"/chat/messages/{message_id}/feedback").status_code == 204
    history_after = client.get("/chat/history", params={"session_id": "conv-1"}).json()
    assert {row["id"]: row for row in history_after}[message_id]["feedback"] is None


def test_feedback_cascades_on_conversation_and_user_delete(feedback_api):
    client, engine, user_id, other_user_id, _ = feedback_api
    msg_a = _insert_answer(
        engine, user_id, session_id="delete-me", metadata_json={"type": "direct", "text": "A"}
    )
    msg_b = _insert_answer(
        engine, user_id, session_id="keep-me", metadata_json={"type": "direct", "text": "B"}
    )
    assert client.put(f"/chat/messages/{msg_a}/feedback", json={"rating": "up"}).status_code == 200
    assert client.put(f"/chat/messages/{msg_b}/feedback", json={"rating": "down"}).status_code == 200

    assert client.delete("/chat/sessions/delete-me").status_code == 204
    with Session(engine) as db:
        remaining = db.query(AnswerFeedback).all()
        assert [row.message_id for row in remaining] == [msg_b]

        user = db.get(User, user_id)
        db.delete(user)
        db.commit()
        assert db.query(AnswerFeedback).count() == 0
        assert db.get(User, other_user_id) is not None


def test_langfuse_score_sync_and_cached_turn_trace(feedback_api, monkeypatch, jwt_secret):
    client, engine, _, _, _ = feedback_api
    trace_1 = "a" * 32
    trace_2 = "b" * 32
    fake_langfuse = _FakeLangfuseClient(trace_ids=[trace_1, trace_2])
    cached_response = {"type": "direct", "text": "Cached BFS answer"}

    class _FakeSemanticCache:
        def __init__(self, _redis):
            pass

        async def get(self, _prompt, *, scope):
            return cached_response, None

    monkeypatch.setattr(service, "get_langfuse_client", lambda: fake_langfuse)
    monkeypatch.setattr(observability, "get_langfuse_client", lambda: fake_langfuse)
    monkeypatch.setattr(service, "propagate_attributes", lambda **_kwargs: contextmanager(lambda: (yield))())
    monkeypatch.setattr(service, "CallbackHandler", lambda: SimpleNamespace())
    monkeypatch.setattr(service, "workflow", _DirectWorkflow("Live BFS answer"))
    monkeypatch.setattr(service, "SEMANTIC_CACHE_ENABLED", True)
    monkeypatch.setattr(service, "SemanticCache", _FakeSemanticCache)
    client.app.dependency_overrides[chat.get_redis_binary] = lambda: object()

    # Cached turn gets its own message row and its own trace_id.
    first_meta = _sse_events(client.post(
        "/chat/stream",
        json={"conversation_id": "c1", "user_message": "What is BFS?"},
    ))[-2]
    second_meta = _sse_events(client.post(
        "/chat/stream",
        json={"conversation_id": "c2", "user_message": "What is BFS?"},
    ))[-2]
    msg_1 = first_meta["message_id"]
    msg_2 = second_meta["message_id"]
    assert msg_1 != msg_2

    with Session(engine) as db:
        row_1 = db.get(ChatHistory, uuid.UUID(msg_1))
        row_2 = db.get(ChatHistory, uuid.UUID(msg_2))
        assert row_1.trace_id == trace_1
        assert row_2.trace_id == trace_2

    # Rate cached turn 1 up, then change to down.
    assert client.put(f"/chat/messages/{msg_1}/feedback", json={"rating": "up"}).status_code == 200
    assert client.put(f"/chat/messages/{msg_1}/feedback", json={"rating": "down"}).status_code == 200
    # Rate cached turn 2 up on trace_2.
    assert client.put(f"/chat/messages/{msg_2}/feedback", json={"rating": "up"}).status_code == 200

    assert len(fake_langfuse.created_scores) == 3
    score_1_up, score_1_down, score_2_up = fake_langfuse.created_scores
    expected_id_1 = score_1_up["score_id"]
    expected_id_2 = score_2_up["score_id"]
    assert expected_id_1 != expected_id_2

    assert score_1_up == {
        "name": "user_feedback",
        "value": 1,
        "trace_id": trace_1,
        "score_id": expected_id_1,
        "data_type": "BOOLEAN",
    }
    assert score_1_down == {
        "name": "user_feedback",
        "value": 0,
        "trace_id": trace_1,
        "score_id": expected_id_1,
        "data_type": "BOOLEAN",
    }
    assert score_2_up["trace_id"] == trace_2

    # Removing rating deletes the matching Langfuse score once.
    assert client.delete(f"/chat/messages/{msg_1}/feedback").status_code == 204
    assert client.delete(f"/chat/messages/{msg_1}/feedback").status_code == 204
    assert fake_langfuse.deleted_score_ids == [expected_id_1]
    assert set(fake_langfuse.scores) == {expected_id_2}


@pytest.mark.parametrize("actions, expected", [
    (("up", None), []),
    (("up", "down"), [0]),
    (("up", None, "down"), [0]),
])
@pytest.mark.parametrize("overlapping", [False, True])
def test_langfuse_score_matches_last_saved_rating(feedback_api, monkeypatch, actions, expected, overlapping):
    client, engine, user_id, _, _ = feedback_api
    fake_langfuse = _FakeLangfuseClient()
    monkeypatch.setattr(observability, "get_langfuse_client", lambda: fake_langfuse)
    message_id = _insert_answer(
        engine, user_id, metadata_json={"type": "direct", "text": "Traced"}, trace_id="d" * 32
    )

    def act(rating):
        url = f"/chat/messages/{message_id}/feedback"
        response = client.delete(url) if rating is None else client.put(url, json={"rating": rating})
        assert response.status_code in (200, 204)

    def later_actions():
        for rating in actions[1:]:
            act(rating)

    if overlapping:
        fake_langfuse.on_flush = later_actions
    act(actions[0])
    if not overlapping:
        later_actions()

    assert [score["value"] for score in fake_langfuse.scores.values()] == expected


def test_delayed_delete_cannot_remove_a_newer_rating(feedback_api, monkeypatch):
    client, engine, user_id, _, _ = feedback_api
    fake_langfuse = _FakeLangfuseClient()
    monkeypatch.setattr(observability, "get_langfuse_client", lambda: fake_langfuse)
    message_id = _insert_answer(
        engine, user_id, metadata_json={"type": "direct", "text": "Traced"}, trace_id="e" * 32
    )
    url = f"/chat/messages/{message_id}/feedback"

    assert client.put(url, json={"rating": "up"}).status_code == 200
    assert client.delete(url).status_code == 204
    assert client.put(url, json={"rating": "down"}).status_code == 200
    for score_id in fake_langfuse.deleted_score_ids:
        fake_langfuse.scores.pop(score_id, None)

    assert [score["value"] for score in fake_langfuse.scores.values()] == [0]


def test_langfuse_failures_and_missing_trace_never_fail_student_actions(feedback_api, monkeypatch):
    client, engine, user_id, _, _ = feedback_api
    trace_id = "c" * 32
    broken_langfuse = _FakeLangfuseClient(
        fail_create=True, fail_delete=RuntimeError("langfuse down")
    )
    monkeypatch.setattr(observability, "get_langfuse_client", lambda: broken_langfuse)

    traced_id = _insert_answer(
        engine, user_id, metadata_json={"type": "direct", "text": "Traced"}, trace_id=trace_id
    )
    untraced_id = _insert_answer(
        engine, user_id, metadata_json={"type": "direct", "text": "Older"}, trace_id=None
    )

    assert client.put(f"/chat/messages/{traced_id}/feedback", json={"rating": "up"}).status_code == 200
    assert client.delete(f"/chat/messages/{traced_id}/feedback").status_code == 204
    assert client.put(f"/chat/messages/{untraced_id}/feedback", json={"rating": "down"}).status_code == 200
    assert client.delete(f"/chat/messages/{untraced_id}/feedback").status_code == 204
    assert broken_langfuse.created_scores == []
    assert broken_langfuse.deleted_score_ids == []

    # 404 from Langfuse delete is silently ignored.
    not_found_err = RuntimeError("not found")
    not_found_err.status_code = 404
    monkeypatch.setattr(
        observability,
        "get_langfuse_client",
        lambda: _FakeLangfuseClient(fail_delete=not_found_err),
    )
    assert client.put(f"/chat/messages/{traced_id}/feedback", json={"rating": "up"}).status_code == 200
    assert client.delete(f"/chat/messages/{traced_id}/feedback").status_code == 204
