import asyncio

import pytest

from src.rag_core.agents import coding as coding_agent
from src.rag_core.agents import coding_retrieval


class _FakeResponse:
    def __init__(self, content: str):
        self.content = content


class _SequenceLLM:
    def __init__(self, contents):
        self._contents = list(contents)

    async def ainvoke(self, _prompt):
        if not self._contents:
            raise AssertionError("LLM was called more times than configured responses")
        return _FakeResponse(self._contents.pop(0))


def test_extract_code_handles_capitalized_python_fence():
    text = "```Python\nprint('Hello')\n```"
    assert coding_agent.extract_code(text) == "print('Hello')"


def test_extract_code_handles_crlf_fences():
    text = "```python\r\nprint('CRLF')\r\n```"
    assert coding_agent.extract_code(text) == "print('CRLF')"


def test_extract_code_handles_no_newline_before_closing_fence():
    text = "```python\nprint('No newline')```"
    assert coding_agent.extract_code(text) == "print('No newline')"


def test_extract_code_falls_back_to_first_fenced_block():
    text = "Answer:\n```javascript\nconsole.log('x')\n```"
    assert coding_agent.extract_code(text) == "console.log('x')"


def test_coding_agent_explains_unverified_training_code(monkeypatch):
    code = (
        "import tensorflow as tf\n"
        "model = tf.keras.Sequential([tf.keras.layers.Dense(1)])\n"
        "model.fit(x_train, y_train, epochs=50)"
    )
    explanation = "model.fit trains the model on the input data."
    llm = _SequenceLLM([f"```python\n{code}\n```", explanation])
    monkeypatch.setattr(coding_agent, "get_llm", lambda: llm)

    graph = coding_agent.build_coding_subgraph()
    result = asyncio.run(graph.ainvoke({"query": "Write code to train a linear model with TensorFlow"}))

    response = result["response"]
    assert f"```python\n{code}\n```" in response["text"]
    assert explanation in response["text"]
    assert "disabled" in response["text"]
    assert "run locally" in response["text"]
    assert "solution.py" in response["text"]
    assert response["type"] == "coding"


def test_coding_agent_preserves_aligned_lecture_citations(monkeypatch):
    references = [
        {
            "video_url": "https://video.example/lecture",
            "title": "Linear regression",
            "filename": "lecture.mp4",
            "start_timestamp": "00:01",
            "end_timestamp": "00:03",
        },
        {"title": "Gradient descent"},
    ]
    llm = _SequenceLLM(["```python\nprint(6 * 7)\n```"])
    monkeypatch.setattr(coding_agent, "get_llm", lambda: llm)

    async def retrieve_context(_query):
        return "Lecture content", references

    monkeypatch.setattr(coding_retrieval, "retrieve_lecture_context", retrieve_context)

    graph = coding_agent.build_coding_subgraph()
    result = asyncio.run(graph.ainvoke({"query": "Write a snippet that prints results based on the lecture"}))

    response = result["response"]
    assert "disabled" in response["text"]
    assert response["video_url"] == ["https://video.example/lecture", ""]
    assert response["title"] == ["Linear regression", "Gradient descent"]
    assert response["filename"] == ["lecture.mp4", ""]
    assert response["start_timestamp"] == ["00:01", ""]
    assert response["end_timestamp"] == ["00:03", ""]
    assert response["confidence"] == ["high", "high"]


def test_coding_agent_passes_history_and_uses_vietnamese_wrapper(monkeypatch):
    code = (
        "import tensorflow as tf\n"
        "model = tf.keras.Sequential([tf.keras.layers.Dense(1)])\n"
        "model.fit(x_train, y_train, epochs=50)"
    )
    explanation = "model.fit huấn luyện mô hình."
    prompts = []

    class _RecordingLLM:
        def __init__(self, contents):
            self._contents = list(contents)

        async def ainvoke(self, prompt):
            prompts.append(prompt)
            return _FakeResponse(self._contents.pop(0))

    monkeypatch.setattr(
        coding_agent,
        "get_llm",
        lambda: _RecordingLLM([f"```python\n{code}\n```", explanation]),
    )

    graph = coding_agent.build_coding_subgraph()
    result = asyncio.run(
        graph.ainvoke(
            {
                "query": "Giải thích lại bước 2 và thêm epochs",
                "chat_history": "User: Viết code tuyến tính\nAssistant: Đã tạo mô hình.\n",
            }
        )
    )

    assert len(prompts) == 2
    assert "User: Viết code tuyến tính" in prompts[0]
    assert "User: Viết code tuyến tính" in prompts[1]
    assert "in English" not in prompts[1]
    assert "same language as the student's current request" in prompts[1]
    text = result["response"]["text"]
    assert "### Mã nguồn cho yêu cầu của bạn" in text
    assert "### 📖 Giải thích từng bước" in text
    assert "đã bị tắt" in text
    assert "chạy cục bộ" in text
    assert "solution.py" in text


def test_coding_agent_respects_explicit_english_request_on_vietnamese_query(monkeypatch):
    llm = _SequenceLLM(["```python\nprint(1)\n```"])
    monkeypatch.setattr(coding_agent, "get_llm", lambda: llm)

    graph = coding_agent.build_coding_subgraph()
    result = asyncio.run(
        graph.ainvoke({"query": "Viết code in số 1, trả lời bằng tiếng Anh"})
    )

    assert "### Code for your request" in result["response"]["text"]
    assert "disabled" in result["response"]["text"]


def test_coding_agent_ignores_history_when_retrieving(monkeypatch):
    seen_queries = []

    async def retrieve_context(query):
        seen_queries.append(query)
        return "Lecture notes", [{"title": "CNN"}]

    monkeypatch.setattr(coding_retrieval, "retrieve_lecture_context", retrieve_context)
    monkeypatch.setattr(
        coding_agent, "get_llm", lambda: _SequenceLLM(["```python\nprint(1)\n```"])
    )
    graph = coding_agent.build_coding_subgraph()
    history = "User: Explain machine learning\nAssistant: See the lecture source.\n"

    unrelated = asyncio.run(
        graph.ainvoke({"query": "write a fibonacci function", "chat_history": history})
    )
    assert seen_queries == []
    assert unrelated["response"]["title"] == []

    query = "write CNN code based on the lecture"
    grounded = asyncio.run(graph.ainvoke({"query": query, "chat_history": history}))
    assert seen_queries == [query]
    assert grounded["response"]["title"] == ["CNN"]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("EXPLANATION:\nBước 2 cộng hai số.", "Bước 2 cộng hai số."),
        (
            "EXPLANATION: Bước 2:\n```python\nprint(1 + 2)\n```",
            "Bước 2:\n```python\nprint(1 + 2)\n```\n\n"
            "⚠️ **Chức năng xác minh thực thi mã Python đã bị tắt.**",
        ),
    ],
)
def test_coding_agent_answers_explanation_in_prose_with_one_call(monkeypatch, reply, expected):
    llm = _SequenceLLM([reply])
    monkeypatch.setattr(coding_agent, "get_llm", lambda: llm)

    result = asyncio.run(
        coding_agent.build_coding_subgraph().ainvoke({
            "query": "Giải thích lại bước 2",
            "chat_history": "User: Viết hàm cộng\nAssistant: print(1 + 2)\n",
        })
    )

    assert result["response"]["text"] == expected
    assert result["response"]["type"] == "coding"
