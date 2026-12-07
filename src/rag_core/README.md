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

## Tài nguyên RAG dùng chung

Tutor, Quiz và Coding gọi `await resource_manager.acquire_resource(...)` với getter tương ứng. Lệnh này trả ngay tài nguyên đã sẵn sàng. Các request cùng chờ một tài nguyên dùng chung một lượt khởi tạo trên worker riêng. Coding cũng chạy truy hồi và tái xếp hạng trên worker thread.

Worker kiểm tra còn request đợi sau khi lấy khóa khởi tạo. Khi request cuối cùng hủy hoặc khi backend shutdown, lượt khởi tạo chưa bắt đầu sẽ bị bỏ qua. Builder đã bắt đầu có thể hoàn tất. Xem [test vòng đời khởi tạo](../../tests/api/test_server_startup.py).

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

Backend sẽ lấy response này để:

1. stream metadata về frontend;
2. lưu assistant message vào PostgreSQL;
3. áp dụng [quy tắc ghi cache chat](../../backend/app/core/cache/README.md).

---

## Lưu ý khi chỉnh sửa

- `state.py` ảnh hưởng toàn bộ graph, sửa phải rất cẩn thận.
- Prompt trong `agents/` đã tối ưu tiếng Việt, không rewrite lớn nếu không cần.
- Nếu thêm agent mới, cần cập nhật `lang_graph_rag.py`, routing và docs.
- Coding và Math ghi rõ trạng thái chưa kiểm chứng vì tính năng thực thi Python đang tắt.
