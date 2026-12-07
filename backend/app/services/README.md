# services — Backend Business Logic

`backend/app/services/` chứa logic nghiệp vụ phía backend. Endpoint FastAPI gọi vào service để xử lý request, còn service có thể gọi DB, Redis hoặc AI engine trong `src/`.

---

## Cấu trúc

```txt
services/
├── auth.py     # Register/login/password hashing/token flow
├── chat.py     # Streaming chat, DB history, Redis cache, LangGraph call
├── videos.py   # Video metadata/index service
└── summary.py  # Summary Hub service
```

---

## Chat service

`chat.py` là file quan trọng nhất trong service layer.

Flow chính:

```txt
Tra lượt chat đã lưu trong PostgreSQL
  ├─ Thử lại cùng lượt và câu hỏi → phát lại metadata đã lưu và [DONE]
  └─ Lượt mới → đọc lịch sử phiên và tra cache theo ngữ cảnh
                ├─ Hit → stream câu trả lời trong cache
                └─ Miss → chạy LangGraph và stream tokens/context/status
                ↓
                Kiểm tra phản hồi, commit cặp hỏi đáp trong một transaction
                ↓
                Áp dụng điều kiện ghi cache cho câu trả lời mới sinh
                ↓
                Gửi metadata cuối và [DONE]
```

Xem [quy tắc cache chat](../core/cache/README.md) để biết cách xác định ngữ cảnh và điều kiện ghi.

---

## Nguyên tắc

- Endpoint không nên chứa business logic phức tạp.
- Service được phép biết DB model và integration details.
- Với chat, không bỏ bước lưu DB kể cả khi cache hit.
- Exception trong stream cần trả event `error` và `[DONE]` để frontend không treo.
