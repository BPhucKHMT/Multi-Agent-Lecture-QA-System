# retrieval — Hybrid Search, BM25, Reranker, Text Splitters

`src/retrieval/` contains the entire RAG retrieval pipeline: hybrid search (dense vector + BM25 keyword), CrossEncoder reranking, and text chunking strategies.

---

## Structure

```txt
retrieval/
├── __init__.py
├── hybrid_search.py   # Combines vector search + BM25 keyword search
├── keyword_search.py  # Standalone BM25 keyword search
├── reranking.py       # CrossEncoder reranking
└── text_splitters/
    ├── __init__.py
    ├── chunker.py     # Text chunking strategies
    └── README.md      # Chunking details
```

---

## Hybrid Search

`hybrid_search.py` combines two retrieval paths:

1. **Dense (vector)**: ChromaDB similarity search using the embedding model
2. **Sparse (keyword)**: BM25 over `page_content + OCR text`

Fusion: weighted sum, default `weights=[0.5, 0.5]`.

```python
from src.retrieval.hybrid_search import HybridSearch

hs = HybridSearch(
    chroma_collection=collection,
    bm25_index=bm25_index,
    weights=[0.5, 0.5],
)
results = hs.search(query, top_k=40)
```

---

## Keyword Search (BM25)

`keyword_search.py` wraps BM25Lucene/BM25Okapi. It uses enriched text (`page_content + OCR`) as the document body.

---

## Reranking

`reranking.py` wraps the CrossEncoder model (Jina reranker v2). Input: top-K candidates from hybrid search -> output: ranked top-N.

```python
from src.retrieval.reranking import Reranker

reranker = Reranker(model_name="jina-reranker-v2-base-multilingual")
ranked = reranker.rerank(query, candidates, top_n=10)
```

---

## Text Splitters

See details in [text_splitters/README.md](text_splitters/README.md).

Strategies:

| Strategy | Description |
|---|---|
| `recursive` | Recursive character splitting, default |
| `timestamp_90_30` | Chunk by transcript timestamp: 90s window, 30s overlap |
| `timestamp_150_50_raw` | 150s window, 50s overlap, raw transcript |
| `semantic` | LLM-based semantic chunking |
| `parent_child_180s_45s` | 180s parent + 45s child; retrieval uses child, evaluation uses parent |

---

## Connection to Experiments

Retrieval configs in `experiments/configs/embedding/` and `experiments/configs/index/` define:
- Chunking strategy
- Embedding model
- Hybrid weights
- Reranker model

Run benchmark: `python experiments/scripts/benchmark_end_to_end_retrieval.py`

Results: `experiments/docs/evaluation/end_to_end_retrieval.md`
