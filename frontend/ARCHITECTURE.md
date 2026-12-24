# 🏗️ Frontend Architecture - RAG QABot

This document details the architectural decisions, data flow, and how the Frontend interacts with the Multi-Agent Backend system.

---

## 1. Data Flow (State Management Flow)

The project manages conversation state with React Context and hooks inside `ConversationStoreProvider`.

### Interaction diagram:
```mermaid
graph TD
    UI[React Components] -->|sendPrompt| Store[Conversation Store]
    Store -->|Call API| Backend[FastAPI Backend]
    Backend -->|SSE| Parser[Stream Parser]
    Parser --> Store
    Store -->|Update Messages| UI
    Store -->|Optimistic UI| UI
```

### Notable Store Features:
- **Chat stream rendering**: The store batches incoming SSE tokens in arrival order and updates the response at most once per frame via `requestAnimationFrame`. The UI stays in a waiting state through chunks that contain only whitespace or invisible characters. Once visible content arrives, the streaming indicator appears beside the chatbot name.
- **Completion**: Upon receiving the final result from the SSE reader, the store cancels any pending frame update and renders the full content from `metadata.response.text`. It also cancels pending updates when the stream is aborted or ends with an error.
- **Optimistic UI**: Displays the user's message immediately before the server responds.
- **Retry**: When the chat stream is interrupted, the store removes the temporary message pair and keeps the original payload so it can be resent when the user selects **Retry**.
- **History**: When initializing the workspace, the store loads the history of the most recently active conversation, if any. When switching conversations, the store cancels the active stream and ignores stale history or stream responses from previous requests. If loading history fails, the user must retry loading or start a new conversation before sending a question.

---

## 2. Multi-Agent System Interaction

The frontend is designed to support workflows across multiple specialized agents:

- **Supervisor Routing**: Turns requiring a new answer go through the Supervisor Agent following the [chat processing flow](../backend/app/services/README.md#chat-service). The frontend displays `streamingStatus` as processing statuses arrive.
- **Context Injection**:
    - **Summary Hub** displays the summary result or error for the selected video. When the user selects **Discuss in Chatspace** with a successfully generated summary, **Chatspace** appends that summary to the message history.
    - This ensures the Supervisor Agent has the video context without requiring the user to repeat it.

---

## 3. Key UI Patterns

### 🧩 Markdown Renderer
The most complex component in the system, responsible for rendering LLM output:
- **Code blocks**: Provides syntax highlighting and copies the code snapshot present when clicked. Copy feedback is cleared when the displayed code changes.
- **Math formulas**: Uses KaTeX to render equations. While streaming, inline formatting follows the Markdown parse result of the content received so far. An incomplete trailing math block may temporarily appear as source until its closing boundary is determined or the final response arrives.
- **Table Support**: Supports Markdown tables (GFM).
- **Images**: Markdown images are never loaded; only their alt text is shown (`Image` when there is none).

### 🔍 Citation System
When the Tutor Agent returns a RAG result, the payload includes `citations` (reference sources).
- The frontend extracts and displays the corresponding video/timestamp list.
- Users can click an entry to jump directly to the lecture video at that timestamp.

### ⚡ Performance Optimization (Gateway Page)
- **Framer Motion Spring**: Uses spring physics for card scaling to avoid lag when moving the pointer rapidly between workspace cards.
- **React.memo**: Applied to lecture and workspace cards to reduce unnecessary re-renders.

---

## 4. API Communication

All API calls are centralized under `src/lib/api/`:
- **Base Client**: Configures Fetch API with default headers.
- **Streaming Parser**: Reads [SSE frames](../backend/README.md#chat-streaming-contract) and forwards final metadata to the store only when the chat turn finishes cleanly.

---

## 5. Design System

- **Colors**: A clean Slate/Violet/Cyan palette suited for an educational workspace.
- **Typography**: Uses *Plus Jakarta Sans* for headings and UI elements to give the interface a modern look.
- **Micro-interactions**: Pulse animations during loading and slide-in transitions for new messages to keep the app feeling responsive.
