# frontend/src — Application Source

`frontend/src/` contains the main source code for the React app.

---

## Structure

```txt
src/
├── app/          # Root app, routes, providers
├── components/   # UI components
├── lib/          # API clients + utilities
├── pages/        # Page-level screens
├── store/        # Client state management
├── styles/       # Global CSS/Tailwind
├── types/        # TypeScript contracts
└── main.tsx      # Entry point
```

---

## Main Render Flow

```txt
main.tsx
  ↓
App providers/routes
  ↓
Page
  ↓
Components
  ↓
API client in lib/api
  ↓
FastAPI backend
```

---

## Conventions

- Pages handle screen-level layout.
- Components handle small, reusable UI pieces.
- API calls live in `lib/api`.
- Shared types live in `types`.
- Store holds state shared across multiple components or pages.
