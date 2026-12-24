import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from src.rag_core.agents import math as math_agent


class _FakeResponse:
    def __init__(self, content: str):
        self.content = content


class _FakeLLM:
    def __init__(self, content: str):
        self._content = content

    async def ainvoke(self, _prompt, **_kwargs):
        return _FakeResponse(self._content)


def test_generate_derivation_parses_json_and_builds_math_response(monkeypatch):
    generated_text = "Solution generated step by step."
    generated_data = {
        "text": generated_text,
        "goal": "Compute the area of a circle",
        "steps": [
            {"title": "Formula", "content": r"\pi r^2"},
            {"title": "Conclusion", "content": "The area is $25$."},
        ],
    }
    model_output = f"```json\n{json.dumps(generated_data, ensure_ascii=False)}\n```"
    monkeypatch.setattr(math_agent, "get_llm", lambda: _FakeLLM(model_output))

    result = asyncio.run(
        math_agent.generate_derivation(
            {
                "query": "Compute the area of a circle",
            }
        )
    )

    response = result["response"]
    assert response["text"] == generated_text
    assert response["type"] == "math"
    assert response["math_data"] == {
        "goal": "Compute the area of a circle",
        "steps": [
            {"title": "Formula", "content": r"$$\pi r^2$$"},
            {"title": "Conclusion", "content": "The area is $25$."},
        ],
        "verification": {
            "status": "warning",
            "details": "Not verified: automated Python code execution verification is disabled.",
        },
    }
    for metadata_key in (
        "video_url",
        "title",
        "filename",
        "start_timestamp",
        "end_timestamp",
        "confidence",
    ):
        assert response[metadata_key] == []


@pytest.mark.parametrize("model_output", [
    "not valid JSON",
    '{"text": "Solution", "goal": {"invalid": true}, "steps": [{"title": "Step 1", "content": "Content"}]}',
    '{"text": "Solution", "goal": "Goal", "steps": [{"title": {"invalid": true}, "content": "Content"}]}',
    '{"text": "Solution", "goal": "Goal", "steps": [{"title": "Step 1", "content": {"invalid": true}}]}',
])
def test_generate_derivation_rejects_invalid_model_output(monkeypatch, model_output):
    monkeypatch.setattr(math_agent, "get_llm", lambda: _FakeLLM(model_output))

    with pytest.raises(ValueError):
        asyncio.run(math_agent.generate_derivation({"query": "Solve equation x + 1 = 2"}))


def test_math_subgraph_makes_single_llm_call_with_history_and_language_rules(monkeypatch):
    prompts = []
    tags_seen = []
    generated_data = {
        "text": "Giải thích lại bước 2.",
        "goal": "Giải thích bước 2",
        "steps": [
            {"title": "Bước 2", "content": "Thay $x = 2$ vào phương trình."},
        ],
    }

    class _RecordingLLM:
        async def ainvoke(self, prompt, **kwargs):
            prompts.append(prompt)
            tags_seen.append(kwargs.get("config", {}).get("tags", []))
            return _FakeResponse(json.dumps(generated_data, ensure_ascii=False))

    monkeypatch.setattr(math_agent, "get_llm", lambda: _RecordingLLM())

    graph = math_agent.build_math_subgraph()
    result = asyncio.run(
        graph.ainvoke(
            {
                "query": "Giải thích lại bước 2",
                "chat_history": "User: Giải phương trình x + 1 = 3\nAssistant: Bước 1: x = 3 - 1.\n",
            }
        )
    )

    assert len(prompts) == 1
    assert "final_answer_json" in tags_seen[0]
    assert "in English" not in prompts[0]
    assert "same language as the student's current request" in prompts[0]
    assert "User: Giải phương trình x + 1 = 3" in prompts[0]
    assert "Assistant: Bước 1: x = 3 - 1." in prompts[0]
    verification = result["response"]["math_data"]["verification"]
    assert verification["status"] == "warning"
    assert "Chưa kiểm chứng" in verification["details"]


def test_math_fallback_text_follows_question_language(monkeypatch):
    output = json.dumps({"steps": [{"title": "Bước 1", "content": "$x = 1$"}]})
    monkeypatch.setattr(math_agent, "get_llm", lambda: _FakeLLM(output))

    vietnamese = asyncio.run(math_agent.generate_derivation({"query": "Giải phương trình x + 1 = 2"}))
    english = asyncio.run(math_agent.generate_derivation({"query": "Solve x + 1 = 2"}))

    assert vietnamese["response"]["text"].startswith("## 🎯 Mục tiêu:")
    assert vietnamese["response"]["math_data"]["goal"].startswith("Giải bài toán:")
    assert english["response"]["text"].startswith("## 🎯 Goal:")
