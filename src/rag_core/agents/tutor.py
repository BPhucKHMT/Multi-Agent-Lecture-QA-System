"""Tutor Agent cho câu hỏi cần truy hồi bài giảng.

Module này là worker RAG chính trong LangGraph workflow. Agent nhận query từ
Supervisor, lấy context qua RAG core, gọi answer chain để sinh JSON response và
backfill metadata citation nếu LLM trả thiếu trường nguồn.

Response của agent phải giữ contract chung: `text`, các mảng citation
`video_url/title/timestamp`, `confidence` và `type` để backend/frontend xử lý
thống nhất.
"""

import json
import logging
import re
import time
import unicodedata

from markdown_it import MarkdownIt
from markdown_it.rules_block.fence import make_fence_rule
from markdown_it.rules_inline import StateInline

from src.rag_core import resource_manager
from src.shared.metrics import measure_rag_stage
from src.rag_core.state import State
from src.rag_core.utils import _extract_tool_args_from_state


logger = logging.getLogger(__name__)


def _build_tutor_error_response(text: str) -> dict:
    """Tạo response lỗi theo cùng schema với response RAG thành công."""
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
    """Parse JSON từ output LLM, kể cả khi model bọc trong markdown fence."""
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


_CITATION_PATTERN = re.compile(r"\[([0-9]+)\]")
_DOLLAR_RUN = re.compile(r"\$+")
_AUTOLINK_PREFIX = re.compile(r"https?://|www\.", re.IGNORECASE | re.ASCII)
_AUTOLINK_SPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)
_AUTOLINK_TRAILING = "!\"')*,.:;?]_~"
_AUTOLINK_ENTITY = re.compile(r"&[A-Za-z]+;")


def _autolink_path_end(text: str, start: int, limit: int) -> int:
    end = start
    opening_parens = closing_parens = 0
    pos = start
    while pos < limit:
        char = text[pos]
        if char in _AUTOLINK_SPACE or char == "<":
            break
        if char == "]" and pos + 1 < limit and text[pos + 1] in "([":
            break
        if char == "&" and (entity := _AUTOLINK_ENTITY.match(text, pos, limit)):
            pos = entity.end()
            continue
        if char == "(":
            opening_parens += 1
        if char == ")":
            closing_parens += 1
            if closing_parens <= opening_parens:
                end = pos + 1
        elif char not in _AUTOLINK_TRAILING:
            end = pos + 1
        pos += 1
    return end


def _inline_autolink(state: StateInline, silent: bool) -> bool:
    start = state.pos
    prefix = _AUTOLINK_PREFIX.match(state.src, start, state.posMax)
    if prefix is None or state.linkLevel:
        return False
    previous = state.src[start - 1] if start else ""
    if prefix[0].lower() == "www.":
        if prefix.end() == state.posMax or (previous and previous not in " \t\n(*_[]~"):
            return False
        domain_start = start
    else:
        if (previous.isascii() and previous.isalpha()) or prefix.end() == state.posMax:
            return False
        domain_start = prefix.end()
        first = state.src[domain_start]
        if first in _AUTOLINK_SPACE or unicodedata.category(first)[0] in "PS" or ord(first) < 32 or first == "\x7f":
            return False
    domain_end = domain_start
    while domain_end < state.posMax:
        char = state.src[domain_end]
        if char in _AUTOLINK_SPACE or (char not in "-._" and unicodedata.category(char)[0] in "PS"):
            break
        domain_end += 1
    end = _autolink_path_end(state.src, domain_end, state.posMax)
    domain = state.src[domain_start:domain_end]
    if end == domain_end:
        domain = domain.rstrip("._")
        end = domain_start + len(domain)
    if not domain or any("_" in label for label in domain.rsplit(".", 2)[-2:]):
        return False
    if not silent:
        state.push("autolink_literal", "a", 0)
    state.pos = end
    return True


def _inline_math(state: StateInline, silent: bool) -> bool:
    opening = _DOLLAR_RUN.match(state.src, state.pos, state.posMax)
    if opening is None:
        return False
    delimiter = opening[0]
    for closing in _DOLLAR_RUN.finditer(state.src, opening.end(), state.posMax):
        if closing[0] == delimiter:
            if not silent:
                token = state.push("math_inline", "math", 0)
                token.content = state.src[opening.end():closing.start()]
            state.pos = closing.end()
            return True
    if not silent:
        state.pending += delimiter
    state.pos = opening.end()
    return True


# Giữ token escape/entity riêng để chỉ nhận marker viết trực tiếp trong Markdown.
_CITATION_MARKDOWN = MarkdownIt("commonmark").enable(["table", "strikethrough"]).disable("text_join")
for terminator in "hHwW":
    _CITATION_MARKDOWN.inline.add_terminator_char(terminator)
_CITATION_MARKDOWN.inline.ruler.before("text", "autolink_literal", _inline_autolink)
_CITATION_MARKDOWN.inline.ruler.before("escape", "math_inline", _inline_math)
_CITATION_MARKDOWN.block.ruler.before(
    "fence", "math_block",
    make_fence_rule(markers=("$",), token_type="math_block", min_markers=2, disallow_marker_in_info=("$",)),
    {"alt": ["paragraph", "reference", "blockquote", "list"]},
)


def extract_cited_indices(text: str) -> list[int]:
    """Lấy danh sách chỉ số citation `[n]` đang xuất hiện trong câu trả lời."""
    indices: set[int] = set()
    for block in _CITATION_MARKDOWN.parse(text):
        in_link = False
        for token in block.children or ():
            if token.type in ("link_open", "link_close"):
                in_link = token.type == "link_open"
            if token.type == "text" and not in_link:
                for marker in _CITATION_PATTERN.findall(token.content):
                    digits = marker.lstrip("0") or "0"
                    # Chỉ số vượt kích thước mảng hỗ trợ luôn là citation chưa resolve.
                    indices.add(int(digits) if len(digits) <= 16 else 10**16)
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


def _sync_citation_metadata_from_context(data: dict, context: str) -> dict:
    """Backfill metadata cho citation [n] từ context docs nếu LLM trả thiếu."""
    if not isinstance(data, dict):
        return data

    try:
        docs = json.loads(context) if isinstance(context, str) else []
    except Exception:
        return data

    if not isinstance(docs, list):
        return data

    for index in extract_cited_indices(str(data.get("text", ""))):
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


async def node_tutor(state: State):
    """Chạy Tutor node: lấy query, retrieval context, sinh answer và chuẩn hóa citation."""
    messages = state.get("messages", [])
    if not messages:
        return {"response": {}}

    # Format chat history cho prompt
    history_str = ""
    for m in messages[:-1]:
        role = "User" if m.type == "human" else "Assistant"
        history_str += f"{role}: {m.content}\n"

    last_message = messages[-1]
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
        for m in reversed(messages):
            if m.type == "human":
                query = m.content
                break
        if not query:
            query = last_message.content
    try:
        # BƯỚC 1: RETRIEVAL (Có truyền history_str để rewrite query)
        rag_core = resource_manager.get_rag_core()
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

        # BƯỚC 2: GENERATION (Có truyền history_str vào prompt cuối)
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
                return {
                    "response": _build_tutor_error_response(
                        "Mô hình trả về output rỗng."
                    )
                }
            return {"response": _build_tutor_error_response("Không parse được JSON.")}

        data = repaired
        data = _sync_citation_metadata_from_context(data, context)
        data["type"] = "rag"
        return {"response": data}

    except Exception as error:
        logger.error("Tutor failed (%s)", type(error).__name__)
        return {
            "response": _build_tutor_error_response(
                "Không thể xử lý câu hỏi lúc này."
            )
        }
