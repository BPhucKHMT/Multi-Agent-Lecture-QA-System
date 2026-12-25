"""Tutor Agent for questions requiring lecture retrieval.

Primary RAG worker in the LangGraph workflow. Receives the query from the
Supervisor, fetches context via RAG core, invokes the answer chain to generate
a JSON response, and backfills citation metadata if the LLM omits source fields.

Responses preserve the shared contract: `text`, aligned citation arrays
(`video_url`, `title`, `filename`, `start_timestamp`, `end_timestamp`),
`confidence`, and `type` so backend and frontend handle them consistently.
"""

import json
import logging
import re
import time

from src.rag_core import resource_manager
from src.shared.metrics import measure_rag_stage
from src.rag_core.state import State
from src.rag_core.utils import _extract_tool_args_from_state, format_chat_history


logger = logging.getLogger(__name__)


def _build_tutor_error_response(text: str) -> dict:
    """Build an error response using the same schema as a successful RAG response."""
    return {
        "text": text,
        "video_url": [],
        "title": [],
        "filename": [],
        "start_timestamp": [],
        "end_timestamp": [],
        "confidence": [],
        "type": "error",
    }


def _extract_tutor_json_payload(raw):
    """Parse JSON from LLM output, including when wrapped in markdown fences."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None

    text = raw.strip()
    if not text:
        return None

    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass

    fenced = re.search(r"```json\s*(\{[\s\S]*?\})\s*```", text, re.IGNORECASE)
    if fenced:
        try:
            parsed = json.loads(fenced.group(1))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            pass

    obj_match = re.search(r"(\{[\s\S]*\})", text)
    if obj_match:
        try:
            parsed = json.loads(obj_match.group(1))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    return None


def _extract_cited_indices(text: str) -> list[int]:
    indices = set()
    for marker in re.findall(r"\[([0-9]+)\]", text):
        digits = marker.lstrip("0") or "0"
        if len(digits) <= 16:
            indices.add(int(digits))
    return sorted(indices)


def _ensure_list_slot(data: dict, key: str, index: int, value: str) -> None:
    current = data.get(key)
    if not isinstance(current, list):
        current = []
    while len(current) < index:
        current.append("zero" if key == "confidence" else "")
    if len(current) == index:
        current.append(value)
    elif not current[index] and value:
        current[index] = value
    data[key] = current


def _parse_context_docs(context: str) -> list:
    try:
        docs = json.loads(context) if isinstance(context, str) else []
    except Exception:
        return []
    return docs if isinstance(docs, list) else []


def _sync_citation_metadata_from_context(data: dict, context: str) -> dict:
    """Backfill metadata for citation [n] from context docs when omitted by the LLM."""
    if not isinstance(data, dict):
        return data

    docs = _parse_context_docs(context)
    for index in _extract_cited_indices(str(data.get("text", ""))):
        if index >= len(docs) or not isinstance(docs[index], dict):
            continue
        doc = docs[index]
        url = doc.get("video_url")
        _ensure_list_slot(data, "video_url", index, url if isinstance(url, str) else "")
        _ensure_list_slot(data, "title", index, str(doc.get("title", "")))
        _ensure_list_slot(data, "filename", index, str(doc.get("filename", "")))
        _ensure_list_slot(
            data, "start_timestamp", index, str(doc.get("start_timestamp", ""))
        )
        _ensure_list_slot(
            data, "end_timestamp", index, str(doc.get("end_timestamp", ""))
        )
        _ensure_list_slot(data, "confidence", index, "medium")

    return data


async def answer_from_lectures(
    query: str, history_str: str, expand_query: bool
) -> tuple[dict, list[dict]]:
    """Retrieve lecture passages and answer from them; return the response and the passages."""
    try:
        # STEP 1: RETRIEVAL (pass history_str for query rewriting)
        rag_core = await resource_manager.acquire_resource(resource_manager.get_rag_core)
        from langchain_core.runnables import RunnableLambda

        async def fetch_context(params: dict) -> str:
            return await params["rag_core"].get_context(
                params["query"],
                chat_history=params["history_str"],
                expand_query=params["expand_query"],
            )

        context_chain = RunnableLambda(fetch_context).with_config(
            run_name="retrieve_context",
            metadata={"expand_query": expand_query},
        )
        context_start = time.perf_counter()
        context = await context_chain.ainvoke({
            "rag_core": rag_core,
            "query": query,
            "history_str": history_str,
            "expand_query": expand_query,
        })
        context_elapsed = time.perf_counter() - context_start
        logger.info(
            "[TUTOR_TIMING] context_chain=%.2fs context_chars=%d",
            context_elapsed,
            len(context),
        )

        # STEP 2: GENERATION (pass history_str into final prompt)
        answer_chain = rag_core.get_answer_chain()
        generation_start = time.perf_counter()
        with measure_rag_stage("answer"):
            rag_result = await answer_chain.ainvoke(
                {"context": context, "question": query, "chat_history": history_str}
            )
        generation_elapsed = time.perf_counter() - generation_start
        logger.info("[TUTOR_TIMING] answer_generation=%.2fs", generation_elapsed)

        raw_content = (
            rag_result.content if hasattr(rag_result, "content") else str(rag_result)
        )
        repaired = _extract_tutor_json_payload(raw_content)

        if not repaired:
            if not raw_content.strip():
                return _build_tutor_error_response("The model returned an empty output."), []
            return _build_tutor_error_response("Failed to parse JSON response."), []

        data = repaired
        data = _sync_citation_metadata_from_context(data, context)
        data["type"] = "rag"
        return data, _parse_context_docs(context)

    except Exception as error:
        logger.error("Tutor failed (%s)", type(error).__name__)
        return _build_tutor_error_response("Unable to process this question right now."), []


async def node_tutor(state: State):
    """Run the Tutor node: resolve query, retrieve context, generate answer, and normalize citations."""
    messages = state.get("messages", [])
    if not messages:
        return {"response": {}}

    last_message = messages[-1]
    current_turn_index = len(messages) - 1
    # Supervisor fallback may append a tool call after the latest human message.
    for index in range(current_turn_index, -1, -1):
        if messages[index].type == "human":
            current_turn_index = index
            break

    history_str = format_chat_history(messages)

    tool_args = _extract_tool_args_from_state(state, "AskTutor")
    query = str(tool_args.get("query") or "").strip()
    expand_query = tool_args.get("expand_query", True)
    if not isinstance(expand_query, bool):
        expand_query = True

    if not query and hasattr(last_message, "tool_calls") and last_message.tool_calls:
        for tool_call in last_message.tool_calls:
            if tool_call["name"] in ["AskTutor", "Retrieve"]:
                query = tool_call["args"].get("query", "")
                break

    if not query:
        query = messages[current_turn_index].content or last_message.content
    response, _ = await answer_from_lectures(query, history_str, expand_query)
    return {"response": response}
