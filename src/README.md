# src — AI/RAG Engine

`src/` contains the AI core of PUQ Q&A: the LangGraph multi-agent workflow, retrieval pipeline, vectorstore, LLM factory, and data ingestion. The FastAPI backend in `backend/` calls into this module to generate answers.

---

## Directory Structure

```txt
src/
├── __init__.py
├── rag_core/                        # LangGraph workflow, supervisor, agents, tools
│   ├── __init__.py
│   ├── lang_graph_rag.py            # Main graph + supervisor node + routing
│   ├── state.py                     # State schema used in the graph
│   ├── resource_manager.py          # Prewarm/cache heavy resources (embedding, reranker)
│   ├── offline_rag.py               # Tutor retrieval and answer generation pipeline
│   ├── utils.py                     # Utilities
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── tutor.py                 # RAG agent: answers from lecture knowledge + citations
│   │   ├── coding.py                # Coding agent: generates or explains code
│   │   ├── coding_retrieval.py      # Dedicated retrieval helper for coding agent
│   │   ├── math.py                  # Math agent: step-by-step LaTeX
│   │   ├── quiz.py                  # Quiz agent: generates multiple-choice questions
│   │   └── direct.py                # Direct agent: greetings, general questions
│   └── tools/
│       ├── __init__.py
│       └── sandbox.py               # Gate denying Python code execution
├── retrieval/                       # Hybrid search, BM25, reranker, text splitters
│   ├── __init__.py
│   ├── hybrid_search.py             # Combines vector search + BM25 keyword search
│   ├── keyword_search.py            # Standalone BM25 keyword search
│   ├── reranking.py                 # CrossEncoder reranking (Jina v2)
│   └── text_splitters/
│       ├── __init__.py
│       ├── chunker.py               # Text chunking strategies
│       └── README.md                # Chunking details
├── storage/                         # ChromaDB/vectorstore wrapper
│   ├── __init__.py
│   ├── vectorstore.py               # Manages ChromaDB persistent store
│   └── README.md
├── generation/                      # LLM factory and model config
│   ├── __init__.py
│   ├── llm_model.py                 # Initializes ChatOpenAI, model config
│   └── README.md
├── data_pipeline/                   # Crawl/load/preprocess/chunk lecture data
│   ├── __init__.py
│   ├── combine_content.py           # Combines content from multiple sources
│   ├── README.md
│   └── data_loader/
│       ├── __init__.py
│       ├── coordinator.py           # Pipeline coordinator
│       ├── file_loader.py           # File loading (PDF, DOCX, etc.)
│       ├── keyframe_extractor.py    # Extracts keyframes from video
│       ├── llm_utils.py             # LLM utility helpers
│       ├── ocr_processor.py         # OCR processing (EasyOCR)
│       ├── pipeline.py              # Main pipeline entry point
│       ├── pipeline_state.py        # Pipeline state management
│       ├── preprocess.py            # Preprocessing
│       ├── scene_detector.py        # Scene detection (TransNetV2)
│       ├── utils.py                 # Utilities
│       ├── video_downloader.py      # Video download
│       ├── youtube_fetchers.py      # YouTube transcript fetching
│       └── artifacts/
│           └── data_extraction/
│               └── SceneJSON/       # Scene detection output
├── shared/                          # Shared config and logging
│   ├── __init__.py
│   ├── config.py                    # Shared configuration
│   └── logging.py                   # Shared logging setup
├── api/                             # Legacy/API helpers
│   └── __init__.py
└── notebook_baseline/               # Baseline research notebooks
    ├── architecture.png
    ├── demo1.png
    ├── pipeline.ipynb               # Jupyter notebook pipeline
    └── pipeline.png
```

---

## Role

```txt
backend/app/services/chat.py
↓
src.rag_core.lang_graph_rag.workflow
↓
Supervisor routes to agent
↓
Tutor / Coding / Math / Quiz / Direct
↓
Retrieval + LLM + tools
```

---

## Key Modules

| File/directory | Purpose |
|---|---|
| `rag_core/lang_graph_rag.py` | Defines the LangGraph supervisor workflow |
| `rag_core/state.py` | State schema used in the graph |
| `rag_core/agents/tutor.py` | Lecture knowledge RAG agent |
| `rag_core/agents/coding.py` | Coding agent: code or prose explanation |
| `rag_core/agents/math.py` | Math agent + LaTeX |
| `rag_core/agents/quiz.py` | Quiz generation agent |
| `rag_core/agents/direct.py` | Direct response agent |
| `rag_core/tools/sandbox.py` | Gate denying Python code execution |
| `rag_core/resource_manager.py` | Prewarms embedding/vector DB/reranker |
| `retrieval/hybrid_search.py` | Combines vector search and keyword search |
| `retrieval/reranking.py` | CrossEncoder reranking |
| `retrieval/text_splitters/chunker.py` | Text chunking strategies |
| `storage/vectorstore.py` | Manages ChromaDB persistent store |
| `generation/llm_model.py` | Initializes ChatOpenAI |
| `data_pipeline/` | Builds RAG data from transcripts/videos |
| `shared/config.py` | Shared configuration |
| `shared/logging.py` | Shared logging setup |

---

## Agent Workflow

```txt
User message
↓
Supervisor
├─ Tutor: lecture knowledge RAG
├─ Coding: programming help, code or prose explanation
├─ Math: step-by-step LaTeX explanation
├─ Quiz: generates practice questions
└─ Direct: greetings/general questions
```

Questions that need several skills can go to the [agent team](rag_core/README.md#agent-team) instead.

---

## Quick Run / Check

Install dependencies from the repository root:

```powershell
pip install -r requirements.txt
```

See the [data pipeline and transcript refresh guide](data_pipeline/README.md).

Quick compile check for the AI module:

```powershell
python -m compileall src
```

---

## Runtime Data

`src/` should not store large runtime data. Data is stored under root `artifacts/`:

```txt
artifacts/
├── data/          # Transcript/raw/processed content
├── chunks/        # Cached chunks
├── database_semantic/  # ChromaDB persistent vector database
└── videos/        # Video metadata + thumbnails
```

---

## Conventions When Modifying `src/`

- Keep prompts aligned with the target language and existing repository contracts.
- Do not modify `rag_core/state.py` without checking the entire workflow.
- If modifying retrieval, verify citations and streaming responses in backend/frontend.
- If modifying the data pipeline, ensure `artifacts/` and ChromaDB remain compatible.
- Do not commit backup files (`.bak`, `.bak.*`), OS metadata, or installation logs.
