import asyncio
import json
import os
import sys
import threading
import pytest
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from prometheus_client import REGISTRY

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from src.rag_core.agents import quiz


def test_extract_quiz_json_payload_parses_fenced_json():
    raw = """
```json
{
  "quizzes": [
    {
      "question": "What is CNN?",
      "options": ["A", "B", "C", "D"],
      "correct_answer": "A",
      "explanation": "Explanation",
      "video_url": "https://youtube.com/watch?v=abc",
      "timestamp": "00:10:00"
    }
  ]
}
```
"""
    parsed = quiz._extract_quiz_json_payload(raw)
    assert isinstance(parsed, dict)
    assert parsed["quizzes"][0]["question"] == "What is CNN?"


def test_extract_quiz_json_payload_parses_prefixed_text():
    raw = (
        "Here is your quiz:\n"
        '{"quizzes":[{"question":"Q","options":["A","B","C","D"],'
        '"correct_answer":"A","explanation":"E","video_url":"u","timestamp":"00:00:01"}]}'
    )
    parsed = quiz._extract_quiz_json_payload(raw)
    assert isinstance(parsed, dict)
    assert parsed["quizzes"][0]["correct_answer"] == "A"


class _FakeDoc:
    page_content = "CNN content"
    metadata = {"video_url": "https://youtube.com/watch?v=abc", "start_timestamp": "00:00:01"}


class _FakeRetriever:
    async def aget_relevant_documents(self, _query):
        return [_FakeDoc()]

class _FakeReranker:
    def rerank(self, docs, _query):
        return docs


class _FakeJsonOutputParser:
    def __init__(self, *_args, **_kwargs):
        pass

    def get_format_instructions(self):
        return "format"


class _FakeChain:
    def invoke(self, _input):
        raise ValueError("Invalid json output")


class _FakeLLMChain:
    def __or__(self, _parser):
        return _FakeChain()

    def invoke(self, _input):
        return type("RawResult", (), {"content": "not json"})()


class _FakePrompt:
    def __or__(self, _llm):
        return _FakeLLMChain()


class _FakeChatPromptTemplate:
    @staticmethod
    def from_template(_template):
        return _FakePrompt()


@pytest.fixture(autouse=True)
def _reset_quiz_resources(monkeypatch):
    monkeypatch.setattr(quiz.resource_manager, "_vector_retriever", None)
    monkeypatch.setattr(quiz.resource_manager, "_reranker", None)


def _stub_quiz_output(monkeypatch, questions):
    class FixedChain:
        def __or__(self, _parser):
            return self

        async def ainvoke(self, _inputs, config=None):
            return {"quizzes": questions}

    class FixedPrompt:
        def __or__(self, _llm):
            return FixedChain()

    class FixedChatPromptTemplate:
        @staticmethod
        def from_template(_template):
            return FixedPrompt()

    monkeypatch.setattr(quiz.resource_manager, "_build_vector_retriever", _FakeRetriever)
    monkeypatch.setattr(quiz.resource_manager, "_build_reranker", _FakeReranker)
    monkeypatch.setattr(quiz, "get_llm", lambda: object())
    monkeypatch.setattr(quiz, "JsonOutputParser", _FakeJsonOutputParser)
    monkeypatch.setattr(quiz, "ChatPromptTemplate", FixedChatPromptTemplate)


def test_node_quiz_returns_structured_error_when_parser_and_fallback_fail(monkeypatch):
    monkeypatch.setattr(quiz.resource_manager, "_build_vector_retriever", _FakeRetriever)
    monkeypatch.setattr(quiz.resource_manager, "_build_reranker", _FakeReranker)
    monkeypatch.setattr(quiz, "get_llm", lambda: object())
    monkeypatch.setattr(quiz, "JsonOutputParser", _FakeJsonOutputParser)
    monkeypatch.setattr(quiz, "ChatPromptTemplate", _FakeChatPromptTemplate)

    result = asyncio.run(quiz.node_quiz({
        "messages": [HumanMessage(content="create cnn quiz")]
    }))

    assert result["response"]["type"] == "error"
    assert "Failed to generate quiz" in result["response"]["text"]


@pytest.mark.parametrize(
    ("include_answers", "include_explanations"),
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_node_quiz_honors_structured_settings_and_hides_excluded_fields(
    monkeypatch, include_answers, include_explanations
):
    observed = {}
    generated_quiz = {
        "quizzes": [{
            "question_type": "short_answer",
            "question": "What is a convolution?",
            "options": [],
            "correct_answer": "A local feature operation.",
            "explanation": "It applies a kernel to nearby input values.",
            "video_url": "https://youtube.com/watch?v=abc",
            "video_title": "CNN",
            "timestamp": "00:00:01",
        }]
    }

    class CapturingRetriever:
        async def ainvoke(self, query):
            observed["retrieval_query"] = query
            return [_FakeDoc()]

    class CapturingReranker:
        def rerank(self, docs, query):
            return docs

    event_loop_thread = threading.get_ident()

    def build_retriever():
        assert threading.get_ident() != event_loop_thread
        return CapturingRetriever()

    def build_reranker():
        assert threading.get_ident() != event_loop_thread
        return CapturingReranker()

    class CapturingChain:
        async def ainvoke(self, inputs, config=None):
            observed["generation_inputs"] = inputs
            return generated_quiz

    class FakeLlmChain:
        def __or__(self, _parser):
            return CapturingChain()

    class FakePrompt:
        def __or__(self, _llm):
            return FakeLlmChain()

    class FakePromptTemplate:
        @staticmethod
        def from_template(_template):
            return FakePrompt()

    monkeypatch.setattr(quiz.resource_manager, "_build_vector_retriever", build_retriever)
    monkeypatch.setattr(quiz.resource_manager, "_build_reranker", build_reranker)
    monkeypatch.setattr(quiz, "get_llm", lambda: object())
    monkeypatch.setattr(quiz, "JsonOutputParser", _FakeJsonOutputParser)
    monkeypatch.setattr(quiz, "ChatPromptTemplate", FakePromptTemplate)
    query = "Create 1 hard short-answer question in English about CNN for beginners."
    args = {
        "query": query,
        "topic": "CNN",
        "question_type": "short_answer",
        "num_questions": 1,
        "difficulty": "easy",
        "language": "en",
        "target_audience": "beginner",
        "include_answers": include_answers,
        "include_explanations": include_explanations,
        "tags": ["concepts"],
    }
    before_stages = {
        stage: REGISTRY.get_sample_value(
            "puq_rag_stage_duration_seconds_count",
            {"stage": stage, "outcome": "success"},
        ) or 0
        for stage in ("retrieval", "rerank", "answer")
    }

    response = asyncio.run(quiz.node_quiz({
        "messages": [HumanMessage(content=query)],
        "tool_calls": [{"name": "GenerateQuiz", "args": args}],
    }))["response"]

    assert observed["retrieval_query"] == query
    assert json.loads(observed["generation_inputs"]["quiz_settings"]) == {
        "topic": "CNN",
        "question_type": "short_answer",
        "num_questions": 1,
        "difficulty": "easy",
        "language": "en",
        "options_per_question": None,
        "target_audience": "beginner",
        "include_answers": include_answers,
        "include_explanations": include_explanations,
        "tags": ["concepts"],
    }
    assert response["type"] == "quiz"
    assert response["quizzes"][0]["question_type"] == "short_answer"
    assert response["quizzes"][0]["options"] == []
    assert ("correct_answer" in response["quizzes"][0]) is include_answers
    assert ("explanation" in response["quizzes"][0]) is include_explanations
    assert ("A local feature operation." in response["text"]) is include_answers
    assert ("It applies a kernel" in response["text"]) is include_explanations
    assert len(response["video_url"]) == len(response["title"]) == 1
    for stage, before in before_stages.items():
        after = REGISTRY.get_sample_value(
            "puq_rag_stage_duration_seconds_count",
            {"stage": stage, "outcome": "success"},
        ) or 0
        assert after == before + 1


@pytest.mark.parametrize(
    ("args", "expected_options", "expected_questions"),
    [
        ({}, 4, None),
        ({"question_type": "multiple_choice", "options_per_question": 7}, 7, None),
        ({"question_type": "multiple_choice", "options_per_question": 1}, 4, None),
        (
            {
                "question_type": "multiple_choice",
                "options_per_question": None,
                "options_per_question_from_query": True,
                "number_of_questions": 8,
            },
            None,
            8,
        ),
        ({"question_type": "true_false"}, 2, None),
        ({"question_type": "short_answer"}, None, None),
    ],
)
def test_quiz_settings_keep_mcq_default_and_legacy_count_variants(
    args, expected_options, expected_questions
):
    settings = quiz._quiz_settings(args, "")

    assert settings["options_per_question"] == expected_options
    assert settings["num_questions"] == expected_questions


@pytest.mark.parametrize(
    ("query", "expected_count"),
    [
        ("From 25 CNN review questions, pick 3 questions for a quiz.", 3),
        ("Pick 3 questions for a quiz from a bank of 25 CNN review questions.", 3),
        ("Create a quiz from a bank of 25 CNN review questions.", None),
        ("Create a quiz from my list of 25 questions", None),
    ],
)
def test_quiz_uses_requested_size_not_source_bank_size(query, expected_count):
    assert quiz._quiz_settings({}, query)["num_questions"] == expected_count

@pytest.mark.parametrize(
    ("query", "generated_count", "generated_options", "expected_error"),
    [
        ("Create 21 multiple-choice questions on CNN, each with 22 options.", 3, 22, "21 questions"),
        ("Create 21 multiple-choice questions on CNN, each with 22 options.", 21, 4, "22 options"),
        ("Create 21 multiple-choice questions on CNN, each with 22 options.", 21, 22, None),
        ("Create twenty-one multiple-choice questions on CNN, each with 22 options.", 3, 22, "number of questions"),
    ],
)
def test_node_quiz_rejects_wrong_counts_outside_jev_choices(
    monkeypatch, query, generated_count, generated_options, expected_error
):
    quizzes = [
        {
            "question_type": "multiple_choice",
            "question": f"Question {index}?",
            "options": ["A"] + [f"B{option}" for option in range(generated_options - 1)],
            "correct_answer": "A",
            "explanation": "Explanation",
            "video_url": "https://youtube.com/watch?v=abc",
            "video_title": "CNN",
            "timestamp": "00:00:01",
        }
        for index in range(generated_count)
    ]

    _stub_quiz_output(monkeypatch, quizzes)

    response = asyncio.run(quiz.node_quiz({
        "messages": [HumanMessage(content=query)],
        "tool_calls": [{
            "name": "GenerateQuiz",
            "args": {
                "query": query,
                "question_type": "multiple_choice",
                "num_questions": None,
                "num_questions_from_query": True,
                "options_per_question": None,
                "options_per_question_from_query": True,
            },
        }],
    }))["response"]

    if expected_error is None:
        assert response["type"] == "quiz"
        assert len(response["quizzes"]) == generated_count
    else:
        assert response["type"] == "error"
        assert expected_error in response["text"]


@pytest.mark.parametrize("answer", ["Convolution", "A"])
def test_quiz_normalizes_labeled_correct_answer_for_interactive_grading(monkeypatch, answer):
    _stub_quiz_output(monkeypatch, [{
        "question_type": "multiple_choice",
        "question": "What operation does CNN use?",
        "options": [" A.  Convolution ", "B. Poo\u200dling"],
        "correct_answer": answer,
        "explanation": "Convolution applies a kernel.",
        "video_url": "https://example.test/lecture#notes",
        "video_title": "CNN",
        "timestamp": "00:00:01",
    }])
    query = "Create 1 multiple-choice question about CNN, each with 2 options."
    response = asyncio.run(quiz.node_quiz({
        "messages": [HumanMessage(content=query)],
        "tool_calls": [{"name": "GenerateQuiz", "args": {
            "query": query, "question_type": "multiple_choice",
            "num_questions": 1, "options_per_question": 2,
        }}],
    }))["response"]

    assert response["type"] == "quiz"
    assert response["quizzes"][0]["correct_answer"] == " A.  Convolution "
    assert response["quizzes"][0]["options"] == [" A.  Convolution ", "B. Poo\u200dling"]
    assert "(https://example.test/lecture?t=1#notes)" in response["text"]
    assert "**Reference Answer:**  A.  Convolution " in response["text"]


@pytest.mark.parametrize(("fields", "expected"), [
    (
        {"options": ["abc", "\u202ecba\u202c", "xyz"], "correct_answer": "abc"},
        {"options": ["abc", "\u202ecba\u202c", "xyz"], "correct_answer": "abc"},
    ),
    (
        {
            "question": "\u202e\u2067اِختر\u2069\u202c",
            "options": ["نَعَ\u200dم", "لا"],
            "correct_answer": "\u202bنَعَ\u200dم\u202c",
            "explanation": "\u202dشرح\u202c",
            "video_title": "\u202aدرس\u202c",
        },
        {
            "question": "\u2067اِختر\u2069",
            "options": ["نَعَ\u200dم", "لا"],
            "correct_answer": "\u202bنَعَ\u200dم\u202c",
            "explanation": "شرح",
            "video_title": "درس",
        },
    ),
])
def test_quiz_keeps_raw_grading_values_and_normalizes_display_only_fields(fields, expected):
    normalized = quiz.normalize_quiz_question({"question": "Choose an answer", **fields})
    assert {key: normalized[key] for key in expected} == expected


def test_generated_quiz_preserves_exact_choice_and_ignores_invisible_optional_text(monkeypatch):
    answer = "\u202eabc\u202c"
    options = ["abc", answer]
    _stub_quiz_output(monkeypatch, [{
        "question": "Choose an answer",
        "options": options,
        "correct_answer": answer,
        "video_url": "https://example.test/lecture",
        "video_title": "\u200d",
        "explanation": "\u200c",
    }])
    query = "Create 1 multiple-choice question, each with 2 options."
    response = asyncio.run(quiz.node_quiz({
        "messages": [HumanMessage(content=query)],
        "tool_calls": [{"name": "GenerateQuiz", "args": {
            "query": query, "question_type": "multiple_choice",
            "num_questions": 1, "options_per_question": 2,
        }}],
    }))["response"]

    assert response["type"] == "quiz"
    question = response["quizzes"][0]
    assert question["options"] == options
    assert [i for i, option in enumerate(question["options"]) if option == question["correct_answer"]] == [1]
    assert question["video_title"] == question["explanation"] == ""
    assert "[lecture](https://example.test/lecture)" in response["text"]
    assert "**Explanation:**" not in response["text"]


def test_quiz_settings_leaves_language_unspecified_unless_provided():
    assert quiz._quiz_settings({}, "Tạo 3 câu hỏi về CNN")["language"] == ""
    assert quiz._quiz_settings({"language": "  "}, "Tạo 3 câu hỏi về CNN")["language"] == ""
    assert quiz._quiz_settings({"language": "vi"}, "Create a quiz about CNN")["language"] == "vi"
    assert quiz._quiz_settings({"language": "en"}, "Tạo 3 câu hỏi về CNN")["language"] == "en"


@pytest.mark.parametrize(
    ("query", "expected_count", "expected_options"),
    [
        ("Tạo 25 câu hỏi về CNN, mỗi câu 22 lựa chọn", 25, 22),
        ("Tạo 25 câu trắc nghiệm, 21 phương án", 25, 21),
        ("Từ ngân hàng 25 câu hỏi, chọn 3 câu", 3, 4),
        ("Tạo quiz từ 25 câu hỏi ôn tập", None, 4),
        ("Tạo bộ 25 câu hỏi về CNN", 25, 4),
        ("Tạo danh sách 25 câu hỏi về CNN", 25, 4),
        ("Tạo quiz từ bộ 25 câu hỏi ôn tập", None, 4),
    ],
)
def test_quiz_settings_reads_vietnamese_counts(query, expected_count, expected_options):
    settings = quiz._quiz_settings({}, query)
    assert settings["num_questions"] == expected_count
    assert settings["options_per_question"] == expected_options


@pytest.mark.parametrize(
    ("args", "message", "retrieval_query", "vietnamese"),
    [
        ({"query": "Tạo 1 câu hỏi về CNN dựa trên bài giảng"}, "Tạo 1 câu hỏi về CNN dựa trên bài giảng",
         "Tạo 1 câu hỏi về CNN dựa trên bài giảng", True),
        ({"topic": "CNN"}, "Tạo quiz về CNN", "Create a quiz about CNN", True),
        ({"query": "Create a quiz that covers CNN"}, "Create a quiz that covers CNN",
         "Create a quiz that covers CNN", False),
        ({"query": "Tạo quiz về CNN", "language": "en"}, "Tạo quiz về CNN", "Tạo quiz về CNN", False),
        ({"query": "Create a quiz about CNN", "language": "vi"}, "Create a quiz about CNN",
         "Create a quiz about CNN", True),
    ],
)
def test_node_quiz_ignores_history_and_localizes_labels(
    monkeypatch, args, message, retrieval_query, vietnamese
):
    retrievals = []
    prompts = []

    class _Retriever:
        async def ainvoke(self, query):
            retrievals.append(query)
            return [_FakeDoc()]

    async def generate(prompt):
        prompts.append(prompt.to_string())
        return AIMessage(content=json.dumps({"quizzes": [{
            "question_type": "short_answer",
            "question": "CNN?",
            "options": [],
            "correct_answer": "Convolution.",
            "explanation": "Kernel.",
            "video_url": "https://youtube.com/watch?v=abc",
            "video_title": "",
            "timestamp": "00:00:01",
        }]}))

    monkeypatch.setattr(quiz.resource_manager, "_build_vector_retriever", _Retriever)
    monkeypatch.setattr(quiz.resource_manager, "_build_reranker", _FakeReranker)
    monkeypatch.setattr(quiz, "get_llm", lambda: RunnableLambda(generate))

    response = asyncio.run(quiz.node_quiz({
        "messages": [
            HumanMessage(content="Explain gradient descent"),
            AIMessage(content="It minimizes loss."),
            HumanMessage(content=message),
        ],
        "tool_calls": [{
            "name": "GenerateQuiz", "args": {**args, "question_type": "short_answer"},
        }],
    }))["response"]

    assert retrievals == [retrieval_query]
    [prompt] = prompts
    language = "Vietnamese" if vietnamese else "English"
    assert f"Original user request:\n{message}\nAnswer language: {language}" in prompt
    assert "gradient descent" not in prompt
    assert "same language as the student's current request" in prompt
    expected = (
        ["Bộ câu hỏi dựa trên bài giảng", "**Câu 1:**", "Gợi ý: Xem lại [bài giảng tại 00:00:01]",
         "**Đáp án tham khảo:**", "**Giải thích:**"]
        if vietnamese else
        ["Lecture-based Quiz", "**Question 1:**", "Hint: Review [lecture at 00:00:01]",
         "**Reference Answer:**", "**Explanation:**"]
    )
    assert all(label in response["text"] for label in expected)
    assert response["title"] == [
        "Video bài giảng cho câu 1" if vietnamese else "Lecture video for question 1"
    ]
