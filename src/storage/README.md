# storage — Vector Store Management

`src/storage/` contains the wrapper that manages the vector database for RAG.

---

## Role

This module connects to and operates on the persistent ChromaDB store located in `artifacts/database_semantic/`.

```txt
Data pipeline
  ↓
Create chunks + embeddings
  ↓
storage/vectorstore.py
  ↓
ChromaDB persistent directory
  ↓
Runtime retrieval
```

---

## Structure

```txt
storage/
└── vectorstore.py  # ChromaDB wrapper/helper
```

---

## Notes

- Do not hardcode paths when an environment variable such as `PUQ_VECTOR_DB_DIR` is available.
- If the embedding model or dimension changes, rebuild the vector DB.
- Retrieval quality depends on ChromaDB data and chunk metadata.
