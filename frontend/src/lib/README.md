# lib — API Clients & Utilities

`frontend/src/lib/` contains non-UI logic: API clients, parsers, formatters, and shared helpers.

---

## Structure

```txt
lib/
├── api/    # Backend API functions
└── utils/  # Formatting/parsing/citation helpers
```

---

## API Layer

The API layer is the only place that should know backend endpoint details:

```txt
React page/component
  ↓
lib/api function
  ↓
fetch/EventSource/stream parser
  ↓
FastAPI backend
```

The parser in `chat.ts` handles [chat API SSE frames](../../../backend/README.md#chat-streaming-contract).

### Session Token Refresh

`client.ts` provides a shared `authenticatedFetch` used by JSON API calls and `streamChat`.
On HTTP 401, the client sends `POST /api/v1/auth/refresh` with
`{ "refresh_token": "..." }`, persists both the new `access_token` and `refresh_token`
in localStorage, and retries the original request at most once. Concurrent requests on the
same page share a single in-flight refresh; late 401s reuse the already rotated token
instead of refreshing again. Login, register, and refresh endpoints are never retried automatically.

If the refresh token is missing, the refresh endpoint rejects the session with HTTP 401/403,
or returns invalid token data, the client clears the tokens and dispatches `auth:expired`.
Network errors, timeouts/aborts, and server errors during refresh are returned to the caller while
keeping the existing token pair so users are not logged out by transient failures.
`ConversationStoreProvider` calls the existing `logout` handler to clear conversation and request
state, then redirects to `/login`. An in-flight refresh result never restores tokens if the
session has already been logged out or changed.

---

## Conventions

- Avoid hardcoding endpoint logic in components when it can live in `lib/api`.
- Keep data processing helpers pure and easy to test. Separate browser download actions from content generation.
- When the backend schema changes, update `src/types/` as well.
