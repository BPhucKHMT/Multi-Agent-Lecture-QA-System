# Model Card: BAAI/bge-m3 Fine-tuned for PUQ RAG QABot UIT

> **Production Alias:** `models/production/bge-m3-v3/`  
> **This directory:** Contains the **final checkpoint** (V3) of the fine-tuning process — equivalent to `models/production/bge-m3-v3/`.

---

## 1. Model Information

| Attribute | Value |
|---|---|
| **Model name** | `BAAI/bge-m3` fine-tuned for UIT lectures (V3 — Final) |
| **Model type** | Sentence Transformer — Dense Embedding |
| **Base model** | [`BAAI/bge-m3`](https://huggingface.co/BAAI/bge-m3) |
| **Output embedding dimension** | 1024 dimensions |
| **Max sequence length** | 384 tokens |
| **Similarity function** | Cosine Similarity |
| **Languages** | Vietnamese + English (multilingual) |
| **Backbone architecture** | XLMRobertaModel |
| **Training date** | 2026-06-16 |
| **Framework** | sentence-transformers==5.1.2, PyTorch 2.10.0+cu128 |

---

## 2. Purpose & Project Context

This model was fine-tuned as part of **RAG QABot UIT** — an automated question-answering system for courses at the University of Information Technology (UIT), Ho Chi Minh City.

**Problem addressed:**  
General-purpose multilingual embedding models (such as stock `BAAI/bge-m3`) are not optimized for **Vietnamese university lectures**, where English technical terms are mixed with spoken Vietnamese explanations. Fine-tuning teaches the model domain-specific semantic similarity between student questions and lecture transcript segments.

**Role in the RAG pipeline:**

```
[User question]
        ↓
[Fine-tuned Embedding Model (bge-m3-v3)] ← This model
        ↓
[ChromaDB Vector Search + BM25 Hybrid Retrieval]
        ↓
[Jina Reranker]
        ↓
[LLM Generation (GPT-4o-mini)]
        ↓
[Cited answer]
```

---

## 3. Training Data

### 3.1. Data Sources

Training data was synthetically generated from lecture transcripts of **4 courses at UIT**:

| Course | Course Code |
|---|---|
| Advanced Machine Learning | CS315 |
| Machine Learning | CS114 |
| Python Programming for Machine Learning | CS116 |
| Deep Learning Techniques and Applications | CS431 |

### 3.2. Dataset Structure (Hard Negatives)

| Field | Description |
|---|---|
| `sentence_0` | Synthetic query |
| `sentence_1` | Relevant transcript segment (positive) |
| `sentence_2–6` | Irrelevant transcript segments (hard negatives) |
| **Total samples** | **25,194 training samples** |
| **Hard negatives per query** | 5 negatives |
| **Query file** | `experiments/data/finetune/train_queries.jsonl` |
| **Negatives file** | `experiments/data/finetune/train_hard_negatives.jsonl` |

> **Query generation method:** GPT-4o-mini was used to generate questions from each transcript segment (~700 characters), then augmented using `synthetic_queries_augmented.jsonl`.

---

## 4. Training Details

### 4.1. Fine-Tuning Strategy

| Parameter | Value |
|---|---|
| **Loss Function** | `CachedMultipleNegativesRankingLoss` |
| **Loss scale** | 20.0 |
| **Epochs** | 3 |
| **Batch size** | 64 |
| **Learning rate** | 5e-5 |
| **Optimizer** | AdamW (fused) |
| **Frozen layers** | First 8 encoder layers frozen |
| **Hard negatives/query** | 5 |
| **FP16** | Yes |
| **mini_batch_size (cached)** | 8 |

### 4.2. Training Logs

| Epoch | Step | Training Loss |
|:---:|:---:|:---:|
| 1.27 | 500 | 1.7203 |
| 2.54 | 1000 | 1.1170 |

> **Observation:** Loss dropped clearly from 1.72 to 1.12 over 1,000 steps (3 epochs, 394 samples/step), indicating solid convergence on the Vietnamese lecture corpus.

---

## 5. Evaluation Results

### 5.1. Embedding Model Comparison on the UIT Lecture Corpus

Evaluated on the 300-question ground-truth set (`ground_truth_pilot.jsonl`) using ChromaDB MMR (`k=40`, `fetch_k=80`, `lambda=0.7`):

| Model | Type | Recall@10 | Recall@40 | MRR@10 | NDCG@10 | Hit@10 |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| **`bge-m3-finetuned` (Ours — this directory)** | Multilingual / Fine-tuned | 0.5120 | 0.6427 | **0.672** | **0.453** | **0.903** |
| `BAAI/bge-m3` (baseline) | Multilingual | **0.5155** | **0.6498** | 0.633 | 0.437 | 0.887 |
| `intfloat/multilingual-e5-large` | Multilingual | 0.4896 | 0.6510 | 0.657 | 0.442 | 0.883 |
| `contextboxai/halong_embedding` | Vietnamese / RAG | 0.4819 | 0.6382 | 0.595 | 0.399 | 0.840 |

### 5.2. End-to-End Retrieval Results (Post-Reranker)

In the 22-configuration E2E benchmark (`end_to_end_retrieval.md`), V3 achieved the following results when combined with Hybrid Retrieval and Jina Reranker:

| Config | Retrieval | Chunk | Embedding | Hit@5 | Recall@40 | MRR@10 | NDCG@10 |
|---|---|---|---|:---:|:---:|:---:|:---:|
| **`C16` — Alternative** | Hybrid | recursive | **bge-m3-ft-v3** | 0.8933 | **0.7973** | **0.7540** | 0.5328 |
| **`C21` — Production** | Hybrid | timestamp_150 | **bge-m3-ft-v3** | **0.9467** | 0.7758 | **0.8085** | **0.6092** |

> **`C21` is the current production configuration** — it achieves the best overall ranking metrics (MRR, NDCG, Hit@5).

---

## 6. Version Improvement Analysis

| Version | Key Change | MRR@10 (MMR) | Notes |
|---|---|:---:|---|
| **Baseline (`BAAI/bge-m3`)** | Not fine-tuned | 0.633 | Reference |
| **Fine-tuned (this directory)** | Fine-tuned 3 epochs, 5 hard negatives, freeze 8 layers | **0.672** | Best, +6.2% vs baseline |

> **Insight:** Freezing the first 8 encoder layers preserves the base model's general multilingual capability while tuning the upper layers to capture Vietnamese lecture characteristics. MRR@10 improved by 6.2% over the untuned baseline.

---

## 7. Usage

### 7.1. Installation

```bash
pip install -U sentence-transformers
```

### 7.2. Load and Inference

```python
from sentence_transformers import SentenceTransformer

# Load model from local directory
model = SentenceTransformer("models/bge-m3-finetuned")

# Encode query and lecture passages (corpus passages are in Vietnamese)
query = "How does Gradient Descent work?"
passages = [
    "Gradient Descent is an optimization algorithm that updates parameters...",
    "Overfitting occurs when a model fits the training set too closely...",
]

query_embedding = model.encode(query, normalize_embeddings=True)
passage_embeddings = model.encode(passages, normalize_embeddings=True)

# Compute cosine similarity
similarities = model.similarity(query_embedding, passage_embeddings)
print(similarities)
```

### 7.3. Integration in the RAG System

The model is loaded automatically via an environment variable in `src/storage/vectorstore.py`:

```python
# .env
EMBEDDING_MODEL_NAME = "models/production/bge-m3-v3"  # V3 — production version

# src/storage/vectorstore.py
embedding_model = os.getenv("EMBEDDING_MODEL_NAME", "BAAI/bge-m3")
self.embedding = HuggingFaceEmbeddings(
    model_name=embedding_model,
    model_kwargs={"device": device}
)
```

---

## 8. Model Directory Structure

```
models/bge-m3-finetuned/          ← Fine-tuned final model (this directory)
├── config.json                   # XLM-RoBERTa architecture config
├── config_sentence_transformers.json
├── model.safetensors             # Model weights (~2.27 GB) — not pushed to Git
├── modules.json
├── sentence_bert_config.json
├── sentencepiece.bpe.model       # SentencePiece tokenizer
├── special_tokens_map.json
├── tokenizer.json
├── tokenizer_config.json
├── 1_Pooling/config.json         # CLS pooling
└── 2_Normalize/config.json       # L2 normalization

models/production/bge-m3-v3/      ← Alias of the same model (used in production)
└── (same structure)
```

> **Note:** `model.safetensors` (~2.27 GB) is not stored on GitHub due to file size limits. Model weights are hosted on Google Drive or Hugging Face Hub. See the setup instructions in the root `README.md` for download details.

---

## 9. Technical Specifications

| Spec | Value |
|---|---|
| Parameters | ~570M |
| Weights file size | ~2.27 GB (safetensors) |
| Inference latency (GPU) | ~20 ms/query |
| Inference latency (CPU) | ~200 ms/query |
| VRAM required (GPU) | ~3 GB |
| RAM required (CPU) | ~5 GB |

---

## 10. Citation

```bibtex
@inproceedings{reimers-2019-sentence-bert,
    title     = "Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks",
    author    = "Reimers, Nils and Gurevych, Iryna",
    booktitle = "Proceedings of EMNLP 2019",
    year      = "2019",
    url       = "https://arxiv.org/abs/1908.10084",
}

@misc{chen2024bge,
    title  = {BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation},
    author = {Jianlv Chen et al.},
    year   = {2024},
    url    = {https://arxiv.org/abs/2309.07597},
}
```
