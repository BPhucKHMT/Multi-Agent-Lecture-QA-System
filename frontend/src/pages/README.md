# pages — Route-Level Screens

`frontend/src/pages/` contains route-level screens for the application.

---

## Role

Pages are responsible for:

- screen-level layout;
- invoking store/API workflows;
- wiring components together;
- handling page-level loading and error states.

---

## Typical Page Flow

```txt
Route
  ↓
Page component
  ↓
Fetch/init data
  ↓
Render layout + components
  ↓
User interaction
  ↓
Store/API update
```

---

## Conventions

- Keep pages focused; extract smaller UI pieces into `components/`.
- Avoid duplicating API logic across pages; place it in `lib/api` or the store.
- Write page text, empty states, and error states in English.
