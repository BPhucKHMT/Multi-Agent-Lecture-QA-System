# cache — Redis Semantic Cache

`backend/app/core/cache/` chứa logic cache cho backend, hiện tập trung vào Redis Stack semantic cache dùng cho chat response.

---

## Mục tiêu

- Trả nhanh câu hỏi đã hỏi hoặc câu hỏi rất giống.
- Giảm số lần gọi LangGraph/RAG/LLM.
- Không thay thế PostgreSQL chat history.

---

## Cấu trúc

```txt
cache/
└── semantic.py   # Exact hash + vector search + guard/filter
```

---

## Data model trong Redis

```txt
semantic_cache:v2:item:{scope}:{sha256(normalized_question)} -> HASH có TTL
idx:semantic_cache:v2 -> RediSearch vector index
```

Một item hash chứa:

- `prompt`: câu hỏi gốc;
- `response_json`: response đầy đủ;
- `response_text`: text để kiểm tra quality;
- `response_type`: `rag`, `direct`, `tutor`;
- `quality_status`: thường là `ok`;
- `cache_scope`: SHA-256 của ID người dùng, ID hội thoại và lịch sử (vai trò và nội dung) đưa vào workflow;
- `embedding`: vector float32 binary.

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

---

## Vì sao cần Redis binary client?

Embedding được ghi vào Redis dưới dạng bytes. Nếu dùng client `decode_responses=True`, redis-py có thể cố decode vector binary thành text và lỗi.

Semantic cache phải dùng:

```python
redis.from_url(settings.REDIS_URL, decode_responses=False)
```

---

## Source of truth

PostgreSQL vẫn lưu đầy đủ:

```txt
user question + assistant response + session_id + metadata
```

Cache được tạo từ các lượt chat đủ điều kiện. Lịch sử đã lưu không được dùng
để nạp cache lúc khởi động. Dữ liệu Redis đời cũ nằm ngoài namespace và index v2.

## Kiểm thử thời hạn cache

Chạy `python -m pytest -q tests/api/test_private_chat_cache.py -k share_expiry` để
kiểm tra cả hai cách tra cứu trước và sau khi cache hết hạn. Ca kiểm thử Lua
chạy cục bộ. Đặt `TEST_REDIS_URL` trỏ tới Redis Stack dành riêng cho kiểm thử
để chạy thêm các ca tích hợp.

Chạy `python -m pytest -q tests/api/test_private_chat_cache.py -k 'maxmemory or without_hget'`
để kiểm tra giới hạn bộ nhớ và quyền ghi cache. Đặt `TEST_REDIS_SERVER` là
đường dẫn đến tệp thực thi `redis-server` 6.2 để chạy các ca tích hợp với một
tiến trình Redis riêng qua Unix socket.
