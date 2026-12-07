"""Sinh mã Python và giữ ngữ cảnh bài giảng khi trả lời yêu cầu lập trình."""

import asyncio
import re
from typing import TypedDict

from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph

from src.generation.llm_model import get_llm
from src.rag_core.tools.sandbox import execute_python_code, is_long_running


class CodingState(TypedDict):
    query: str
    code: str
    is_heavy: bool
    explanation: str
    response: dict
    references: list


def extract_code(text: str) -> str:
    """Trích xuất code Python từ markdown fence mà LLM trả về.

    Ưu tiên block có nhãn `python`, `py`, `python3`. Nếu LLM không dùng
    markdown fence thì trả nguyên văn để downstream vẫn có cơ hội xử lý.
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
    """Sinh code Python đầu tiên từ yêu cầu người dùng.

    Nếu câu hỏi có liên quan nội dung bài giảng, agent lấy thêm context để
    code bám sát thuật ngữ và mẫu trong khóa học.
    """
    from src.rag_core.agents.coding_retrieval import (
        retrieve_lecture_context,
        should_use_rag,
    )

    llm = get_llm()
    query = state.get("query", "")
    lecture_context = ""
    references = []
    if should_use_rag(query):
        lecture_context, references = await asyncio.to_thread(
            retrieve_lecture_context, query
        )

    if lecture_context:
        prompt = ChatPromptTemplate.from_template("""
Bạn là chuyên gia lập trình Python, đang hỗ trợ sinh viên học tập.

Tham khảo nội dung bài giảng liên quan:
{context}

Yêu cầu: {query}
Hãy viết code Python giải quyết yêu cầu trên, bám sát thuật ngữ và cách tiếp cận trong bài giảng nếu có.
Chỉ trả về code trong block ```python...```. Đảm bảo in ra kết quả (print).
""")
        res = await llm.ainvoke(
            prompt.format(query=query, context=lecture_context)
        )

    else:
        prompt = ChatPromptTemplate.from_template("""
Bạn là một chuyên gia lập trình Python. Hãy viết code Python để giải quyết yêu cầu sau:
Yêu cầu: {query}
Chỉ trả về code Python trong block ```python...```. Đảm bảo in ra kết quả chạy (print).
""")
        res = await llm.ainvoke(
            prompt.format(query=query)
        )

    code = extract_code(res.content)
    return {"code": code, "is_heavy": is_long_running(code), "references": references}


async def explain_heavy_code(state: CodingState):
    """Gọi LLM giải thích từng phần code cho sinh viên."""
    llm = get_llm()
    prompt = ChatPromptTemplate.from_template("""
Giải thích ngắn gọn từng phần chính của đoạn code Python sau bằng tiếng Việt.
Viết theo góc độ dạy học: tại sao làm vậy, không chỉ là làm gì.
Không lặp lại code. Chỉ trả về phần giải thích.

```python
{code}
```
""")
    res = await llm.ainvoke(prompt.format(code=state["code"]))
    return {"explanation": res.content}


def format_response(state: CodingState):
    """Hiển thị mã, trạng thái kiểm chứng và hướng dẫn huấn luyện nếu có."""
    code = state["code"]
    result = execute_python_code(code)
    text = (
        f"### Code giải quyết yêu cầu của bạn\n\n"
        f"```python\n{code}\n```\n\n"
        f"⚠️ **{result['stderr']}**\n\n"
    )
    if state["is_heavy"]:
        explanation = state.get("explanation", "")
        if explanation.strip():
            text += f"### 📖 Giải thích từng phần\n\n{explanation}\n\n"
        text += (
            "⚠️ **Code huấn luyện này cần chạy ở local.**\n\n"
            "**Hướng dẫn chạy:**\n"
            "1. Cài dependencies cần thiết (ví dụ: `pip install tensorflow` hoặc `pip install torch`)\n"
            "2. Lưu code vào file `solution.py`\n"
            "3. Chạy bằng lệnh: `python solution.py`\n\n"
            "**Lưu ý khi train:** Điều chỉnh `epochs` và `batch_size` phù hợp với tài nguyên máy."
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
    """Sinh mã và giải thích thêm cho ví dụ huấn luyện mô hình."""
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
