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
Specialized agent or agent team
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
├── team/                  # Agent team: planner, parallel specialists, synthesizer, call limits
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

### Agent team

In the same request, Jev also answers `effort`: `single` or `team`. When `AGENT_TEAM_ENABLED=true`, `effort` is `team`, and the route is not Direct, the question goes to `team/graph.py` instead of one agent:

1. **Planner**: one model call splits the question into 1–3 standalone tasks. An unusable plan becomes one task for the agent the Supervisor chose.
2. **Specialists**: the existing Tutor, Math, Coding, and Quiz agents run in parallel, each with a 60-second limit. At most one Coding and one Quiz task run per question.
3. **Synthesizer**: one model call combines the results. Only its tokens are streamed. Lecture passages from all Tutor tasks are merged and renumbered; citation metadata comes from those passages, not from model output. The not-verified notices for Math and Coding results are appended by code, and a quiz's Markdown is returned as `quiz_text` for the downloaded notes.

If some specialists fail, the answer names the missing parts, sets `incomplete`, and is not cached. If all fail, the chat turn fails. A Luna fallback in the Supervisor always uses the single-agent path.

A team question stops before it makes more than 12 model calls, counting the Jev request (`MAX_MODEL_CALLS` in `team/limits.py`). HTTP retries inside the SDK are not counted. Single-agent turns have no such limit.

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

Complete responses must contain displayable content and equal-length source arrays. For `rag` responses, non-empty source URLs must be absolute HTTP(S) URLs. The Math agent must return valid `math_data` containing the goal, steps, and verification status. Math results missing valid structure are treated as chat turn errors. The Quiz agent must return valid `quizzes`. A `rag` response from the agent team may also carry `quizzes`, shown under the text. See [Quiz rules](agents/README.md#quiz) and [backend service flow](../../backend/app/services/README.md#chat-service).

---

## Notes When Editing

- `state.py` affects the entire graph; edit with care.
- Avoid large prompt rewrites in `agents/` when making small fixes.
- When adding a new agent, update `lang_graph_rag.py`, routing, and docs.
- Python execution is disabled, so Math solutions and Coding replies that contain code are marked as unverified.
