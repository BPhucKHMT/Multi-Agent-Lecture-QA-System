"""Generate Python code while preserving lecture context for programming requests."""

import re
from typing import TypedDict

from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph

from src.generation.llm_model import get_llm
from src.rag_core.tools.sandbox import execute_python_code, is_long_running
from src.rag_core.utils import uses_vietnamese


class CodingState(TypedDict):
    query: str
    chat_history: str
    code: str
    is_heavy: bool
    explanation: str
    response: dict
    references: list


_EXPLANATION_MARKER = "EXPLANATION:"
_OUTPUT_RULES = f"""
- If the student asks for an explanation, start the reply with {_EXPLANATION_MARKER} and answer in prose in the same language as the student's current request, unless the student explicitly asks for another language. Use the conversation history when the request refers to earlier turns, and include code only if useful.
- Otherwise, return only Python code inside a ```python...``` block. Make sure to print the result (`print`).
"""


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
    """Generate Python code, or a prose explanation when the student asks for one.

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
    lecture_context = ""
    references = []
    if should_use_rag(query):
        lecture_context, references = await retrieve_lecture_context(query)

    if lecture_context:
        prompt = ChatPromptTemplate.from_template("""
You are a Python programming expert supporting students.

Relevant lecture context (may be in Vietnamese):
{context}
{history_section}
Request: {query}
Fulfill the request above, staying faithful to the terminology and approach from the lecture when applicable.
""" + _OUTPUT_RULES)
        res = await llm.ainvoke(
            prompt.format(
                query=query,
                context=lecture_context,
                history_section=history_section,
            )
        )

    else:
        prompt = ChatPromptTemplate.from_template("""
You are a Python programming expert supporting students. Fulfill the following request:
{history_section}
Request: {query}
""" + _OUTPUT_RULES)
        res = await llm.ainvoke(
            prompt.format(query=query, history_section=history_section)
        )

    content = res.content.strip()
    if content.startswith(_EXPLANATION_MARKER):
        return {
            "code": "",
            "is_heavy": False,
            "explanation": content.removeprefix(_EXPLANATION_MARKER).strip(),
            "references": references,
        }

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


def unverified_notice(vietnamese: bool, code: str = "") -> str:
    """The fixed warning that generated code was not executed."""
    if vietnamese:
        return "⚠️ **Chức năng xác minh thực thi mã Python đã bị tắt.**"
    return f"⚠️ **{execute_python_code(code)['stderr']}**"


def format_response(state: CodingState):
    """Format the explanation, or the code with verification status and training instructions."""
    code = state["code"]
    vietnamese = uses_vietnamese(state.get("query", ""))
    unverified = unverified_notice(vietnamese, code)
    if not code:
        text = state.get("explanation", "")
        if "```" in text:
            text += f"\n\n{unverified}"
    elif vietnamese:
        text = (
            f"### Mã nguồn cho yêu cầu của bạn\n\n"
            f"```python\n{code}\n```\n\n"
            f"{unverified}\n\n"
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
            f"{unverified}\n\n"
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
