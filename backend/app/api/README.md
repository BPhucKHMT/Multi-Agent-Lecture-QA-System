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

Xem [hợp đồng API chat](../../README.md#chat-streaming-contract) để biết định dạng SSE và cách đọc lịch sử.

### Hạn mức chat

Mỗi tài khoản có hạn mức riêng là 10 yêu cầu được chấp nhận trong cửa sổ trượt 10 phút, kể cả khi nhiều tài khoản dùng chung địa chỉ IP. Đổi phiên đăng nhập hoặc địa chỉ IP vẫn dùng hạn mức của cùng tài khoản.

API kiểm tra hạn mức sau khi xác thực. Khi hết lượt, API trả HTTP 429 với thông báo thử lại sau trong trường `detail`. Chỉ yêu cầu được chấp nhận mới chiếm lượt.

Yêu cầu thử lại một lượt đã lưu câu trả lời (cùng `conversation_id`, `turn_id` và `user_message` của tài khoản) không chiếm lượt và vẫn được chấp nhận khi đã hết lượt. Mọi yêu cầu cần sinh câu trả lời, kể cả khi dùng lại `turn_id` của lượt chưa lưu, đều chiếm một lượt.

Backend dùng `EVAL` để kiểm tra và ghi nhận lượt trong cùng một thao tác nguyên tử. Nếu Redis thực thi lại lệnh với cùng mã yêu cầu, lượt đã ghi nhận trong cửa sổ vẫn được chấp nhận và chỉ tính một lần. Nếu Redis báo lỗi khi kiểm tra hạn mức sau xác thực, backend cho phép yêu cầu đi tiếp và ghi log lỗi chung.

Khóa Redis dùng mã tài khoản dẫn xuất bằng HMAC với `JWT_SECRET`. Redis lưu mã yêu cầu do backend tạo và thời điểm chấp nhận. Khóa hết hạn 10 phút sau lần ghi nhận lượt mới gần nhất. Khi mất khóa hoặc đổi `JWT_SECRET`, lượt tiếp theo bắt đầu một cửa sổ mới.
