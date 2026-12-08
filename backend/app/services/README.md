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
Load history từ PostgreSQL
  ↓
Lưu user message
  ↓
Check Redis semantic cache
  ├─ Hit: stream cached response + lưu assistant
  └─ Miss: gọi LangGraph workflow
          ↓
      Stream tokens/context/status
          ↓
      Lưu assistant response
          ↓
      Ghi Redis nếu cacheable
```

---

## Tóm tắt video

- `summary.py` đối chiếu mã video với tên tệp bỏ phần mở rộng, có phân biệt chữ hoa và chữ thường. Theo thứ tự duyệt thư mục khóa học, API ưu tiên bản cuối cùng tìm thấy trong `processed_transcripts`. Nếu bản đó thiếu hoặc không dùng được, API thử bản đầu tiên tìm thấy trong `transcripts`. Tệp không đọc được, sai mã hóa UTF-8, rỗng hoặc chỉ có các khoảng thời gian dạng chuẩn chưa kèm nội dung đều không dùng được.
- Mỗi yêu cầu đọc tệp trước khi tra cache. Cùng một lần đọc cung cấp dữ liệu để tính SHA-256 cho khóa cache theo mã video và để tạo prompt. Nếu khôi phục đúng các byte trước đó, API có thể dùng lại bản tóm tắt còn trong cache.
- Redis giữ bản tóm tắt trong 7 ngày. Khi Redis không trả về bản tóm tắt hợp lệ, service tra cache trong tiến trình. Cache này giữ tối đa 128 mục và khi đầy sẽ loại mục có lần truy cập cuối xa nhất. Lỗi lệnh ghi Redis vẫn cho phép service trả kết quả vừa tạo.

## Nguyên tắc

- Endpoint không nên chứa business logic phức tạp.
- Service được phép biết DB model và integration details.
- Với chat, không bỏ bước lưu DB kể cả khi cache hit.
- Exception trong stream cần trả event `error` và `[DONE]` để frontend không treo.
