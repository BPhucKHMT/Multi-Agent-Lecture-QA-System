# db — Database & Redis Clients

`backend/app/db/` contains data-connection helpers for the backend.

---

## Structure

```txt
db/
├── session.py  # SQLAlchemy engine, SessionLocal, get_db dependency
└── redis.py    # Redis singleton clients + blacklist helper
```

---

## PostgreSQL

`session.py` creates the SQLAlchemy engine from:

```env
DATABASE_URL=...
```

FastAPI endpoints obtain a session via dependency injection:

```python
db: Session = Depends(get_db)
```

---

## Redis

`redis.py` provides two singleton clients:

| Helper | decode | Used for |
|---|---:|---|
| `get_redis()` | `decode_responses=True` | auth/rate-limit/string values |
| `get_redis_binary()` | `decode_responses=False` | binary semantic cache vectors |

Semantic cache does not use the text client because embeddings are stored as bytes.

---

## Notes

- Do not create new Redis/DB connections inside individual functions when an existing dependency or singleton is available.
- Close DB sessions after requests via `get_db` or `SessionLocal` in a `finally` block.
- PostgreSQL stores chat history. Redis supports token revocation, [chat rate limiting](../api/README.md#chat-rate-limit), and [semantic caching](../core/cache/README.md#lifecycle-and-redis-permissions).
