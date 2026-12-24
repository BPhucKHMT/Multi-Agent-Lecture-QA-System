# generation — LLM Factory

`src/generation/` contains LLM client initialization logic used by agents.

---

## Role

This module centralizes model/API key configuration so agents do not instantiate scattered clients.

```txt
Agent
  ↓
generation/llm_model.py
  ↓
ChatOpenAI / configured LLM
```

---

## Structure

```txt
generation/
└── llm_model.py  # Chat model initialization helpers
```

---

## Related Environment Variables

| Variable | Purpose |
|---|---|
| `myAPIKey` | OpenAI API key |
| `OPENAI_MODEL` | Default chat model (`gpt-6-luna`) |
| `OPENAI_SUPERVISOR_MODEL` | Fallback model when Experiential Jev fails (`gpt-6-luna`) |
| `OPENAI_PROXY` | Optional proxy for all `ChatOpenAI` traffic; takes precedence over `HTTP_PROXY`, `HTTPS_PROXY`, and `NO_PROXY`. New `ChatOpenAI` clients must use `openai_proxy_kwargs()` to keep that precedence |
| `EXPERIENTIAL_API_KEY` | Server-side Experiential Labs API key (`xpl_...`) |

---

## Notes

- The Supervisor sends the route and typed quiz fields to `POST https://api.experientiallabs.ai/v1/systemone` using model `jev-latest`.
- The request preserves conversation content; question count, difficulty, language, question type, option count, and hidden answer/explanation flags are evaluated in the same turn. Hidden flags use type `noul`.
- Quiz supports multiple choice (default 4 options A–D), true/false, and short answer. User-specified option counts are preserved; outputs are validated for the exact option count.
- If credentials are missing, the API/route errors, or the output is invalid, the Supervisor falls back to GPT-6 Luna via `ChatOpenAI`.
- Never log API keys.
