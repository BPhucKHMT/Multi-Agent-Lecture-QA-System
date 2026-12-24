# tools — Agent Tools

`src/rag_core/tools/` contains tools that agents can invoke inside the workflow.

---

## Structure

```txt
tools/
└── sandbox.py  # Denies execution of model-generated Python code
```

---

Coding uses `execute_python_code`. The function refuses execution because the service does not provide an isolated sandbox yet. Coding returns Python code along with an unverified notice. Math does not run code and returns the solution along with verification status `warning`.
