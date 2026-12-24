# api — FastAPI Routers

`backend/app/api/` contains the backend HTTP routing layer. Endpoints here should only accept requests, call the corresponding service, and return responses or streams to the client.

---

## Structure

```txt
api/
└── v1/
    ├── router.py          # Mount endpoint groups onto API v1
    └── endpoints/
        ├── auth.py        # Register/login/refresh/logout
        ├── chat.py        # SSE chat stream/history/sessions/answer feedback
        ├── videos.py      # Video list/metadata
        └── schemas.py     # Local endpoint request/response schemas
```

---

## Principles

- Keep endpoints thin; place business logic in `backend/app/services/`.
- Auth dependencies use `get_current_user` from `deps.py`.
- DB sessions are injected via `get_db`.
- Redis semantic cache in the chat endpoint uses `get_redis_binary`.

---

## Chat Endpoint

See [chat API contract](../../README.md#chat-streaming-contract) for the SSE format and history reads.

### Chat Rate Limit

Each account has its own quota of 10 accepted requests in a sliding 10-minute
window, even when multiple accounts share an IP address. Switching login
sessions or IP addresses still uses the same account quota.

The API checks the rate limit after authentication. When exhausted, it returns
HTTP 429 with a retry-after message in `detail`. Only accepted requests consume
quota.

Retrying a turn whose answer has already been saved (same `conversation_id`,
`turn_id`, and `user_message` for the account) does not consume quota and is
still accepted when the quota is exhausted. Any request that needs to generate
an answer, including reusing the `turn_id` of an unsaved turn, consumes one
slot.

The backend uses `EVAL` to check and record a slot in a single atomic operation.
If Redis retries the command with the same request ID, a slot already recorded
in the window is still accepted and counted only once. If Redis errors while
checking the rate limit after authentication, the backend allows the request
through and logs a generic error.

The Redis key uses an account identifier derived via HMAC with `JWT_SECRET`.
Redis stores the backend-generated request ID and acceptance timestamp. The key
expires 10 minutes after the most recent newly recorded slot. If the key is
lost or `JWT_SECRET` changes, the next turn starts a new window.
