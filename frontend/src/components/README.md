# components — UI Building Blocks

`frontend/src/components/` contains reusable UI components for Chatspace, Sidebar, and Markdown rendering.

---

## Role

Components should focus on presentation and small interactions. API calls and complex data processing belong in `lib/`, `store/`, or page containers.

---

## Common Component Groups

```txt
components/
├── chat/      # Message list, input, markdown/code/math rendering
└── sidebar/   # Conversation/session navigation
```

---

## Conventions

- Keep props clear and avoid overloading components with multiple responsibilities.
- Write display text in English.
- When rendering Markdown/LaTeX/code, verify both desktop and mobile layouts.
- Chat stream components must handle loading, error, and complete states.
