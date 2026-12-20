# store — Client State

`frontend/src/store/` holds state shared across multiple pages and components, especially conversation state.

---

## Role

The store manages:

- the current session/conversation;
- the message list;
- loading/streaming status;
- chat session history;
- data shared between the sidebar and chat workspace.

---

## When to use the store

Use the store when state:

- needs to be read or updated by multiple components;
- must persist across component or page transitions;
- is more than local UI state for a single component.

Do not put everything in the store. Local state such as toggling a small modal can stay in component `useState`.

---

## Conventions

- Name actions after domain operations.
- Avoid calling APIs directly in many places when the store already manages the flow.
- When message or session shapes change, update `src/types/`.
