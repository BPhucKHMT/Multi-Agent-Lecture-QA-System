# models — SQLAlchemy Models

`backend/app/models/` contains ORM models for PostgreSQL.

---

## Role

Models define the backend's core database tables:

- user accounts;
- auth/session metadata if any;
- chat history;
- answer ratings;
- JSON metadata for AI responses.

---

## Key Models

```txt
User
  ↓ 1-n
ChatHistory
  ↓ 1-n
AnswerFeedback
```

`ChatHistory` stores both roles:

```txt
role = "user"      -> question
role = "assistant" -> response
```

The [add chat turn ID](../../alembic/versions/c762d4742a3e_add_chat_turn_id.py)
migration allows legacy rows to leave `turn_id` empty and ensures each role
has at most one row per turn within a user's conversation.
`trace_id` links an assistant row to its Langfuse trace and is empty when there is none.

`AnswerFeedback` stores at most one rating per user and assistant message. See
[answer feedback](../../README.md#answer-feedback) for its behavior.

See [chat flow](../services/README.md#chat-service) for how question-answer pairs are saved.

---

## Principles

- Production schema changes should go through Alembic migrations.
- Never store plaintext secrets.
- JSON metadata should contain only necessary response, citation, and cache information.
