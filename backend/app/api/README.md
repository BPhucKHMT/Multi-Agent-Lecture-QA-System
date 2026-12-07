# api — FastAPI Routers

`backend/app/api/` chứa tầng HTTP routing của backend. Các endpoint ở đây chỉ nên nhận request, gọi service tương ứng và trả response/stream về client.

---

## Cấu trúc

```txt
api/
└── v1/
    ├── router.py          # Gắn các endpoint group vào API v1
    └── endpoints/
        ├── auth.py        # Register/login/refresh/logout
        ├── chat.py        # SSE chat stream/history/sessions
        ├── videos.py      # Video list/metadata
        └── schemas.py     # Request/response schema cục bộ cho endpoint
```

---

## Nguyên tắc

- Endpoint mỏng, business logic để trong `backend/app/services/`.
- Auth dependency dùng `get_current_user` từ `deps.py`.
- DB session lấy qua `get_db`.
- Redis semantic cache trong chat endpoint dùng `get_redis_binary`.

---

## Chat endpoint

`POST /api/v1/chat/stream` trả Server-Sent Events:

```txt
status -> token -> context -> metadata -> [DONE]
```

Frontend phải xử lý event stream thay vì chờ JSON response một lần.

Tài khoản đã xác thực được gửi tối đa 10 yêu cầu chat trong cửa sổ trượt 10 phút.
Các phiên đăng nhập và địa chỉ IP của cùng một tài khoản dùng chung hạn mức.
Khóa hạn mức Redis dùng mã định danh tài khoản dẫn xuất bằng HMAC để tránh lưu ID gốc.
Redis kiểm tra và ghi nhận lượt được chấp nhận trong cùng một thao tác nguyên tử.
Khi vượt hạn mức, API trả HTTP 429 và yêu cầu bị từ chối không chiếm lượt.
Yêu cầu thiếu xác thực hoặc có token không hợp lệ bị từ chối trước khi tính hạn mức.
Nếu Redis không xác định được hạn mức sau khi xác thực, API vẫn mở stream và chỉ ghi log loại lỗi chung.
