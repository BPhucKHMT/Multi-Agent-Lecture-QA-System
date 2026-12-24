# backend — FastAPI Service

`backend/` is the main FastAPI service for PUQ Q&A: auth, chat streaming, video management, PostgreSQL persistence, and Redis semantic caching. This service calls into `src/rag_core` to generate AI answers.

---

## Directory Structure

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
│   │       ├── semantic.py   # Semantic cache logic (Redis)
│   │       └── shared_answer.py  # Shared first-turn answer cache (Redis)
│   ├── db/
│   │   ├── __init__.py
│   │   ├── README.md
│   │   ├── session.py        # Synchronous SQLAlchemy DB session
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

## Key Dependencies

- FastAPI 0.115.0 + uvicorn
- SQLAlchemy 2.0 + psycopg2 + Alembic (PostgreSQL)
- redis 5.1.1
- python-jose + passlib (JWT + bcrypt)
- pydantic + pydantic-settings (versions pinned in `requirements.txt`)
- httpx (internal HTTP calls)

---

## API Endpoints

| Endpoint | Description |
|---|---|
| `POST /api/v1/auth/register` | Returns `201 Created` when an account is created. Returns `409 Conflict` if the email or username is already in use, including under concurrent registration requests. The `detail` field identifies the duplicate field. |
| `POST /api/v1/auth/login` | Sign in and receive access + refresh tokens |
| `POST /api/v1/auth/refresh` | Refresh access token |
| `POST /api/v1/auth/logout` | Sign out |
| `POST /api/v1/chat/stream` | Stream chat responses over SSE |
| `GET /api/v1/chat/history` | Read message history for a conversation |
| `PUT /api/v1/chat/messages/{message_id}/feedback` | Rate an answer as helpful or not helpful |
| `DELETE /api/v1/chat/messages/{message_id}/feedback` | Remove the rating from an answer |
| `GET /api/v1/chat/sessions` | List conversations by most recent activity |
| `DELETE /api/v1/chat/sessions/{session_id}` | Delete all messages in a conversation owned by the current user |
| `GET /api/v1/videos` | List lecture videos |
| `POST /api/v1/videos/summary` | Summarize a lecture video. See the API contract at `/docs`. |

---

## Chat Streaming Contract

For safe retries, send the same `conversation_id`, `user_message`, and `turn_id`.
When sending `turn_id`, the request must include `conversation_id`. Older clients
may omit `turn_id`. If `conversation_id` is also omitted, the server generates a
new conversation ID. See [ChatRequest](app/schemas/api.py) and
[chat service flow](app/services/README.md#chat-service).

Each SSE frame starts with `data:` and ends with a blank line. `status`,
`token`, and `context` frames may interleave. A successful stream contains
exactly one valid `metadata` frame followed by `data: [DONE]`.

```text
data: {"type":"metadata","conversation_id":"...","response":{"type":"direct","text":"Hello!"},"message_id":"..."}

data: [DONE]

```

`message_id` identifies the saved answer and is used to [rate it](#answer-feedback).

When processing fails, the backend emits a JSON frame `{"type":"error","content":"..."}`
followed by `[DONE]`. If the stream ends before receiving both valid metadata
and `[DONE]`, the client treats the turn as failed.

`GET /api/v1/chat/history?session_id=...` returns up to the 50 most recent
messages in the current user's conversation in reading order. If `session_id`
is omitted, the API selects the most recently active conversation. Responses
follow [ChatHistoryEntry](app/schemas/api.py). Saved ratings are returned here in
`feedback`, not in the stream.

`GET /api/v1/chat/sessions` returns up to 20 conversations ordered by most
recent activity. Title and `created_at` come from the first message in each
conversation.

`DELETE /api/v1/chat/sessions/{session_id}` returns `204` after deletion or
`404` if the current user does not own that conversation. Questions and answers
from a deleted conversation may remain in the account's private Redis semantic
cache until the cache entries expire under the configured TTL (default 24 hours).
Other users cannot access these cache entries. First-turn answers may still
remain in the [shared answer cache](app/core/cache/README.md#shared-answer-cache)
and be returned to other users asking the same question; this cache stores
neither the question nor the user identity.

### Answer Feedback

`PUT /api/v1/chat/messages/{message_id}/feedback` accepts `{"rating":"up"}` or
`{"rating":"down"}` and creates or replaces the current user's rating. `DELETE`
on the same path removes it and returns `204`, even if there was no rating. Both
return `404` unless the message is a completed answer owned by the current user.

PostgreSQL is the source of truth for ratings. If the answer has a Langfuse
trace, a background task then writes the rating to that trace as the boolean
score `user_feedback` (`1` for up, `0` for down), or deletes the score when the
rating is removed. Langfuse failures are logged and not retried, and do not
affect the response. Deleting a conversation deletes its ratings from PostgreSQL
but leaves existing Langfuse scores in place.

### Local SSE Chat Load Benchmark

From the repository root, use a Python 3.12 environment with backend dependencies installed.

```bash
python -m pip install -r requirements.test.txt
python -m scripts.chat_concurrency_smoke
```

The command runs three rounds each at 1, 50, and 100 concurrent requests. Each
request uses a separate account, JWT, login session, and conversation. Each
concurrency slot has its own HTTP client. For a quick check, pass
`--concurrency 1 --rounds 1`. Each request has a 10-second timeout.

Uvicorn binds an ephemeral port on `127.0.0.1` and runs the real route with JWT
authentication, session checks, chat rate limiting, history read/write logic,
and real SSE framing. By default it uses FakeRedis running Lua in-process with
5 ms delay per operation. The generation stream emits two fixed tokens after
75 ms and another 25 ms. Semantic cache, tracing, main app lifespan, remote
Redis, LangGraph, retrieval, and model providers are outside this measurement.

On Linux, run the two commands below as an unprivileged user to compare at the
same load. `--postgres-bin` points to the directory containing `initdb`,
`pg_ctl`, and `postgres`. For manually extracted packages, set
`LD_LIBRARY_PATH` to the extracted libraries.

```bash
python -m scripts.chat_concurrency_smoke --concurrency 50 100 --rounds 3
python -m scripts.chat_concurrency_smoke --concurrency 50 100 --rounds 3 \
  --postgres-bin /usr/lib/postgresql/14/bin
```

Default mode uses a fake session with empty history and 10 ms delay per
simulated operation. PostgreSQL mode creates and cleans up a temporary cluster
on loopback, initializes the app schema, runs Alembic to `head`, and uses the
backend's real pool (5 connections, up to 10 overflow, pre-ping enabled). Each
turn starts with a new conversation. Account creation, session setup, and warmup
are excluded from measured timings. The numbers describe local load with those
fixtures.

To compare FakeRedis and real Redis, keep `--postgres-bin` on both runs and add
`--redis-server /usr/bin/redis-server` on the real Redis run. Alternate the
order of the two modes when repeating measurements. The command starts and
cleans up a temporary Redis instance listening only on a private Unix socket
with disk persistence disabled. This mode uses the backend Redis client for JWT
revocation checks and chat rate-limit Lua scripts. The JSON records the Redis
mode, connection protocol, and real Redis version.
`simulated_delays_ms.redis_operation` is `null` when using real Redis.

The JSON aggregates HTTP status codes, SSE outcomes, total elapsed time across
measured rounds, and successful turns per second. First-token p50/p95 only
includes turns that received a content token. Completion p50/p95 only includes
turns with a valid answer, conversation-matched metadata, `[DONE]`, and a
complete HTTP body. The command exits non-zero if any turn fails.
`history_*_schedule_ms` measures from calling the worker offload function until
the worker starts. `history_*_worker_ms` measures the history read or write
execution time. `pool_checkout_ms` is present in PostgreSQL mode and measures
SQLAlchemy connection checkout time, including pool wait, ping check, and
opening a new connection when needed.

---

## Run the Backend

Configure `JWT_SECRET` before running the API. [Local setup guide](../README.md#step-2-configure-environment-variables)

At startup, the API requires `JWT_SECRET` to be able to sign and verify JWTs
with `JWT_ALGORITHM`. The API rejects empty values, placeholder values, and
publicly known sample keys. For HMAC, `HS256`, `HS384`, and `HS512` require
secret keys of at least 32, 48, and 64 UTF-8 bytes respectively. The API
rejects PEM or SSH public keys and PEM or Base64-encoded DER X.509 certificates
when using HMAC.

When rotating the signing key, access and refresh tokens issued with the old key
become invalid. Users must sign in again.

The backend imports the AI engine directly. Install CPU dependencies from the
repository root with `pip install -r requirements.cpu.txt`, then follow the
guides to [run migrations](../README.md#step-3-run-database-migrations) and
[start the backend](../README.md#step-4-run-the-services).

### Prewarm

The backend accepts requests while RAG prewarm runs in the background. Prewarm
creates a local embedding for a Chroma query and scores a query-document pair
with the local reranker. If prewarm fails, the backend logs the error and
continues accepting requests. During shutdown, the worker checks the stop signal
between RAG prewarm steps.

See [how requests obtain RAG resources](../src/rag_core/README.md#shared-rag-resources).

### Health Checks

- `GET /health` reports that the API process is running.
- `GET /health/ready` returns `200` when PostgreSQL (`SELECT 1`), Redis (`PING`), and RAG prewarm all succeed. If any check fails or prewarm has not finished, the endpoint returns `503` with `checks` marking each check `true` or `false`.

Docker Compose uses `/health/ready` for both CPU and GPU API services, with a
5-minute start period before failed checks count. The frontend waits for the
enabled profile's API during startup. If the API is marked `unhealthy`, Compose
warns and may still start the frontend because the profile dependency is
optional. `up --no-deps` skips this wait.

---

## Database

- PostgreSQL is the **source of truth** for users, sessions, and chat history.
- Alembic manages migrations in `backend/alembic/`.
- [Chat cache recovery and Redis permissions](app/core/cache/README.md#lifecycle-and-redis-permissions).
- See [features using Redis](app/db/README.md#redis).

---

## Conventions When Modifying Backend

- Add new endpoints in `app/api/v1/endpoints/` and register them in `router.py`.
- Keep service logic in `app/services/`, not directly inside endpoints.
- Place Pydantic schemas in `app/schemas/`.
- When modifying chat streaming, verify all event types: `status`, `token`, `context`, `metadata`, `error`, `[DONE]`.
