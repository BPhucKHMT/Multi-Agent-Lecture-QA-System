# experiments — Benchmark & Evaluation

`experiments/` contains the benchmark, evaluation, and fine-tuning pipeline for the PUQ Q&A retrieval stack. The goal is to select the optimal chunking + embedding + reranker configuration for lecture QA.

> **Note on historical corpus and run data:** `experiments/data/` and `experiments/runs/` retain the original Vietnamese CS431 (and related UIT course) lecture transcripts, ground-truth questions, and historical benchmark outputs for reproducibility.

---

## Directory Structure

```txt
experiments/
├── __init__.py
├── configs/
│   ├── embedding/
│   │   ├── benchmark.yaml
│   │   ├── parent_child_180s_45s_bge_m3_child.yaml
│   │   ├── parent_child_180s_45s_bge_m3_child_hybrid.yaml
│   │   ├── parent_child_180s_45s_bge_m3_finetuned_v3_child_hybrid.yaml
│   │   ├── parent_child_180s_45s_halong_embedding_child.yaml
│   │   ├── parent_child_180s_45s_halong_embedding_child_hybrid.yaml
│   │   ├── recursive/
│   │   │   ├── bge_m3_test_top10.yaml
│   │   │   ├── bge_m3_test_top100.yaml
│   │   │   ├── bkai_vietnamese_bi_encoder_test_top100.yaml
│   │   │   ├── dangvantuan_vietnamese_embedding_test_top100.yaml
│   │   │   ├── multilingual_e5_large_test_top100.yaml
│   │   │   ├── production_mmr.yaml
│   │   │   ├── scenario1_raw_similarity.yaml
│   │   │   ├── scenario2_mmr.yaml
│   │   │   ├── recursive_bge_m3.yaml
│   │   │   ├── recursive_bge_m3_finetuned.yaml
│   │   │   ├── recursive_bge_m3_finetuned_v2.yaml
│   │   │   ├── recursive_bge_m3_finetuned_v2_hybrid.yaml
│   │   │   ├── recursive_bge_m3_finetuned_v3.yaml
│   │   │   ├── recursive_bge_m3_finetuned_v3_hybrid.yaml
│   │   │   ├── recursive_bge_m3_hybrid.yaml
│   │   │   ├── recursive_halong_embedding.yaml
│   │   │   ├── recursive_halong_embedding_hybrid.yaml
│   │   │   ├── recursive_multilingual_e5_large.yaml
│   │   │   └── recursive_multilingual_e5_large_hybrid.yaml
│   │   ├── recursive_bge_m3_hybrid.yaml
│   │   ├── recursive_bge_m3_finetuned_v2_hybrid.yaml
│   │   ├── recursive_bge_m3_finetuned_v3_hybrid.yaml
│   │   ├── recursive_halong_embedding_hybrid.yaml
│   │   ├── recursive_multilingual_e5_large_hybrid.yaml
│   │   ├── timestamp_90_30_bge_m3_hybrid.yaml
│   │   ├── timestamp_90_30_halong_embedding_hybrid.yaml
│   │   ├── timestamp_90_30_bge_m3.yaml
│   │   ├── timestamp_90_30_halong_embedding.yaml
│   │   ├── timestamp_150_50_bge_m3_ft_v3.yaml
│   │   └── timestamp_150_50_bge_m3_ft_v3_hybrid.yaml
│   └── index/
│       ├── parent_child_180s_45s_bge_m3_child.yaml
│       ├── parent_child_180s_45s_halong_embedding_child.yaml
│       ├── recursive_bge_m3.yaml
│       ├── recursive_halong_embedding.yaml
│       ├── timestamp_90_30_bge_m3.yaml
│       ├── timestamp_90_30_halong_embedding.yaml
│       └── timestamp_150_50_bge_m3_ft_v3.yaml
├── docs/
│   ├── data/
│   │   └── groundtruth.md          # Guide for building the ground-truth dataset (350 questions)
│   └── evaluation/
│       ├── end_to_end_retrieval.md # 22-config retrieval benchmark (MAIN)
│       ├── embedding.md            # Comparison of 7 embedding models
│       ├── reranker.md             # Comparison of 6 reranker models
│       ├── qa_metrics.md           # QA quality: BERTScore + RAGAS
│       └── bge_m3_loss_curve.png   # Training loss curve
├── indexes/                        # Built ChromaDB indexes (gitignored)
├── runs/
│   ├── e2e_reranked/               # End-to-end retrieval + rerank results
│   ├── e2e_retrieval/              # Retrieval-only results
│   ├── embedding/                  # Embedding benchmark outputs
│   ├── finetune/
│   │   ├── embedding/              # Fine-tuned embedding outputs
│   │   └── reranker/               # Fine-tuned reranker outputs
│   ├── hybrid/                     # Hybrid search benchmark outputs
│   ├── qa_metrics/                 # QA quality predictions (JSONL)
│   │   ├── qa_metrics_report.md
│   │   ├── C02_predictions.jsonl
│   │   ├── C19_predictions.jsonl
│   │   ├── C21_predictions.jsonl
│   │   └── C22_predictions.jsonl
│   └── reranker/                   # Reranker benchmark outputs
├── scripts/
│   ├── benchmark_embeddings.py          # Run embedding benchmark
│   ├── benchmark_end_to_end_retrieval.py # Run full E2E retrieval benchmark
│   ├── benchmark_hybrid_retrieval.py    # Run hybrid search benchmark
│   ├── benchmark_qa_metrics.py          # Run QA quality (BERTScore + RAGAS)
│   ├── benchmark_rerankers.py           # Run reranker benchmark
│   ├── build_index.py                   # Build ChromaDB index from config
│   ├── build_manifests.py               # Build chunk manifests
│   ├── embedding_factory.py             # Factory for embedding models
│   ├── finetune_embedding.py            # Fine-tune embedding model
│   ├── finetune_reranker.py             # Fine-tune reranker model
│   ├── generate_parent_child_chunks.py  # Generate parent-child chunks
│   ├── generate_qrels.py                # Generate qrels from ground truth
│   ├── generate_semantic_chunks.py      # Generate semantic chunks
│   ├── generate_synthetic_queries.py    # Generate synthetic queries for GT
│   ├── generate_timestamp_90_30_chunks.py # Generate timestamp 90_30 chunks
│   ├── prepare_chunk_strategy.py        # Prepare chunk strategy config
│   ├── normalize_groundtruth.py         # Normalize ground-truth JSONL
│   ├── train_splits.py                  # Train/test split for fine-tuning
│   ├── augment_queries.py               # Augment queries for fine-tuning
│   ├── audit_reranker_failures.py       # Audit reranker failures
│   ├── audit_synthetic_queries.py       # Audit synthetic query quality
│   ├── estimate_openai_embedding_cost.py # Estimate OpenAI embedding cost
│   ├── estimate_semantic_chunking_openai_cost.py # Estimate semantic chunking cost
│   ├── mine_hard_negatives.py           # Mine hard negatives for fine-tuning
│   └── create_semantic_qrels.py         # Create qrels for semantic chunks
├── src/
│   ├── __init__.py
│   ├── time_utils.py
│   ├── benchmark/
│   │   ├── embedding_benchmark.py  # Embedding benchmark runner
│   │   └── hybrid_retrieval.py     # Hybrid retrieval benchmark runner
│   ├── data/
│   │   ├── loaders.py              # Data loaders
│   │   └── ...
│   ├── evaluation/
│   │   ├── metrics.py              # Hit@K, Recall, MRR, NDCG
│   │   └── ...
│   ├── indexing/
│   │   └── ...                     # ChromaDB index builders
│   ├── qrels/
│   │   └── ...                     # Qrels processing
│   └── reranker/
│       └── ...                     # Reranker evaluation
├── tests/
│   ├── test_audit_reranker_failures.py
│   ├── test_chroma_index.py
│   ├── test_embedding_benchmark.py
│   ├── test_end_to_end_retrieval_metrics.py
│   ├── test_hybrid_retrieval.py
│   ├── test_loaders.py
│   ├── test_metrics.py
│   ├── test_parent_child_adapter.py
│   ├── test_parent_child_chunks.py
│   ├── test_parent_child_loader.py
│   ├── test_parent_child_qrels.py
│   ├── test_qa_metrics.py
│   ├── test_qrels_overlap.py
│   └── test_reranker_benchmark.py
└── scratch/                         # Quick throwaway experiments
```

---

## Installation

```powershell
pip install -r requirements.txt
pip install -r requirements.pipeline.txt   # if fine-tuning is needed
```

---

## Quick Benchmarks

### 1. Build ChromaDB index

```powershell
python experiments/scripts/build_index.py --config experiments/configs/index/<config>.yaml
```

Example:

```powershell
python experiments/scripts/build_index.py --config experiments/configs/index/timestamp_150_50_bge_m3_ft_v3.yaml
```

### 2. Run end-to-end retrieval benchmark

```powershell
python experiments/scripts/benchmark_end_to_end_retrieval.py
```

Output: `experiments/runs/e2e_reranked/<timestamp>/`

### 3. Run embedding benchmark

```powershell
python experiments/scripts/benchmark_embeddings.py --config experiments/configs/embedding/<config>.yaml
```

### 4. Run reranker benchmark

```powershell
python experiments/scripts/benchmark_rerankers.py
```

### 5. Run QA quality benchmark (BERTScore + RAGAS)

```powershell
python experiments/scripts/benchmark_qa_metrics.py
```

Output: `experiments/runs/qa_metrics/`

---

## Key Benchmark Results

### Winner: C21 — Hybrid + Timestamp 150_50 Raw + BGE-M3 FT v3 + Jina Reranker

| Metric | C21 | C02 (runner-up) |
|---|---:|---:|
| Hit@1 | 0.7067 | 0.6500 |
| Hit@5 | **0.9467** | 0.8967 |
| Recall@40 | 0.7758 | **0.7954** |
| MRR@10 | **0.8085** | 0.7471 |
| NDCG@10 | **0.6092** | 0.5205 |

Full 22-config details: [docs/evaluation/end_to_end_retrieval.md](docs/evaluation/end_to_end_retrieval.md)

---

## Ground-Truth Dataset

Create the 350-question ground-truth dataset for evaluation:

```powershell
# View guide
cat experiments/docs/data/groundtruth.md

# Generate synthetic queries
python experiments/scripts/generate_synthetic_queries.py --config <config>.yaml

# Normalize ground truth
python experiments/scripts/normalize_groundtruth.py --input <raw.jsonl> --output <normalized.jsonl>

# Generate qrels from ground truth
python experiments/scripts/generate_qrels.py --config <config>.yaml
```

---

## Fine-Tuning

### Fine-tune the embedding model (BGE-M3)

Pipeline: synthetic query generation -> hard negative mining -> train/val split -> contrastive fine-tuning.

**Step 1 — Generate synthetic queries**:

```powershell
python experiments/scripts/generate_synthetic_queries.py --workers 8
```

Output: `experiments/data/finetune/synthetic_queries.jsonl`

**Step 2 — Augment queries** (paraphrase):

```powershell
python experiments/scripts/augment_queries.py --workers 4
```

**Step 3 — Train/val split**:

```powershell
python experiments/scripts/train_splits.py
```

Output: `train_queries.jsonl` (25,194 samples) + `val_queries.jsonl` (1,338 samples)

**Step 4 — Mine hard negatives** (Agent 3: cosine similarity top-5):

```powershell
python experiments/scripts/mine_hard_negatives.py --batch-size 128
```

Output: `train_hard_negatives.jsonl` + `val_hard_negatives.jsonl`

**Step 5 — Fine-tune** (CLI args, no YAML config):

```powershell
python experiments/scripts/finetune_embedding.py `
  --model-name BAAI/bge-m3 `
  --epochs 3 `
  --batch-size 64 `
  --lr 5e-5 `
  --use-cmnrl `
  --mini-batch-size 8 `
  --freeze-layers 16 `
  --num-negatives 5
```

Output: `experiments/runs/finetune/embedding/<timestamp>/`

Full details: [docs/data_finetune/finetune_embedding.md](docs/data_finetune/finetune_embedding.md)

### Fine-tune reranker

```powershell
python experiments/scripts/finetune_reranker.py
```

Output: `experiments/runs/finetune/reranker/<timestamp>/`

---

## Unit Tests

```powershell
python -m pytest experiments/tests/
```

---

## Documentation Links

| Document | Contents |
|---|---|
| [docs/evaluation/end_to_end_retrieval.md](docs/evaluation/end_to_end_retrieval.md) | 22-config retrieval benchmark, winner analysis |
| [docs/evaluation/embedding.md](docs/evaluation/embedding.md) | Comparison of 7 embedding models |
| [docs/evaluation/reranker.md](docs/evaluation/reranker.md) | Comparison of 6 reranker models |
| [docs/evaluation/qa_metrics.md](docs/evaluation/qa_metrics.md) | QA quality: BERTScore + RAGAS |
| [docs/data/groundtruth.md](docs/data/groundtruth.md) | Guide for building the ground-truth dataset |
