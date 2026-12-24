# Frontend — React Web Interface

`frontend/` is the web interface for PUQ Q&A, built with React + Vite + TypeScript + Tailwind CSS. It calls the FastAPI backend for authentication, streaming AI chat, conversation history, and Summary Hub access.

---

## Directory Structure

```txt
frontend/
├── .dockerignore
├── ARCHITECTURE.md           # Detailed frontend architecture
├── Dockerfile
├── README.md
├── index.html
├── package.json              # React 18 + Vite 7 + TypeScript + Tailwind
├── package-lock.json
├── postcss.config.js
├── tailwind.config.js
├── tsconfig.json
├── tsconfig.app.json
├── tsconfig.node.json
├── vite.config.ts
├── dist/                     # Production build output
│   ├── index.html
│   └── assets/
├── src/
│   ├── main.tsx              # React entry point
│   ├── vite-env.d.ts
│   ├── README.md
│   ├── app/
│   │   ├── App.tsx           # Root app component
│   │   ├── providers.tsx     # React Context provider
│   │   ├── router.tsx        # React Router routes
│   │   └── layouts/
│   │       └── AuthLayout.tsx # Layout for sign in and registration
│   ├── components/
│   │   ├── README.md
│   │   ├── chat/
│   │   │   ├── AnswerFeedbackControls.tsx      # Helpful / not helpful buttons
│   │   │   ├── AnswerFeedbackControls.test.tsx # Feedback control tests
│   │   │   ├── ChatInput.tsx        # Prompt submission input
│   │   │   ├── CitationList.tsx     # Displays citation/video timestamps
│   │   │   ├── MarkdownRenderer.tsx # Renders Markdown + code + math
│   │   │   ├── MathComponent.tsx    # Renders LaTeX (KaTeX)
│   │   │   ├── MessageList.tsx      # Message list
│   │   │   ├── MessageList.test.tsx # MessageList tests
│   │   │   └── QuizComponent.tsx    # Quiz UI renderer
│   │   └── sidebar/
│   │       └── ConversationSidebar.tsx # Chat history sidebar
│   ├── lib/
│   │   ├── README.md
│   │   ├── api/
│   │   │   ├── client.ts            # Base fetch API client
│   │   │   ├── client.test.ts       # Client tests
│   │   │   ├── chat.ts              # Chat streaming API (SSE)
│   │   │   ├── chat.test.ts         # Chat API tests
│   │   │   └── videos.ts            # Videos API
│   │   └── utils/
│   │       ├── citation.ts          # Citation formatting
│   │       ├── citation.test.ts     # Citation tests
│   │       ├── markdown.ts          # Markdown helpers for study notes export
│   │       ├── studyNotes.ts        # Builds and downloads study notes
│   │       ├── studyNotes.test.ts   # Study notes export tests
│   │       ├── timestamp.ts         # Timestamp formatting
│   │       └── timestamp.test.ts    # Timestamp tests
│   ├── pages/
│   │   ├── README.md
│   │   ├── GatewayPage.tsx      # Entry: login/register/workspace selector
│   │   ├── LoginPage.tsx        # Sign in page
│   │   ├── RegisterPage.tsx     # Registration page
│   │   └── WorkspacePage.tsx    # Main workspace (Chatspace + Summary Hub)
│   ├── store/
│   │   ├── README.md
│   │   ├── conversationStore.ts    # React Context store for chat state
│   │   └── conversationStore.test.tsx
│   ├── styles/
│   │   └── globals.css         # Global CSS + Tailwind entry
│   └── types/
│       ├── README.md
│       ├── api.ts              # API response types
│       ├── app.ts              # App-level types
│       └── rag.ts              # RAG-specific types
└── ui2figma/                   # UI-to-Figma export tool (separate)
    ├── __init__.py
    ├── README.md
    ├── docs/
    │   └── plans/
    │       └── 2026-04-18-text-to-ui-figma-implementation.md
    │   └── specs/
    │       └── 2026-04-18-text-to-ui-figma-design.md
    ├── figma_mapper.py
    ├── mcp_client.py
    ├── mcp_executor.py
    ├── orchestrator.py
    ├── review_gate.py
    ├── run_text_to_ui.py
    ├── spec_models.py
    ├── spec_parser.py
    └── tests/
        ├── test_cli_runner.py
        ├── test_figma_mapper.py
        ├── test_mcp_client.py
        ├── test_orchestrator.py
        ├── test_review_gate.py
        └── test_spec_parser.py
```

---

## Tech Stack

- React 18 + TypeScript 5.6 + Vite 7
- Tailwind CSS 3.4 + PostCSS
- React Router 7
- Framer Motion 12 (animations)
- react-markdown + remark-gfm + remark-math + rehype-katex (Markdown + LaTeX)
- react-syntax-highlighter (code highlighting)
- KaTeX 0.16 (LaTeX math rendering)
- Lucide React (icons)
- React Context + hooks (state management)
- Vitest (with happy-dom for DOM tests)

---

## Scripts

```powershell
npm --prefix frontend install    # Install dependencies
npm --prefix frontend run dev    # Start Vite dev server (port 5173)
npm --prefix frontend run build  # Type-check + production build
npm --prefix frontend run preview # Preview local build
npm --prefix frontend run test   # Run Vitest
```

---

## Main UI Flow

```txt
Login/Register
↓
Gateway Selector
├─ Chatspace
│   ↓
│   POST /api/v1/chat/stream (SSE)
│   ↓
│   Render response
│
└─ Summary Hub
    ↓
    Video list + summary + jump to chat
```

See [frontend architecture](ARCHITECTURE.md#1-data-flow-state-management-flow) for how chat streaming is rendered.

---

## API Integration

The frontend calls the backend via `src/lib/api/`:

| Module | Endpoints |
|---|---|
| `client.ts` | Base fetch wrapper, auth token injection |
| `chat.ts` | Stream chat (SSE), history, list and delete sessions, save and remove answer ratings |
| `videos.ts` | Video list and metadata |

See the [chat API contract](../backend/README.md#chat-streaming-contract) for the SSE format and history structure.

---

## Conventions

- Write UI text in English.
- Keep components small and single-purpose.
- Place API calls in `src/lib/api/`, not directly inside large components.
- Place shared API types in `src/types/`.
- When updating chat streaming, verify handling of `status`, `token`, `context`, `metadata`, `error`, and `[DONE]`.
