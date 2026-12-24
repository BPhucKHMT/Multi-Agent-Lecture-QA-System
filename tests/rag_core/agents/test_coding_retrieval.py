import asyncio
import os
import sys
import threading
from pathlib import Path

from langchain_core.documents import Document

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from src.rag_core.agents import coding as coding_agent
from src.rag_core.agents import coding_retrieval


def _stub_retrievers(monkeypatch, build_retriever, build_reranker=object):
    rm = coding_retrieval.resource_manager
    monkeypatch.setattr(rm, "_hybrid_retriever", None)
    monkeypatch.setattr(rm, "_reranker", None)
    monkeypatch.setattr(rm, "_build_hybrid_retriever", build_retriever)
    monkeypatch.setattr(rm, "_build_reranker", build_reranker)


class _FakeResponse:
    def __init__(self, content: str):
        self.content = content


class _FakeLLM:
    def __init__(self, content: str):
        self.content = content

    async def ainvoke(self, _prompt):
        return _FakeResponse(self.content)


def test_should_use_rag_true_for_lecture_signal():
    assert coding_retrieval.should_use_rag("Explain based on the lecture about linear regression") is True


def test_should_use_rag_true_for_vietnamese_lecture_signals():
    for query in (
        "Viết code theo bài giảng hồi quy tuyến tính",
        "Theo slide chương 3 hãy cài đặt",
        "Cần trích dẫn từ tài liệu",
        "Cho biết nguồn tham khảo",
        "Cài đặt thuật toán trí tuệ nhân tạo",
    ):
        assert coding_retrieval.should_use_rag(query) is True, query


def test_should_use_rag_with_course_name():
    assert coding_retrieval.should_use_rag("Summarize machine learning course concepts") is True


def test_should_use_rag_false_for_generic_prompt():
    assert coding_retrieval.should_use_rag("write a function to sort an array ascending") is False


def test_should_use_rag_false_for_source_code_requests():
    for query in ("Viết mã nguồn Python tính giai thừa", "Write source code for factorial"):
        assert coding_retrieval.should_use_rag(query) is False, query


def test_should_use_rag_false_for_ai_substring_in_cai_dat():
    assert coding_retrieval.should_use_rag("cai dat quicksort") is False


def test_should_use_rag_false_for_ai_substring_in_giai_thuat():
    assert coding_retrieval.should_use_rag("giai thuat sap xep") is False


def test_retrieve_lecture_context_returns_empty_on_no_docs(monkeypatch):
    class _FakeRetriever:
        def invoke(self, _query):
            return []

    _stub_retrievers(monkeypatch, _FakeRetriever)

    assert asyncio.run(coding_retrieval.retrieve_lecture_context("non-matching query")) == ("", [])


def test_retrieve_lecture_context_returns_empty_on_exception(monkeypatch):
    def _raise_error():
        raise RuntimeError("retriever unavailable")

    _stub_retrievers(monkeypatch, _raise_error)

    assert asyncio.run(coding_retrieval.retrieve_lecture_context("any query")) == ("", [])


def test_generate_code_propagates_lecture_citations(monkeypatch):
    llm = _FakeLLM("```python\nprint('ok')\n```")
    metadata = {
        "video_url": "https://video.example/lecture",
        "title": "Linear regression",
        "filename": "lecture.mp4",
        "start_timestamp": "00:01",
        "end_timestamp": "00:03",
    }
    event_loop_thread = threading.get_ident()

    class Retriever:
        def invoke(self, _query):
            assert threading.get_ident() != event_loop_thread
            return [Document(page_content="Lecture content", metadata=metadata)]

    class Reranker:
        def rerank(self, docs, _query, top_k):
            assert threading.get_ident() != event_loop_thread
            return docs[:top_k]

    monkeypatch.setattr(coding_agent, "get_llm", lambda: llm)
    monkeypatch.setattr(coding_retrieval, "should_use_rag", lambda _query: True)
    _stub_retrievers(monkeypatch, Retriever, Reranker)

    result = asyncio.run(
        coding_agent.generate_code({"query": "Write linear regression code"})
    )

    assert result["code"] == "print('ok')"
    assert result["references"] == [{**metadata, "confidence": "high"}]


def test_generate_code_returns_no_citations_without_lecture_context(monkeypatch):
    llm = _FakeLLM("```python\nprint('ok')\n```")

    async def unexpected_retrieval(_query):
        raise AssertionError("Should not retrieve lecture context for a generic coding request")

    monkeypatch.setattr(coding_agent, "get_llm", lambda: llm)
    monkeypatch.setattr(coding_retrieval, "should_use_rag", lambda _query: False)
    monkeypatch.setattr(
        coding_retrieval,
        "retrieve_lecture_context",
        unexpected_retrieval,
    )

    result = asyncio.run(
        coding_agent.generate_code({"query": "Write a function to add two numbers"})
    )

    assert result["code"] == "print('ok')"
    assert result["references"] == []
