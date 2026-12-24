# rag_core — LangGraph Multi-Agent Workflow

`src/rag_core/` is the AI orchestration core of the system. It defines the LangGraph graph, supervisor routing, shared state, specialized agents, and helper tools.

---

## Role

```txt
backend chat service
  ↓
workflow.astream_events(initial_state)
  ↓
Supervisor
  ↓
Specialized agent
  ↓
Final response JSON
```

The backend consumes stream events from the graph to send status, token, and context frames to the frontend.

---

## Shared RAG Resources

Tutor, Quiz, and Coding call `await resource_manager.acquire_resource(...)` with their corresponding getter. Ready resources are returned immediately. Concurrent requests waiting for the same resource share a single initialization run on a dedicated worker. Coding also runs retrieval and reranking on a worker thread.

The worker checks whether any request is still waiting after acquiring the initialization lock. When the last waiter cancels or during backend shutdown, an initialization that has not started is skipped. A builder that has already started may finish. See [initialization lifecycle tests](../../tests/api/test_server_startup.py).

---

## Structure

```txt
rag_core/
├── lang_graph_rag.py      # Main graph + supervisor node + routing
├── state.py               # State schema used in the graph
├── resource_manager.py    # Prewarm/cache heavy resources
├── offline_rag.py         # Tutor retrieval and answer generation
├── agents/
│   ├── tutor.py           # Lecture knowledge RAG agent
│   ├── coding.py          # Code generation and explanation agent
│   ├── math.py            # Step-by-step math solving agent
│   ├── quiz.py            # Quiz generation agent
│   └── direct.py          # Direct response agent
└── tools/
    └── sandbox.py         # Gate denying Python code execution
```

---

## Agent Routing

The Supervisor selects an agent based on intent:

| Agent | When used |
|---|---|
| `Tutor` | Lecture knowledge questions requiring RAG/citations |
| `Coding` | Code, debugging, and algorithm questions |
| `Math` | Formula, algebra, calculus, and probability problems |
| `Quiz` | Requests to generate practice questions or quizzes |
| `Direct` | Greetings and general questions without retrieval |

The Supervisor selects the route via Jev and falls back to Luna on Jev failure; Direct answers the latest human message when the tool passes no query.

---

## Response Contract

Agents should return a dict shaped like:

```python
{
    "text": "Markdown content",
    "video_url": [],
    "type": "rag" | "direct" | "coding" | "math" | "quiz"
}
```

Complete responses must contain displayable content and equal-length source arrays. For `rag` responses, non-empty source URLs must be absolute HTTP(S) URLs. The Math agent must return valid `math_data` containing the goal, steps, and verification status. Math results missing valid structure are treated as chat turn errors. The Quiz agent must return valid `quizzes`. See [Quiz rules](agents/README.md#quiz) and [backend service flow](../../backend/app/services/README.md#chat-service).

---

## Notes When Editing

- `state.py` affects the entire graph; edit with care.
- Avoid large prompt rewrites in `agents/` when making small fixes.
- When adding a new agent, update `lang_graph_rag.py`, routing, and docs.
- Python execution is disabled, so Math solutions and Coding replies that contain code are marked as unverified.
