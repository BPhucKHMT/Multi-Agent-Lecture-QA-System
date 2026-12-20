# types — TypeScript Contracts

`frontend/src/types/` holds shared types and interfaces used across the React app.

---

## Role

Types keep contracts synchronized between the frontend and backend:

- user/auth responses;
- chat messages and sessions;
- SSE stream events;
- video metadata;
- RAG responses and citations.

---

## When to update types

- Backend response schema changes.
- New fields are added to chat metadata.
- New pages or APIs need explicit contracts.
- Message or session state is refactored.

---

## Conventions

- Use clear domain names: `ChatRequest`, `RagResponse`, `VideoItem`.
- Avoid `any` when the shape can be described.
- Mark fields optional with `?` when the backend does not always return them.
