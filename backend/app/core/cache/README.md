# cache — Redis Semantic Cache

`backend/app/core/cache/` chứa logic cache cho backend, hiện tập trung vào Redis Stack semantic cache dùng cho chat response.

---

## Mục tiêu

- Tái sử dụng câu trả lời cho câu hỏi giống hoặc tương tự trong cùng ngữ cảnh chat.
- Giảm số lần gọi LangGraph/RAG/LLM.
- Không thay thế PostgreSQL chat history.

---

## Cấu trúc

```txt
cache/
├── semantic.py       # Exact hash + vector search + guard/filter
└── shared_answer.py  # Cache dùng chung cho lượt đầu theo phiên bản corpus
```

---

## Data model trong Redis

```txt
semantic_cache:v2:item:{scope}:{sha256(normalized_question)} -> HASH có TTL
idx:semantic_cache:v2 -> RediSearch vector index
```

Scope là mã SHA-256 của ID người dùng đã xác thực, ID hội thoại và danh sách
các tin nhắn trước đó theo đúng thứ tự đưa vào workflow, gồm vai trò và nội dung
của từng tin nhắn. Hash lưu câu hỏi, câu trả lời đầy đủ và vector float32 dạng
nhị phân. Xem [mã đọc và ghi hash](semantic.py) để biết các trường cụ thể.

Tra cứu exact đọc chính hash được lập chỉ mục cho KNN. Cả hai dùng chung thời
hạn `SEMANTIC_CACHE_TTL_SECONDS`, tính từ lần ghi gần nhất.

---

## Cache câu trả lời dùng chung

`SHARED_ANSWER_CACHE_ENABLED` (mặc định `false`; Docker Compose đặt `true`) cho
phép mọi người dùng dùng chung câu trả lời của lượt đầu không có lịch sử. Khóa
`shared_answer:v1:{sha256([revision, normalized_question])}` có TTL 24 giờ.
`revision` lấy từ các tệp chunks mà tiến trình API đã nạp khi tạo retriever, nên
tệp trên đĩa đổi mà API chưa nạp lại thì không có câu trả lời nào được ghi dưới
phiên bản mới. Chỉ câu trả lời RAG của tutor có nguồn bài giảng và qua bộ lọc
chất lượng mới được ghi. Cache này được tra trước semantic cache; xem
[mã nguồn](shared_answer.py).

---

## Lookup flow

```txt
Question + scope đã xác thực
  ↓
Kiểm tra điều kiện cache, tạo exact key
  ├─ Exact hit: dùng ngay
  └─ Exact miss:
      ↓
    KNN vector search top-k trong cùng scope
      ↓
    Với từng candidate:
      - similarity threshold
      - intent guard
      - quality/cache scope
      - keyword overlap nếu chưa đủ strong threshold
      ↓
    Hit hoặc miss
```

Khi miss, backend gọi workflow. Lượt chat chỉ ghi cache khi đã có vector từ lần
tra cứu và câu trả lời đạt bộ lọc chất lượng. Xem [luồng chat](../../services/README.md#chat-service)
để biết thứ tự lưu PostgreSQL và gửi SSE.

---

## Vì sao cần Redis binary client?

Embedding được ghi vào Redis dưới dạng bytes. Nếu dùng client `decode_responses=True`, redis-py có thể cố decode vector binary thành text và lỗi.

Semantic cache phải dùng:

```python
redis.from_url(settings.REDIS_URL, decode_responses=False)
```

---

## Vòng đời và quyền Redis

Sau khi mất dữ liệu Redis, cache được tạo lại từ các lượt chat đủ điều kiện.
Tra cứu bỏ qua các mục cache dùng chung đời cũ nằm ngoài namespace và index v2.
Lịch sử PostgreSQL không được dùng để nạp cache lúc khởi động.

Nếu dùng tài khoản Redis Stack giới hạn quyền, cấp `HGETALL` cho tra cứu exact,
`FT.INFO`, `FT.CREATE` và `FT.SEARCH` cho index v2, cùng `EVAL`, `HSET` và
`EXPIRE` để ghi hash với TTL trong cùng một script. Khi cache không khả dụng,
chat vẫn tiếp tục qua workflow.

## Kiểm thử thời hạn và quyền ghi cache

Chạy `python -m pytest -q tests/api/test_private_chat_cache.py -k share_expiry` để
kiểm tra cả hai cách tra cứu trước và sau khi cache hết hạn. Ca kiểm thử Lua
chạy cục bộ. Đặt `TEST_REDIS_URL` trỏ tới Redis Stack dành riêng cho kiểm thử
để chạy thêm các ca tích hợp.

Chạy `python -m pytest -q tests/api/test_private_chat_cache.py -k 'maxmemory or without_hget'`
để kiểm tra giới hạn bộ nhớ và quyền ghi cache. Đặt `TEST_REDIS_SERVER` là
đường dẫn đến tệp thực thi `redis-server` 6.2 để chạy các ca tích hợp với một
tiến trình Redis riêng qua Unix socket.
