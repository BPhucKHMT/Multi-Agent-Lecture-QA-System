# schemas — Pydantic Contracts

`backend/app/schemas/` contains Pydantic schemas used to validate backend requests and responses.

`api.py` is the single contract source for auth, chat, video, and summary requests and responses.

---

## Role

Schemas separate:

```txt
HTTP request/response contract
from
SQLAlchemy database models
```

This avoids exposing sensitive DB fields to the frontend.

---

## When to Add a Schema

- Adding a new endpoint.
- A response needs a well-defined shape for the frontend.
- A request body needs validation.
- Avoiding returning ORM models directly.

---

## Principles

- Never include password hashes or secrets in response schemas.
- Name fields clearly and keep them compatible with frontend types.
- When a schema changes, check `frontend/src/types/` and the API client.
