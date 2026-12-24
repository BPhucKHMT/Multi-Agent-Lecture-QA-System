"""Generate Python code while preserving lecture context for programming requests."""

import re
from typing import TypedDict

from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph

from src.generation.llm_model import get_llm
from src.rag_core.tools.sandbox import execute_python_code, is_long_running


class CodingState(TypedDict):
    query: str
    chat_history: str
    code: str
    is_heavy: bool
    explanation: str
    response: dict
    references: list


_VIETNAMESE_CHARS = re.compile(
    r"[\u0102\u0103\u00c2\u00e2\u0110\u0111\u00ca\u00ea\u00d4\u00f4\u01a0\u01a1\u01af\u01b0\u1ea0-\u1ef9]"
)
_EXPLICIT_ENGLISH = re.compile(
    r"\b(?:in\s+english|tiếng\s+anh|bằng\s+tiếng\s+anh)\b",
    re.IGNORECASE,
)
_EXPLICIT_VIETNAMESE = re.compile(
    r"\b(?:in\s+vietnamese|tiếng\s+việt|bằng\s+tiếng\s+việt)\b",
    re.IGNORECASE,
)


def _use_vietnamese_wrapper(query: str) -> bool:
    if not isinstance(query, str) or not query.strip():
        return False
    if _EXPLICIT_ENGLISH.search(query):
        return False
    if _EXPLICIT_VIETNAMESE.search(query):
        return True
    return _VIETNAMESE_CHARS.search(query) is not None


def extract_code(text: str) -> str:
    """Extract Python code from the markdown fence returned by the LLM.

    Prefers blocks labeled `python`, `py`, or `python3`. If no markdown fence
    is present, returns the raw text so downstream logic can still handle it.
    """
    fence_pattern = re.compile(r"```[ \t]*([^\r\n`]*)[ \t]*\r?\n?(.*?)```", re.DOTALL)
    matches = list(fence_pattern.finditer(text))
    if not matches:
        return text

    for match in matches:
        language = match.group(1).strip().lower()
        if language in {"python", "py", "python3"}:
            return match.group(2).strip("\r\n")

    return matches[0].group(2).strip("\r\n")


async def generate_code(state: CodingState):
    """Generate initial Python code for the user's request.

    If the request references lecture content, retrieve extra context so the
    code aligns with course terminology and patterns.
    """
    from src.rag_core.agents.coding_retrieval import (
        retrieve_lecture_context,
        should_use_rag,
    )

    llm = get_llm()
    query = state.get("query", "")
    chat_history = state.get("chat_history", "")
    history_section = f"\nConversation history:\n{chat_history}\n" if chat_history else ""
    retrieval_query = f"{chat_history}\n{query}" if chat_history else query
    lecture_context = ""
    references = []
    if should_use_rag(retrieval_query):
        lecture_context, references = await retrieve_lecture_context(retrieval_query)

    if lecture_context:
        prompt = ChatPromptTemplate.from_template("""
You are a Python programming expert supporting students.

Relevant lecture context (may be in Vietnamese):
{context}
{history_section}
Request: {query}
Write Python code that solves the request above, staying faithful to the terminology and approach from the lecture when applicable.
Return only the code inside a ```python...``` block. Make sure to print the result (`print`).
""")
        res = await llm.ainvoke(
            prompt.format(
                query=query,
                context=lecture_context,
                history_section=history_section,
            )
        )

    else:
        prompt = ChatPromptTemplate.from_template("""
You are a Python programming expert. Write Python code to solve the following request:
{history_section}
Request: {query}
Return only Python code inside a ```python...``` block. Make sure to print the result (`print`).
""")
        res = await llm.ainvoke(
            prompt.format(query=query, history_section=history_section)
        )

    code = extract_code(res.content)
    return {"code": code, "is_heavy": is_long_running(code), "references": references}


async def explain_heavy_code(state: CodingState):
    """Ask the LLM to explain each part of the code for students."""
    llm = get_llm()
    query = state.get("query", "")
    chat_history = state.get("chat_history", "")
    history_section = f"\nConversation history:\n{chat_history}\n" if chat_history else ""
    prompt = ChatPromptTemplate.from_template("""
Briefly explain each main part of the following Python snippet in the same language as the student's current request, unless the student explicitly asks for another language.
Write from a teaching perspective: explain why each part is done, not just what it does.
Do not repeat the code. Return only the explanation.
{history_section}
Student request: {query}

```python
{code}
```
""")
    res = await llm.ainvoke(
        prompt.format(
            code=state["code"],
            query=query,
            history_section=history_section,
        )
    )
    return {"explanation": res.content}


def format_response(state: CodingState):
    """Format the generated code, verification status, and local training instructions if needed."""
    code = state["code"]
    result = execute_python_code(code)
    if _use_vietnamese_wrapper(state.get("query", "")):
        text = (
            f"### Mã nguồn cho yêu cầu của bạn\n\n"
            f"```python\n{code}\n```\n\n"
            f"⚠️ **Chức năng xác minh thực thi mã Python đã bị tắt.**\n\n"
        )
        if state["is_heavy"]:
            explanation = state.get("explanation", "")
            if explanation.strip():
                text += f"### 📖 Giải thích từng bước\n\n{explanation}\n\n"
            text += (
                "⚠️ **Đoạn mã huấn luyện này cần được chạy cục bộ.**\n\n"
                "**Cách chạy:**\n"
                "1. Cài đặt các thư viện cần thiết (ví dụ: `pip install tensorflow` hoặc `pip install torch`)\n"
                "2. Lưu mã vào tệp `solution.py`\n"
                "3. Chạy lệnh: `python solution.py`\n\n"
                "**Lưu ý huấn luyện:** Điều chỉnh `epochs` và `batch_size` cho phù hợp với tài nguyên máy của bạn."
            )
    else:
        text = (
            f"### Code for your request\n\n"
            f"```python\n{code}\n```\n\n"
            f"⚠️ **{result['stderr']}**\n\n"
        )
        if state["is_heavy"]:
            explanation = state.get("explanation", "")
            if explanation.strip():
                text += f"### 📖 Step-by-step Explanation\n\n{explanation}\n\n"
            text += (
                "⚠️ **This training script needs to be run locally.**\n\n"
                "**How to run:**\n"
                "1. Install required dependencies (e.g., `pip install tensorflow` or `pip install torch`)\n"
                "2. Save the code to `solution.py`\n"
                "3. Run: `python solution.py`\n\n"
                "**Training note:** Adjust `epochs` and `batch_size` to fit your machine's resources."
            )
    refs = state.get("references", [])
    return {"response": {
        "text": text,
        "video_url": [r.get("video_url", "") for r in refs],
        "title": [r.get("title", "") for r in refs],
        "filename": [r.get("filename", "") for r in refs],
        "start_timestamp": [r.get("start_timestamp", "") for r in refs],
        "end_timestamp": [r.get("end_timestamp", "") for r in refs],
        "confidence": ["high"] * len(refs),
        "type": "coding",
    }}


def build_coding_subgraph():
    """Build subgraph that generates code and adds an explanation for model-training examples."""
    graph = StateGraph(CodingState)
    graph.add_node("generate", generate_code)
    graph.add_node("explain_heavy", explain_heavy_code)
    graph.add_node("format_response", format_response)

    def route_generated_code(state: CodingState):
        if state["is_heavy"]:
            return "explain_heavy"
        return "format_response"

    graph.add_edge(START, "generate")
    graph.add_conditional_edges("generate", route_generated_code, {
        "explain_heavy": "explain_heavy",
        "format_response": "format_response",
    })
    graph.add_edge("explain_heavy", "format_response")
    graph.add_edge("format_response", END)
    return graph.compile()
