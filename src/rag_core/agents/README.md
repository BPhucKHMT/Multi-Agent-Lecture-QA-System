# agents — Specialized AI Workers

`src/rag_core/agents/` contains specialized agents invoked by the Supervisor in the LangGraph workflow.

---

## Key Agents

| File | Role |
|---|---|
| `tutor.py` | Answers lecture knowledge questions with RAG/context/citations |
| `coding.py` | Programming help, returning code with unverified status or a prose explanation |
| `coding_retrieval.py` | Dedicated retrieval support for coding when needed |
| `math.py` | Presents step-by-step math solutions and unverified status |
| `quiz.py` | Generates quizzes/practice questions from lecture content |
| `direct.py` | Handles greetings or general questions |

---

## Graph/Backend Contract

See the [graph response contract](../README.md#response-contract).

### Quiz

Preserve exact option and answer strings for scoring. When generating quizzes,
prefer exact matching between the answer key and an option before falling back
to supported label formats. Validate visible content for the question, options,
and answer when present. Optional video titles or explanations are set to an
empty string if the validator finds no visible content. The UI uses a default
label for video links and hides empty explanations. See the
[Quiz validator](quiz.py) for URL and timestamp constraints.

---

## Notes

- Prompts are already tuned; avoid large rewrites for small bug fixes.
- Coding uses the gate denying Python code execution; Math does not generate or run code.
- When adding new response fields, update frontend types and renderers as needed.
