# cache — Redis Semantic Cache

`backend/app/core/cache/` contains backend caching logic, currently focused on the Redis Stack semantic cache used for chat responses.

---

## Goals

- Reuse answers for identical or similar questions within the same chat context.
- Reduce LangGraph/RAG/LLM invocations.
- Do not replace PostgreSQL chat history.

---

## Structure

```txt
cache/
├── semantic.py       # Exact hash + vector search + guard/filter
└── shared_answer.py  # Shared first-turn cache keyed by corpus revision
```

---

## Redis Data Model

```txt
semantic_cache:v2:item:{scope}:{sha256(normalized_question)} -> HASH with TTL
idx:semantic_cache:v2 -> RediSearch vector index
```

The scope is the SHA-256 hash of the authenticated user ID, conversation ID,
and the list of preceding messages in the exact order passed to the workflow,
including each message's role and content. The hash stores the question, full
answer, and binary float32 vector. See [the hash read/write code](semantic.py)
for exact fields.

Exact lookup reads the same hash indexed for KNN. Both share the
`SEMANTIC_CACHE_TTL_SECONDS` expiry, measured from the most recent write.

---

## Shared Answer Cache

`SHARED_ANSWER_CACHE_ENABLED` (default `false`; Docker Compose sets `true`) lets
all users share answers for first-turn, history-free questions. The key
`shared_answer:v1:{sha256([revision, normalized_question])}` has a 24-hour TTL.
`revision` is taken from the chunk files loaded by the API process when building
the retriever, so if files change on disk before the API reloads, no answer is
written under the new revision. Only tutor RAG answers with lecture sources that
pass the quality filter are written. This cache is checked before the semantic
cache; see [the implementation](shared_answer.py).

---

## Lookup Flow

```txt
Authenticated question + scope
  ↓
Check cache eligibility, build exact key
  ├─ Exact hit: use immediately
  └─ Exact miss:
      ↓
    KNN vector search top-k within the same scope
      ↓
    For each candidate:
      - similarity threshold
      - intent guard
      - quality/cache scope
      - keyword overlap if below strong threshold
      ↓
    Hit or miss
```

On a miss, the backend invokes the workflow. A chat turn only writes to the
cache when a lookup vector exists and the answer passes the quality filter.
See [chat flow](../../services/README.md#chat-service) for PostgreSQL persistence
and SSE emission order.

---

## Why a Binary Redis Client?

Embeddings are written to Redis as bytes. If a client with
`decode_responses=True` is used, redis-py may try to decode the binary vector as
text and fail.

Semantic cache must use:

```python
redis.from_url(settings.REDIS_URL, decode_responses=False)
```

---

## Lifecycle and Redis Permissions

After Redis data loss, the cache is rebuilt from eligible chat turns. Lookups
ignore legacy shared cache entries outside the v2 namespace and index.
PostgreSQL history is not used to warm the cache at startup.

When using a restricted Redis Stack account, grant `HGETALL` for exact lookups,
`FT.INFO`, `FT.CREATE`, and `FT.SEARCH` for the v2 index, and `EVAL`, `HSET`,
and `EXPIRE` to write the hash with TTL in a single script. When the cache is
unavailable, chat continues through the workflow.

## Testing Expiry and Cache Write Permissions

Run `python -m pytest -q tests/api/test_private_chat_cache.py -k share_expiry`
to verify both lookup paths before and after cache expiry. Lua tests run
locally. Set `TEST_REDIS_URL` to a dedicated test Redis Stack instance to run
the additional integration tests.

Run `python -m pytest -q tests/api/test_private_chat_cache.py -k 'maxmemory or without_hget'`
to check memory limits and cache write permissions. Set `TEST_REDIS_SERVER` to
the path of a `redis-server` 6.2 executable to run the integration tests
against a dedicated Redis process over a Unix socket.
