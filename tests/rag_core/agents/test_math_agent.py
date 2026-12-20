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
    generated_text = "Solution generated from verification output."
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
                "is_success": True,
                "math_result": "area = 25\nradius = 5",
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
            "status": "success",
            "details": "area = 25\nradius = 5",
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


def test_generate_derivation_sanitizes_undefined_verification_result(monkeypatch):
    generated_data = {
        "text": "Solution independent of verification result.",
        "goal": "Check expression",
        "steps": [
            {"title": "Analysis", "content": "Check the problem constraints."},
        ],
    }
    monkeypatch.setattr(
        math_agent,
        "get_llm",
        lambda: _FakeLLM(json.dumps(generated_data, ensure_ascii=False)),
    )

    result = asyncio.run(
        math_agent.generate_derivation(
            {
                "query": "Check expression",
                "is_success": False,
                "math_result": "undefined",
            }
        )
    )

    verification = result["response"]["math_data"]["verification"]
    assert verification["status"] == "warning"
    assert verification["details"] == "Automated verification did not return a valid result."
    assert "undefined" not in verification["details"].lower()
