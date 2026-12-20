# services — Backend Business Logic

`backend/app/services/` contains backend business logic. FastAPI endpoints call into services to handle requests, while services interact with the DB, Redis, or the AI engine in `src/`.

---

## Structure

```txt
services/
├── auth.py     # Register/login/password hashing/token flow
├── chat.py     # Streaming chat, DB history, Redis cache, LangGraph call
├── videos.py   # Video metadata/index service
└── summary.py  # Summary Hub service
```

---

## Chat Service

`chat.py` is the most important file in the service layer.

Main flow:

```txt
Look up saved chat turn in PostgreSQL
  ├─ Same turn ID and question in the same conversation → replay metadata containing the saved answer
  ├─ Same turn ID in the same conversation with a different question → return error
  └─ New turn → load session history and check cache by context
                ├─ Hit → stream cached answer
                └─ Miss → run LangGraph and stream tokens/context/status
                ↓
                Validate response, commit Q&A pair in one transaction
                ↓
                Apply cache write eligibility rules to the newly generated answer
                ↓
                Send final metadata and [DONE]
```

If a retry fails, the service rechecks PostgreSQL to replay a valid answer
that a concurrent request may have saved for the same turn.

See [chat cache rules](../core/cache/README.md) for context scoping and write
eligibility, and the [SSE contract](../../README.md#chat-streaming-contract)
for frame formatting.

---

## Video Summarization

- `summary.py` matches the video ID against filenames without extensions, case-sensitively. Following the course directory walk order, the API prefers the last match found in `processed_transcripts`. If it is missing or unusable, the API tries the first match found in `transcripts`. Unreadable files, invalid UTF-8, empty files, or files containing only canonical timestamp ranges with no content are unusable.
- Each request reads the file before checking cache. That same read computes the SHA-256 hash for the video-scoped cache key and builds the prompt. Restoring the exact previous bytes allows the API to reuse a cached summary.
- Redis caches summaries for 7 days. When Redis does not return a valid summary, the service checks an in-process cache. That cache holds up to 128 entries and evicts the least recently accessed entry when full. Redis write errors still allow the service to return the newly generated result.

## Principles

- Endpoints should not contain complex business logic.
- Services may know DB models and integration details.
- For chat, never skip DB persistence even on a cache hit.
