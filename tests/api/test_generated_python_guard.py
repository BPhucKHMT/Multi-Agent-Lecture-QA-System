import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.api.v1.endpoints import chat
from backend.app.main import app
from backend.app.models.user import Base, ChatHistory, User
from src.rag_core import lang_graph_rag
from src.rag_core.agents import coding, math
from src.rag_core.tools import sandbox


@pytest.mark.parametrize(
    ("agent", "tool", "response_type"),
    [(coding, "CodeAssistant", "coding"), (math, "MathSolver", "math")],
    ids=["coding", "math"],
)
def test_chat_stream_reports_generated_python_as_unverified(
    monkeypatch, agent, tool, response_type, chat_body_without_quota
):
    code = "print(6 * 7)"
    steps = [{"title": "Multiply", "content": "$6 \\times 7 = 42$"}]
    if agent is coding:
        replies = [f"```python\n{code}\n```"]
    else:
        replies = [json.dumps({
            "text": "The result is $42$.", "goal": "Compute product", "steps": steps
        })]

    prompts = []

    class FakeLLM:
        async def ainvoke(self, prompt, **_kwargs):
            prompts.append(prompt)
            return SimpleNamespace(content=replies.pop(0))

    async def route(query, _history, _criteria):
        return {"name": tool, "args": {"query": query}}

    runner = sandbox.execute_python_code
    runner_calls = []

    def call_runner(generated_code):
        runner_calls.append(generated_code)
        return runner(generated_code)

    monkeypatch.setattr(agent, "get_llm", FakeLLM)
    if agent is coding:
        assert coding.execute_python_code is sandbox.execute_python_code
        monkeypatch.setattr(coding, "execute_python_code", call_runner)
    else:
        monkeypatch.setattr(sandbox, "execute_python_code", call_runner)
    monkeypatch.setattr(lang_graph_rag, "route_with_jev", route)
    monkeypatch.setattr(chat.chat_service, "SEMANTIC_CACHE_ENABLED", False)

    async def post_stream():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post("/api/v1/chat/stream", json={"user_message": "Compute 6 times 7"})

    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            user = User(email="test@example.invalid", username="fixture", password_hash="fixture")
            db.add(user)
            db.commit()
            user_id = user.id
            with monkeypatch.context() as overrides:
                overrides.setitem(
                    app.dependency_overrides, chat.get_current_user, lambda: SimpleNamespace(id=user_id)
                )
                overrides.setitem(app.dependency_overrides, chat.get_db, lambda: db)
                overrides.setitem(app.dependency_overrides, chat.get_redis_binary, lambda: None)
                overrides.setitem(app.dependency_overrides, chat.limit_chat_rate, chat_body_without_quota)
                response = asyncio.run(post_stream())

            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            frames = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
            assert frames.pop() == "[DONE]"
            events = [json.loads(frame) for frame in frames]
            assert all(event["type"] != "error" for event in events)
            [result] = [event["response"] for event in events if event["type"] == "metadata"]
            assert result["type"] == response_type
            assert runner_calls == ([code] if agent is coding else [])
            assert not replies
            assert len(prompts) == 1
            assert all(result[key] == [] for key in (
                "video_url", "title", "filename", "start_timestamp", "end_timestamp", "confidence"
            ))
            assistant = db.query(ChatHistory).filter_by(role="assistant").one()
            assert assistant.metadata_json == result
    finally:
        engine.dispose()

    if agent is coding:
        assert f"```python\n{code}\n```" in result["text"]
        assert "disabled" in result["text"]
    else:
        assert result["math_data"]["steps"] == steps
        verification = result["math_data"]["verification"]
        assert verification["status"] == "warning"
        assert "not verified" in verification["details"].lower()
        assert "disabled" in verification["details"].lower()
