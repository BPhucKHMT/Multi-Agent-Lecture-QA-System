# rag_core — LangGraph Multi-Agent Workflow

`src/rag_core/` là trung tâm điều phối AI của hệ thống. Module này định nghĩa graph LangGraph, supervisor routing, state dùng chung, các agent chuyên trách và tools hỗ trợ.

---

## Vai trò

```txt
backend chat service
  ↓
workflow.astream_events(initial_state)
  ↓
Supervisor
  ↓
Specialized agent
  ↓
Final response JSON
```

Backend dùng stream events từ graph để gửi status/token/context về frontend.

---

## Cấu trúc

```txt
rag_core/
├── lang_graph_rag.py      # Graph chính + supervisor node + routing
├── state.py               # State schema dùng trong graph
├── resource_manager.py    # Prewarm/cache resource nặng
├── offline_rag.py         # Truy hồi và sinh câu trả lời Tutor
├── agents/
│   ├── tutor.py           # Agent RAG kiến thức bài giảng
│   ├── coding.py          # Agent sinh mã và giải thích
│   ├── math.py            # Agent giải toán và trình bày từng bước
│   ├── quiz.py            # Agent tạo trắc nghiệm
│   └── direct.py          # Agent trả lời trực tiếp
└── tools/
    └── sandbox.py         # Cổng từ chối thực thi mã Python
```

---

## Agent routing

Supervisor quyết định agent theo intent:

| Agent | Khi nào dùng |
|---|---|
| `Tutor` | Hỏi kiến thức bài giảng, cần RAG/citation |
| `Coding` | Hỏi code, debug và thuật toán |
| `Math` | Bài toán công thức, đại số, giải tích, xác suất |
| `Quiz` | Yêu cầu tạo câu hỏi/trắc nghiệm |
| `Direct` | Chào hỏi, câu hỏi tổng quát không cần retrieval |

Supervisor chọn route bằng Jev, fallback sang Luna khi Jev lỗi; Direct chỉ nhận diện lời chào khi tool không truyền query.

---

## Response contract

Các agent nên trả dict có dạng gần như:

```python
{
    "text": "Nội dung Markdown tiếng Việt",
    "video_url": ["https://..."],
    "type": "rag" | "direct" | "coding" | "math"
}
```

Backend phát lại metadata đã lưu và `[DONE]` khi nhận lần thử lại cùng lượt
và câu hỏi. Với lượt mới, backend xử lý response như sau:

1. Kiểm tra phản hồi và lưu cặp hỏi đáp vào PostgreSQL trong một transaction.
2. Áp dụng [quy tắc ghi cache chat](../../backend/app/core/cache/README.md) cho câu trả lời mới sinh.
3. Gửi metadata cuối và `[DONE]` về frontend.

---

## Lưu ý khi chỉnh sửa

- `state.py` ảnh hưởng toàn bộ graph, sửa phải rất cẩn thận.
- Prompt trong `agents/` đã tối ưu tiếng Việt, không rewrite lớn nếu không cần.
- Nếu thêm agent mới, cần cập nhật `lang_graph_rag.py`, routing và docs.
- Coding và Math ghi rõ trạng thái chưa kiểm chứng vì tính năng thực thi Python đang tắt.
