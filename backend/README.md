# backend — FastAPI Service

`backend/` là FastAPI service chính của PUQ Q&A: auth, chat streaming, video management, PostgreSQL persistence, Redis semantic cache. Service này gọi vào `src/rag_core` để tạo câu trả lời AI.

---

## Cấu trúc thư mục chi tiết

```txt
backend/
├── requirements.txt          # Backend dependencies
├── alembic.ini               # Alembic DB migration config
├── alembic/
│   ├── README
│   ├── env.py                # Alembic environment
│   ├── script.py.mako        # Migration template
│   └── versions/
│       └── 82e56a755f71_initial_migration.py  # Initial DB migration
├── docs/
│   ├── backend.md
│   └── backend_research.md
├── app/
│   ├── __init__.py
│   ├── main.py               # FastAPI entry point + lifespan startup
│   ├── deps.py               # FastAPI dependencies
│   ├── api/
│   │   ├── __init__.py
│   │   ├── README.md
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── router.py     # API v1 router
│   │       └── endpoints/
│   │           ├── __init__.py
│   │           ├── auth.py   # Auth endpoints (register, login, refresh)
│   │           ├── chat.py   # Chat streaming endpoint
│   │           ├── schemas.py # Pydantic schemas
│   │           └── videos.py # Video listing endpoints
│   ├── core/
│   │   ├── __init__.py
│   │   ├── README.md
│   │   ├── config.py         # App configuration (Pydantic Settings)
│   │   ├── security.py       # JWT + password hashing
│   │   └── cache/
│   │       ├── __init__.py
│   │       ├── README.md
│   │       └── semantic.py   # Semantic cache logic (Redis)
│   ├── db/
│   │   ├── __init__.py
│   │   ├── README.md
│   │   ├── session.py        # SQLAlchemy DB session đồng bộ
│   │   └── redis.py          # Redis client
│   ├── models/
│   │   ├── __init__.py
│   │   ├── README.md
│   │   └── user.py           # SQLAlchemy User model
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── README.md
│   │   └── chat.py           # Chat Pydantic schemas
│   └── services/
│       ├── __init__.py
│       ├── README.md
│       ├── auth.py           # Auth business logic
│       ├── chat.py           # Chat service (calls src.rag_core)
│       ├── summary.py        # Summary service
│       └── videos.py         # Video business logic
└── README.md
```

---

## Dependencies chính

- FastAPI 0.115.0 + uvicorn
- SQLAlchemy 2.0 + psycopg2 + Alembic (PostgreSQL)
- redis 5.1.1
- python-jose + passlib (JWT + bcrypt)
- pydantic 2.9.2 + pydantic-settings
- httpx (internal HTTP calls)

---

## API endpoints

| Endpoint | Mô tả |
|---|---|
| `POST /api/v1/auth/register` | Trả `201 Created` khi tạo tài khoản. Trả `409 Conflict` nếu email hoặc tên đăng nhập đã được sử dụng, kể cả khi yêu cầu đăng ký gửi đồng thời. Trường `detail` cho biết trường bị trùng. |
| `POST /api/v1/auth/login` | Đăng nhập, nhận access + refresh token |
| `POST /api/v1/auth/refresh` | Làm mới access token |
| `POST /api/v1/auth/logout` | Đăng xuất |
| `POST /api/v1/chat/stream` | Stream phản hồi chat qua SSE |
| `GET /api/v1/chat/history` | Đọc lịch sử của một hội thoại |
| `GET /api/v1/chat/sessions` | Liệt kê hội thoại theo hoạt động gần nhất |
| `DELETE /api/v1/chat/sessions/{session_id}` | Xóa toàn bộ tin nhắn của hội thoại thuộc người dùng hiện tại |
| `GET /api/v1/videos` | Danh sách video bài giảng |
| `POST /api/v1/videos/summary` | Tóm tắt video bài giảng. Xem hợp đồng API tại `/docs`. |

---

## Chat streaming contract

Để thử lại an toàn, gửi cùng `conversation_id`, `user_message` và `turn_id`.
Khi gửi `turn_id`, request phải có `conversation_id`. Client cũ có thể
bỏ `turn_id`. Nếu cũng bỏ `conversation_id`, server tạo mã hội thoại mới. Xem
[ChatRequest](app/schemas/api.py) và [luồng xử lý chat](app/services/README.md#chat-service).

Mỗi frame SSE có dòng `data:` và kết thúc bằng một dòng trống. Các frame
`status`, `token` và `context` có thể xen kẽ. Một luồng thành công có đúng
một frame `metadata` hợp lệ theo sau bởi `data: [DONE]`.

```text
data: {"type":"metadata","conversation_id":"...","response":{"type":"direct","text":"Chào bạn!"}}

data: [DONE]

```

Khi xử lý thất bại, backend gửi frame JSON `{"type":"error","content":"..."}`
rồi gửi `[DONE]`. Nếu luồng kết thúc trước khi nhận đủ metadata hợp lệ và
`[DONE]`, client coi lượt chat là thất bại.

`GET /api/v1/chat/history?session_id=...` trả tối đa 50 tin nhắn mới nhất của
hội thoại thuộc người dùng hiện tại theo thứ tự đọc. Nếu bỏ `session_id`,
API chọn hội thoại có hoạt động gần nhất. Response tuân theo
[ChatHistoryEntry](app/schemas/api.py).

`GET /api/v1/chat/sessions` trả tối đa 20 hội thoại theo hoạt động gần nhất.
Tiêu đề và `created_at` lấy từ tin nhắn đầu tiên của mỗi hội thoại.

`DELETE /api/v1/chat/sessions/{session_id}` trả `204` sau khi xóa hoặc `404` nếu
người dùng hiện tại không có hội thoại đó. Câu hỏi và câu trả lời của hội thoại
đã xóa có thể vẫn nằm trong bộ nhớ đệm ngữ nghĩa Redis riêng của tài khoản đến
khi mục cache hết hạn theo TTL cấu hình (mặc định 24 giờ). Người dùng khác không
thể truy cập các mục cache này.

### Đo tải chat SSE cục bộ

Từ thư mục gốc, dùng môi trường Python 3.12 đã cài dependencies backend.

```bash
python -m pip install -r requirements.test.txt
python -m scripts.chat_concurrency_smoke
```

Lệnh chạy ba đợt cho mỗi mức 1, 50 và 100 request đồng thời. Mỗi request dùng
một tài khoản, JWT, phiên đăng nhập và hội thoại riêng. Mỗi vị trí đồng thời có
client HTTP riêng. Có thể thử nhanh với `--concurrency 1 --rounds 1`. Mỗi request
có hạn 10 giây.

Uvicorn mở một cổng tạm trên `127.0.0.1` và chạy route thật với xác thực JWT,
kiểm tra phiên, hạn mức chat, logic đọc/lưu hội thoại và đóng khung SSE thật.
Mặc định dùng FakeRedis chạy Lua trong tiến trình với độ trễ 5 ms mỗi thao tác.
Luồng sinh trả lời phát hai token cố định sau 75 ms và thêm 25 ms.
Semantic cache, tracing, lifespan của ứng dụng chính, Redis từ xa, LangGraph,
truy hồi và nhà cung cấp mô hình nằm ngoài phép đo.

Trên Linux, chạy hai lệnh sau bằng tài khoản thường để so sánh ở cùng mức tải.
`--postgres-bin` trỏ đến thư mục chứa `initdb`, `pg_ctl` và `postgres`. Với
gói giải nén thủ công, đặt `LD_LIBRARY_PATH` trỏ đến các thư viện đã giải nén.

```bash
python -m scripts.chat_concurrency_smoke --concurrency 50 100 --rounds 3
python -m scripts.chat_concurrency_smoke --concurrency 50 100 --rounds 3 \
  --postgres-bin /usr/lib/postgresql/14/bin
```

Chế độ mặc định dùng session giả với lịch sử rỗng và độ trễ 10 ms cho mỗi
thao tác mô phỏng. Chế độ PostgreSQL tạo và dọn một cụm tạm dùng cổng loopback,
khởi tạo schema của ứng dụng, chạy Alembic lên `head` và dùng pool thật của
backend (5 kết nối, tối đa 10 kết nối bổ sung, bật kiểm tra trước khi dùng).
Mỗi lượt bắt đầu với hội thoại mới. Việc tạo tài khoản, phiên và lượt làm nóng
nằm ngoài thời gian đo. Các con số mô tả tải cục bộ với các fixture trên.

Để so sánh FakeRedis và Redis thật, giữ `--postgres-bin` ở cả hai lượt chạy
và thêm `--redis-server /usr/bin/redis-server` ở lượt Redis thật. Đổi thứ tự
hai chế độ khi lặp lại phép đo. Lệnh tự khởi động và dọn Redis tạm. Redis chỉ
nghe trên Unix socket riêng và tắt ghi dữ liệu xuống đĩa.
Chế độ này dùng client Redis của backend cho kiểm tra thu hồi JWT và Lua hạn
mức chat. JSON ghi chế độ Redis, giao thức kết nối và phiên bản Redis thật.
`simulated_delays_ms.redis_operation` là `null` khi dùng Redis thật.

JSON tổng hợp mã HTTP, kết quả SSE, tổng thời gian các đợt đã đo và số lượt
thành công mỗi giây. p50/p95 của token đầu tiên chỉ tính lượt đã nhận token có
nội dung. p50/p95 hoàn tất chỉ tính lượt có câu trả lời hợp lệ, metadata đúng hội
thoại, `[DONE]` và kết thúc HTTP body. Lệnh trả mã khác 0 nếu có lượt thất bại.
`history_*_schedule_ms` đo từ lúc gọi hàm chuyển công việc sang worker đến khi
worker bắt đầu. `history_*_worker_ms` đo thời gian thực thi đọc hoặc lưu lịch sử.
`pool_checkout_ms` có trong chế độ PostgreSQL và đo thời gian lấy kết nối qua
SQLAlchemy, gồm thời gian chờ pool, kiểm tra kết nối và mở kết nối mới khi cần.

---

## Chạy backend

Cấu hình `JWT_SECRET` trước khi chạy API. [Hướng dẫn chạy trực tiếp](../README.md#step-2-configure-environment-variables)

Khi khởi động, API yêu cầu `JWT_SECRET` ký và xác minh được JWT với
`JWT_ALGORITHM`. API từ chối giá trị trống, giá trị giữ chỗ và khóa mẫu đã
công khai. Với HMAC, `HS256`, `HS384` và `HS512` cần khóa bí mật dài tối thiểu
lần lượt 32, 48 và 64 byte khi mã hóa UTF-8. API từ chối khóa công khai ở
định dạng PEM hoặc SSH và chứng chỉ X.509 ở dạng PEM hoặc DER mã hóa Base64
khi dùng HMAC.

Khi thay khóa ký, access token và refresh token đã cấp bằng khóa cũ mất hiệu
lực. Người dùng cần đăng nhập lại.

Backend import trực tiếp AI engine. Cài dependencies CPU từ thư mục gốc
bằng `pip install -r requirements.cpu.txt`, sau đó làm theo hướng dẫn
[chạy migration](../README.md#step-3-run-database-migrations) và
[khởi động backend](../README.md#step-4-run-the-services).

### Prewarm

Backend nhận request trong khi RAG prewarm chạy nền. Prewarm tạo embedding cục bộ cho một truy vấn Chroma rồi chấm một cặp truy vấn và tài liệu bằng reranker cục bộ. Nếu prewarm lỗi, backend ghi log và tiếp tục nhận request. Khi shutdown, worker kiểm tra tín hiệu dừng giữa các bước prewarm RAG.

Xem [cách lấy tài nguyên RAG trong request](../src/rag_core/README.md#tài-nguyên-rag-dùng-chung).

### Kiểm tra trạng thái

- `GET /health` báo tiến trình API đang chạy.
- `GET /health/ready` trả `200` khi PostgreSQL (`SELECT 1`), Redis (`PING`) và RAG prewarm đều đạt. Khi có lỗi hoặc prewarm chưa xong, endpoint trả `503` và trường `checks` đánh dấu từng kiểm tra bằng `true` hoặc `false`.

Docker Compose dùng `/health/ready` cho cả API CPU và GPU, với 5 phút khởi động trước khi tính lần kiểm tra thất bại. Frontend chờ API của profile đang bật trong lúc khởi động. Nếu API bị đánh dấu `unhealthy`, Compose cảnh báo và có thể vẫn khởi động frontend vì dependency theo profile là tùy chọn. Lệnh `up --no-deps` bỏ qua bước chờ này.

---

## Database

- PostgreSQL là **source of truth** cho user, session và chat history.
- Alembic quản lý migrations trong `backend/alembic/`.
- [Khôi phục cache chat và quyền Redis](app/core/cache/README.md#vòng-đời-và-quyền-redis).
- Xem [các chức năng dùng Redis](app/db/README.md#redis).

---

## Quy ước khi sửa backend

- Endpoint mới thêm vào `app/api/v1/endpoints/` và register trong `router.py`.
- Service logic để trong `app/services/`, không nhét trực tiếp vào endpoint.
- Pydantic schemas để trong `app/schemas/`.
- Khi sửa chat stream, kiểm tra đủ event types: `status`, `token`, `context`, `metadata`, `error`, `[DONE]`.
