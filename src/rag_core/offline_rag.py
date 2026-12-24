"""
JSON output schema:
{{
    "text": str,
    "video_url": List[str],
    "title": List[str],
    "filename": List[str],
    "start_timestamp": List[str],
    "end_timestamp": List[str],
    "confidence": List[str]
}}
During streaming, the first token is always "{{\n" and the last is "}}\n".
We extract and concatenate only the value of the 'text' key. Placing "text"
first lets JsonStreamCleaner capture and stream tokens to the frontend
immediately with minimal latency.
"""


from contextlib import nullcontext
from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate
from typing import List
import json as json_lib
import re
import asyncio
import logging
import os
import time


from src.rag_core.utils import answer_language_line
from src.shared.metrics import (
    RAG_QUERY_EXPANSION_DECISIONS,
    RAG_RERANK_INPUT_DOCUMENTS,
    measure_rag_stage,
)
from src.shared.observability import get_langfuse_client

logger = logging.getLogger(__name__)

DEFAULT_RERANK_CANDIDATE_LIMIT = 24


def _rag_observation(name: str):
    client = get_langfuse_client()
    return (
        client.start_as_current_observation(as_type="span", name=name)
        if client is not None
        else nullcontext()
    )

def _context_top_k() -> int:
    try:
        value = int(os.getenv("RAG_CONTEXT_TOP_K", "5"))
    except ValueError:
        return 5
    return value if 1 <= value <= 20 else 5


def _rerank_candidate_limit() -> int:
    try:
        value = int(
            os.getenv(
                "RAG_RERANK_CANDIDATE_LIMIT",
                str(DEFAULT_RERANK_CANDIDATE_LIMIT),
            )
        )
    except ValueError:
        return DEFAULT_RERANK_CANDIDATE_LIMIT
    return value if value >= 10 else DEFAULT_RERANK_CANDIDATE_LIMIT


class TutorOutput(BaseModel):
    text: str
    video_url: List[str]
    title: List[str]
    filename: List[str]
    start_timestamp: List[str]
    end_timestamp: List[str]
    confidence: List[str]


class Offline_RAG:
    def __init__(self, llm, retriever, reranker, llm_internal=None) -> None:
        self.llm = llm
        self.llm_internal = llm_internal or llm
        self.prompt = ChatPromptTemplate.from_template(r"""
You are a professional RAG tutor assistant. Answer the question strictly based on the retrieved video transcripts (which may be in Vietnamese) and the conversation history.

MATH FORMATTING RULES (CRITICAL):
1. NEVER copy raw non-LaTeX math notation from transcripts (e.g., avoid x0, p_theta, Π, q(x1:T)).
2. ALL formulas, variables, and technical symbols MUST be written in LaTeX wrapped in `$` or `$$`.
   - Examples: `x0` -> `$x_0$`, `p_theta` -> `$p_{{\theta}}$`, `Π` -> `$\prod$`, `q(x1:T|x0)` -> `$q(x_{{1:T}} | x_0)$`.
3. Present the explanation cleanly using Markdown.

CONTENT REQUIREMENTS:
1. Use only information present in the retrieved transcripts. If the transcripts lack enough information, reply clearly in the same language as the current question (unless the student requests another language) that the lecture transcripts do not contain enough information to answer accurately.
2. Write `text` clearly and concisely in the same language as the current question (unless the student explicitly requests another language), with inline citation markers like [0], [1], ...
3. Citation indices in `text` must match the indices in `video_url`.
4. `video_url` must contain only sources actually cited in `text`.
5. Return ONLY ONE valid JSON object with no extra text outside the JSON.
6. NEVER repeat the original question or expanded search queries in the answer.

Conversation history:
{chat_history}

Transcript JSON:
{context}

Current question:
{question}
{answer_language}

Format instructions:
{format_instructions}
ALWAYS place the "text" key FIRST in the JSON object to support lowest-latency streaming.
""")
        self.retriever = retriever
        self.reranker = reranker

    def format_doc(self, docs):
        formatted = []
        for doc in docs:
            item = {
                "video_url": doc.metadata.get("video_url", ""),
                "filename": doc.metadata.get("filename", ""),
                "title": doc.metadata.get("title", ""),
                "start_timestamp": doc.metadata.get("start_timestamp", ""),
                "end_timestamp": doc.metadata.get("end_timestamp", ""),
                "content": doc.page_content
                if isinstance(doc.page_content, str)
                else str(doc.page_content),
            }
            formatted.append(json_lib.dumps(item, ensure_ascii=False))
        return "[" + ",".join(formatted) + "]"

    async def generate_queries(self, query: str, chat_history: str = "") -> List[str]:
        prompt = ChatPromptTemplate.from_template(
            "You are an AI retrieval specialist. Based on the conversation history and the new question, "
            "generate 3 optimal search queries to retrieve the most relevant transcript passages. "
            "Note that the lecture transcripts are in Vietnamese, so keep technical terms intact and "
            "resolve any pronouns (it, they, that, ...) using concrete entities from the history.\n\n"
            "History:\n{chat_history}\n\n"
            "New question: {query}\n\n"
            "Return only a JSON list of 3 strings."
        )
        llm_expanded = self.llm_internal.with_config(
            tags=["internal_query"], run_name="query_expansion"
        )
        chain = prompt | llm_expanded
        try:
            res = await chain.ainvoke({"query": query, "chat_history": chat_history})
            content = res.content if hasattr(res, "content") else str(res)
            match = re.search(r"(\[.*\])", content, re.DOTALL)
            if match:
                queries = json_lib.loads(match.group(1))
                if isinstance(queries, list):
                    validated = [query]
                    seen = {query.strip()}
                    for variant in queries:
                        if not isinstance(variant, str):
                            continue
                        variant = variant.strip()
                        if not variant or variant in seen:
                            continue
                        validated.append(variant)
                        seen.add(variant)
                        if len(validated) == 4:
                            break
                    return validated
        except Exception:
            pass
        return [query]

    async def get_context(
        self,
        query: str,
        chat_history: str = "",
        expand_query: bool = True,
    ):
        """Context preparation step: runs in parallel, non-streaming."""
        total_start = time.perf_counter()

        expand_start = time.perf_counter()
        should_expand = expand_query is not False
        decision = "expand" if should_expand else "skip"
        RAG_QUERY_EXPANSION_DECISIONS.labels(decision=decision).inc()
        if should_expand:
            with measure_rag_stage("query_expansion"):
                queries = await self.generate_queries(query, chat_history)
        else:
            queries = [query]
        expand_elapsed = time.perf_counter() - expand_start
        logger.info(
            "[TUTOR_TIMING] query_expansion=%.2fs query_count=%d",
            expand_elapsed,
            len(queries),
        )

        async def retrieve(q: str, index: int):
            try:
                if hasattr(self.retriever, "ainvoke"):
                    return await self.retriever.ainvoke(q)
                return await asyncio.to_thread(self.retriever.get_relevant_documents, q)
            except Exception as exc:
                if index == 0:
                    raise
                logger.warning(
                    "Skipping query variant %d due to error %s",
                    index,
                    type(exc).__name__,
                )
                return []

        search_start = time.perf_counter()
        with _rag_observation("hybrid_retrieval") as observation:
            with measure_rag_stage("retrieval"):
                results = await asyncio.gather(
                    *(retrieve(q, index) for index, q in enumerate(queries))
                )
                result_counts = [len(docs) for docs in results]
            if observation is not None:
                observation.update(
                    metadata={
                        "query_count": len(queries),
                        "raw_docs": sum(result_counts),
                    }
                )
        search_elapsed = time.perf_counter() - search_start
        logger.info(
            "[TUTOR_TIMING] retrieve=%.2fs query_count=%d docs_per_query=%s total_raw_docs=%d",
            search_elapsed,
            len(queries),
            result_counts,
            sum(result_counts),
        )

        dedupe_start = time.perf_counter()
        with _rag_observation("dedupe") as observation:
            with measure_rag_stage("dedupe"):
                all_docs = []
                for docs in results:
                    all_docs.extend(docs[:15])

                unique_docs = []
                seen_content = set()
                for doc in all_docs:
                    if doc.page_content not in seen_content:
                        unique_docs.append(doc)
                        seen_content.add(doc.page_content)
            if observation is not None:
                observation.update(
                    metadata={
                        "capped_docs": len(all_docs),
                        "unique_docs": len(unique_docs),
                    }
                )
        dedupe_elapsed = time.perf_counter() - dedupe_start
        logger.info(
            "[TUTOR_TIMING] dedupe=%.2fs capped_docs=%d unique_docs=%d",
            dedupe_elapsed,
            len(all_docs),
            len(unique_docs),
        )

        rerank_start = time.perf_counter()
        rerank_candidates = unique_docs[:_rerank_candidate_limit()]
        rerank_backend = str(getattr(self.reranker, "backend", "none"))
        if rerank_backend not in {
            "openvino",
            "onnx",
            "onnx_cuda",
            "tensorrt",
            "torch_fp16",
            "torch_bf16",
            "torch_cpu",
            "none",
        }:
            rerank_backend = "none"
        RAG_RERANK_INPUT_DOCUMENTS.labels(backend=rerank_backend).observe(
            len(rerank_candidates)
        )

        with _rag_observation("rag_rerank") as observation:
            with measure_rag_stage("rerank"):
                reranked = await asyncio.to_thread(
                    self.reranker.rerank,
                    rerank_candidates,
                    query,
                )
                reranked = reranked[:_context_top_k()]
            if observation is not None:
                observation.update(
                    metadata={
                        "rerank_input_docs": len(rerank_candidates),
                        "rerank_output_docs": len(reranked),
                        "rerank_backend": rerank_backend,
                    }
                )
        rerank_elapsed = time.perf_counter() - rerank_start
        logger.info(
            "[TUTOR_TIMING] rerank=%.2fs input_docs=%d output_docs=%d",
            rerank_elapsed,
            len(rerank_candidates),
            len(reranked),
        )

        format_start = time.perf_counter()
        with _rag_observation("format_context") as observation:
            with measure_rag_stage("format"):
                context = self.format_doc(reranked)
            if observation is not None:
                observation.update(metadata={"context_chars": len(context)})
        format_elapsed = time.perf_counter() - format_start
        total_elapsed = time.perf_counter() - total_start
        logger.info(
            "[TUTOR_TIMING] format_context=%.2fs context_chars=%d total_context=%.2fs",
            format_elapsed,
            len(context),
            total_elapsed,
        )
        return context

    def get_answer_chain(self):
        """Chain containing only the answer generation step for clean streaming."""
        from langchain_core.output_parsers import JsonOutputParser
        from langchain_core.runnables import RunnablePassthrough

        parser = JsonOutputParser(pydantic_object=TutorOutput)

        return RunnablePassthrough.assign(
            answer_language=lambda inputs: answer_language_line(inputs["question"])
        ) | self.prompt.partial(
            format_instructions=parser.get_format_instructions()
        ) | self.llm.with_config(tags=["final_answer_json"])
