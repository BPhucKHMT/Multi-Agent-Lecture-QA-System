# RAG QABot — Multi-Agent Lecture QA System

PUQ Q&A là hệ thống hỏi đáp bài giảng cho sinh viên UIT, kết hợp **Retrieval-Augmented Generation (RAG)**, **LangGraph Multi-Agent Supervisor**, FastAPI backend, React frontend, PostgreSQL và Redis semantic cache.

Mục tiêu: người dùng có thể hỏi về nội dung bài giảng/video, nhận câu trả lời tiếng Việt có citation, hoặc chuyển sang các tác vụ chuyên biệt như giải toán, hỗ trợ code và tạo quiz.

## Demo Preview

| Chat Interface | Multi-Agent Workflow |
|---|---|
| ![Demo giao diện chat](public/Demo1.png) | ![Demo workflow agent](public/Demo2.png) |

![Demo tổng quan hệ thống](public/Demo3.png)
![Demo mở rộng hệ thống](public/Demo4.png)

---

## Chạy nhanh bằng Docker

Docker Compose hiện chạy theo **profiles** để tách container rõ ràng:

```txt
frontend -> React/Vite dev server, http://localhost:5173
api-cpu -> FastAPI/RAG CPU, http://localhost:8000
api-gpu -> FastAPI/RAG GPU local, http://localhost:8000
redis-stack -> Redis Stack + RedisInsight, http://localhost:8001
pipeline-cpu -> Data pipeline CPU, chạy khi cần ingest dữ liệu
pipeline-gpu -> Data pipeline GPU, chạy khi cần ingest dữ liệu bằng GPU
```

> Frontend và backend là **2 container riêng**, nhưng được quản lý chung trong `docker-compose.yaml`.

### 1. Chuẩn bị `.env`

```powershell
Copy-Item .env.example .env
```

Sau đó điền `myAPIKey`, `DATABASE_URL`, `JWT_SECRET`, `REDIS_URL`. Nếu dùng
monitoring, đặt thêm `GRAFANA_ADMIN_PASSWORD` đủ mạnh trong `.env`; chạy
`-NoMonitoring` thì không cần. `.env` không được Git theo dõi. Trên Windows,
cài `windows_exporter` native (cổng 9182) rồi đặt
`PUQ_PROMETHEUS_CONFIG=prometheus-windows.yml` để theo dõi CPU/RAM host;
nếu không, Prometheus chỉ lấy metrics API. Trace Langfuse vẫn ở Langfuse Cloud
và cần khóa cấu hình riêng.

### 2. Chạy local CPU

PowerShell dùng một lệnh gốc để chọn CPU + frontend + Redis + monitoring:

```powershell
.\dev.ps1 up                 # khởi động; thêm -Build khi đổi image/dependencies
.\dev.ps1 restart            # khởi động lại API sau khi sửa code Python
.\dev.ps1 status             # xem container đang chạy
.\dev.ps1 logs api-cpu       # theo dõi log API; bỏ tên service để xem tất cả
.\dev.ps1 down               # dừng toàn bộ project, giữ data volumes
```

Khi nâng cấp PostgreSQL đã có dữ liệu, dùng `up` để Compose nhận lệnh
khởi động API mới. Service CPU chạy
`python -m alembic -c backend/alembic.ini upgrade head` trước khi mở Uvicorn.
Migration thêm `turn_id` và các chỉ mục, đồng thời giữ lịch sử chat cũ.

Grafana: http://127.0.0.1:3001 (tài khoản trong `.env`) ·
Prometheus: http://127.0.0.1:9091 · RedisInsight: http://127.0.0.1:8001.

Chỉ chạy app, không cần Grafana/mật khẩu: dừng stack cũ bằng `.\dev.ps1 down`
trước khi đổi chế độ; thêm `-NoMonitoring` vào `up`, `status`, `logs`
(ví dụ `.\dev.ps1 up -NoMonitoring`).

Nếu dùng Redis ngoài, đặt `REDIS_URL` mà container truy cập được, dừng stack
đang chạy rồi gọi `.\dev.ps1 up -ExternalRedis`. Lệnh này khởi động API,
frontend, Prometheus và Grafana nhưng không bật Redis local; thêm
`-NoMonitoring` để bỏ giám sát. Redis ngoài cần sẵn sàng trước khi gửi chat.

Trên Linux (không dùng PowerShell), đặt `PUQ_PROMETHEUS_CONFIG=prometheus-linux.yml`
trong `.env`, rồi chạy
`docker compose -f docker-compose.yaml -f docker-compose.observability.yaml --profile cpu --profile frontend --profile monitoring --profile linux-monitoring up -d`.
Muốn đo GPU NVIDIA host, đổi thành `prometheus-linux-gpu.yml` và thêm
`--profile nvidia-monitoring`. Chỉ chạy app, không cần mật khẩu Grafana:
`docker compose --profile cpu --profile frontend up -d`.

Truy cập:

```txt
Frontend: http://localhost:5173
Backend API: http://localhost:8000
RedisInsight: http://localhost:8001
```

### 3. Chạy local GPU

Cần NVIDIA GPU và Docker GPU runtime. Dừng stack CPU trước
(`.\dev.ps1 down`) vì hai API cùng dùng cổng 8000.

```powershell
.\dev.ps1 up -Gpu                 # GPU + frontend + Redis + monitoring
.\dev.ps1 up -Gpu -NoFrontend     # GPU + Redis + monitoring, không có frontend
```

Thêm `-NoMonitoring` vào mỗi lệnh nếu không cần Prometheus/Grafana.
Khi nâng cấp stack GPU đang chạy, dùng `.\dev.ps1 down` trước khi cập nhật
mã nguồn được bind mount để API có chế độ reload không chạy với schema cũ.
Sau đó dùng `.\dev.ps1 up -Gpu` với các tùy chọn thường dùng. Compose áp
dụng cùng migration trước khi mở Uvicorn.

Image GPU đã test build local:

```txt
rag-qabot:gpu = 12.5GB
```

### 4. Chạy data pipeline bằng Docker

CPU pipeline:

```powershell
docker compose --profile pipeline run --rm pipeline-cpu
```

GPU pipeline:

```powershell
docker compose --profile pipeline-gpu run --rm pipeline-gpu
```

Pipeline image chứa OCR/Whisper/video dependencies nặng, được tách riêng khỏi image deploy API.

### 5. Chạy Python tests trong virtual environment local

Kích hoạt virtual environment Python 3.12 rồi chạy từ thư mục gốc repository:

```bash
python3.12 -m pip install -r requirements.cpu.txt -r requirements.test.txt && python3.12 -m pytest -q tests
```

GitHub Actions (`.github/workflows/ci.yml`) chạy Python 3.12 CPU tests trong `tests/` và `experiments/tests/`, Vitest của frontend và production build trên mỗi push/pull request. CI dùng chế độ model offline, không cần khóa provider thật. Các kiểm thử reranker với model thật dùng cơ chế skip khi thiếu artifacts đã có; `PYTEST_ADDOPTS` cũng loại riêng `test_load_reranker_openvino_falls_back_to_onnx` vì kiểm tra artifacts hiện tại dẫn tới tải model trước khi vào backend được mock. Lệnh local phía trên không áp dụng cấu hình loại test riêng của CI.

### 6. Build image riêng nếu cần đo size

CPU runtime:

```powershell
docker build --target prod-cpu -t rag-qabot:cpu-runtime .
docker images rag-qabot:cpu-runtime
```

GPU runtime/dev:

```powershell
docker build --target dev-gpu -t rag-qabot:gpu .
docker images rag-qabot:gpu
```

Size đã đo gần nhất:

```txt
rag-qabot:cpu-runtime = 3.97GB
rag-qabot:gpu = 12.5GB
```

---

## Chạy Local (Không dùng Docker)

Nếu bạn muốn chạy hệ thống trực tiếp trên máy host không qua Docker:

### Yêu cầu hệ thống

1. **Python 3.12+**
2. **Node.js** (v18 trở lên) & **npm**
3. **PostgreSQL** (chạy local hoặc trên cloud)
4. **Redis** (chạy local, bắt buộc cho revoke auth và semantic cache)

### Bước 1: Cài đặt Python Dependencies

Khởi tạo và kích hoạt môi trường ảo (virtual environment), sau đó cài đặt các gói cần thiết:

```powershell
# Tạo môi trường ảo
python -m venv venv

# Kích hoạt môi trường ảo
# Trên Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Trên Linux/macOS:
source venv/bin/activate

# Cài đặt thư viện
pip install -r requirements.txt
pip install -r backend/requirements.txt
```

### Bước 2: Cấu hình biến môi trường

Tạo file `.env` từ file mẫu:

```powershell
cp .env.example .env
```

Mở file `.env` và cập nhật các thông số cần thiết:
- `DATABASE_URL`: Connection string đến PostgreSQL database của bạn (ví dụ: `postgresql://postgres:password@localhost:5432/rag_qabot`)
- `myAPIKey`: OpenAI API key của bạn
- `REDIS_URL`: URL kết nối tới Redis của bạn (ví dụ: `redis://localhost:6379/0`)

### Bước 3: Chạy Database Migration

Từ thư mục gốc, chạy Alembic trước khi khởi động backend. Chạy lại bước
này khi nâng cấp database đã có dữ liệu.

```powershell
python -m alembic -c backend/alembic.ini upgrade head
```

### Bước 4: Khởi chạy các dịch vụ

1. **Khởi động Redis**:
   Đảm bảo Redis server đang chạy (mặc định tại cổng `6379`).
2. **Chạy API Backend**:
   ```powershell
   python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
   ```
3. **Chạy Frontend**:
   Mở một terminal mới:
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

Bây giờ bạn có thể truy cập giao diện ứng dụng tại: `http://localhost:5173`.

---

## Tài khoản thử nghiệm

Đăng ký tài khoản tại `/register`. Không lưu thông tin đăng nhập trong repository.

---

## Tính năng chính

- **Chat RAG tiếng Việt**: hỏi đáp từ transcript bài giảng.
- **Citation video**: trả link/timestamp nguồn khi có context phù hợp.
- **Multi-Agent Supervisor**: tự route sang tutor, coding, math, quiz hoặc direct.
- **Math Agent**: dùng SymPy để tính toán rồi trình bày lại bằng LaTeX.
- **Coding Agent**: sinh, chạy và tự sửa code trong sandbox khi phù hợp.
- **Quiz Agent**: tạo câu hỏi trắc nghiệm từ nội dung học.
- **Summary Hub**: xem danh sách video và tóm tắt nội dung.
- **Auth + History**: đăng nhập, lưu session và lịch sử chat trong PostgreSQL.
- **Redis semantic cache**: cache exact/semantic response để giảm latency và token.

---

## Kiến trúc tổng quan

![Kiến trúc tổng quan](public/architecture.png)

---

## Cấu trúc thư mục chi tiết

```txt
final_project/
├── backend/            # FastAPI service: auth, chat, DB, Redis cache
│   ├── app/
│   │   ├── api/        # REST endpoints (auth, chat, videos)
│   │   │   └── v1/
│   │   │       ├── router.py       # API v1 router
│   │   │       └── endpoints/      # auth, chat, videos, schemas
│   │   ├── core/       # Config, security, Redis semantic cache
│   │   │   └── cache/   # Semantic cache cho chat
│   │   ├── db/         # PostgreSQL session, Redis client
│   │   ├── models/     # SQLAlchemy User model
│   │   ├── schemas/    # Pydantic schemas
│   │   └── services/   # Business logic (auth, chat, summary, videos)
│   ├── alembic/        # DB migrations (Alembic)
│   ├── docs/           # Backend-specific docs
│   └── requirements.txt
├── frontend/           # React + Vite UI
│   ├── src/
│   │   ├── app/        # App shell, routing, providers
│   │   │   └── layouts/
│   │   │       └── MainLayout.tsx
│   │   ├── components/ # Chat, sidebar, shared UI
│   │   │   ├── chat/   # ChatInput, MessageList, CitationList, MarkdownRenderer
│   │   │   ├── shared/ # Icons
│   │   │   └── sidebar/ # ConversationSidebar
│   │   ├── lib/        # API clients, utilities
│   │   │   ├── api/    # client, chat (SSE), videos
│   │   │   └── utils/  # citation, timestamp formatting
│   │   ├── pages/      # Gateway, Login, Register, Workspace
│   │   ├── store/      # React Context state management
│   │   ├── styles/     # Global CSS/Tailwind
│   │   └── types/      # TypeScript types (api, app, rag)
│   ├── ui2figma/       # Tool xuất UI sang Figma (separate module)
│   ├── package.json
│   ├── vite.config.ts
│   └── tailwind.config.js
├── src/                # AI/RAG engine
│   ├── rag_core/       # LangGraph supervisor + 5 agents + tools
│   │   ├── lang_graph_rag.py   # Graph chính + supervisor + routing
│   │   ├── state.py            # State schema
│   │   ├── resource_manager.py # Prewarm resources
│   │   ├── offline_rag.py      # Truy hồi và sinh câu trả lời của Tutor
│   │   ├── agents/
│   │   │   ├── tutor.py        # RAG agent + citation
│   │   │   ├── coding.py       # Lập trình + sandbox
│   │   │   ├── coding_retrieval.py  # Retrieval helper cho coding
│   │   │   ├── math.py         # SymPy + LaTeX
│   │   │   ├── quiz.py         # Tạo câu hỏi trắc nghiệm
│   │   │   └── direct.py       # Chào hỏi, tổng quát
│   │   └── tools/
│   │       └── sandbox.py      # Sandbox chạy code an toàn
│   ├── retrieval/      # Hybrid search, BM25, reranker, chunkers
│   │   ├── hybrid_search.py    # Vector + BM25 fusion
│   │   ├── keyword_search.py   # BM25 đơn lẻ
│   │   ├── reranking.py        # CrossEncoder reranker
│   │   └── text_splitters/     # Chunking strategies
│   ├── storage/        # ChromaDB vectorstore
│   ├── generation/     # LLM factory (ChatOpenAI)
│   ├── data_pipeline/  # Crawl/load/preprocess/chunk lecture data
│   │   ├── combine_content.py
│   │   └── data_loader/
│   │       ├── coordinator.py      # Pipeline coordinator
│   │       ├── file_loader.py      # File loading
│   │       ├── keyframe_extractor.py
│   │       ├── llm_utils.py
│   │       ├── ocr_processor.py    # OCR (EasyOCR)
│   │       ├── pipeline.py         # Main pipeline entry
│   │       ├── pipeline_state.py
│   │       ├── preprocess.py
│   │       ├── scene_detector.py   # TransNetV2
│   │       ├── video_downloader.py
│   │       ├── youtube_fetchers.py # YouTube transcript
│   │       └── artifacts/data_extraction/SceneJSON/
│   ├── shared/         # Shared config, logging
│   └── notebook_baseline/ # Research notebooks + images
├── experiments/        # Benchmark & evaluation
│   ├── configs/        # YAML configs
│   │   ├── embedding/  # ~30+ configs (recursive, timestamp, parent_child)
│   │   └── index/      # Config build ChromaDB index
│   ├── docs/
│   │   ├── data/groundtruth.md  # Hướng dẫn tạo GT dataset
│   │   └── evaluation/          # Báo cáo benchmark
│   │       ├── end_to_end_retrieval.md  # 22-config (MAIN)
│   │       ├── embedding.md             # 7 embedding models
│   │       ├── reranker.md              # 6 reranker models
│   │       └── qa_metrics.md            # BERTScore + RAGAS
│   ├── indexes/        # ChromaDB indexes đã build
│   ├── runs/           # Benchmark outputs
│   │   ├── e2e_reranked/
│   │   ├── e2e_retrieval/
│   │   ├── embedding/
│   │   ├── finetune/embedding/, finetune/reranker/
│   │   ├── hybrid/
│   │   ├── qa_metrics/ # JSONL predictions + report
│   │   └── reranker/
│   ├── scripts/        # ~25 CLI scripts
│   │   ├── benchmark_*.py       # Runners
│   │   ├── build_index.py       # Build ChromaDB
│   │   ├── finetune_*.py        # Fine-tune
│   │   ├── generate_*.py        # Chunk/query generation
│   │   └── ...
│   ├── src/            # Core library
│   │   ├── benchmark/  # Runners
│   │   ├── evaluation/ # Metrics
│   │   ├── indexing/   # Index builders
│   │   ├── qrels/      # Qrels processing
│   │   └── reranker/   # Reranker eval
│   ├── tests/          # 17 unit tests
│   └── scratch/        # Throwaway experiments
├── artifacts/          # Runtime data
│   ├── data/           # Transcript/raw/processed
│   ├── chunks/         # Cached chunks
│   ├── database_semantic/ # ChromaDB persistent store
│   └── videos/         # Metadata + thumbnails
├── docs/               # Design docs, upgrade plans
├── tests/              # Project-level smoke tests
├── requirements.txt    # Core AI/RAG dependencies
├── backend/requirements.txt  # Backend-only
├── config.yaml         # Playlist/source config
└── .env.example        # Mẫu biến môi trường
```

---

## Các README theo khu vực

- [backend/README.md](backend/README.md): FastAPI, PostgreSQL, Redis, auth, chat API.
- [src/README.md](src/README.md): AI engine, LangGraph agents, retrieval và pipeline.
- [frontend/README.md](frontend/README.md): React UI, cấu trúc component, scripts.
- [src/rag_core/README.md](src/rag_core/README.md): Supervisor và agent workflow.
- [src/retrieval/README.md](src/retrieval/README.md): Hybrid search, BM25, reranking.
- [src/data_pipeline/README.md](src/data_pipeline/README.md): Crawl/xử lý dữ liệu bài giảng.
- [backend/app/core/cache/README.md](backend/app/core/cache/README.md): Redis semantic cache.

---

## Biến môi trường quan trọng

Copy `.env.example` thành `.env`, rồi điền các biến thực tế.

| Biến | Mục đích |
|---|---|
| `DATABASE_URL` | PostgreSQL/Supabase connection string |
| `JWT_SECRET` | Secret ký access/refresh token |
| `myAPIKey` | OpenAI API key cho LLM/embedding |
| `OPENAI_MODEL` | Model chat chính |
| `REDIS_URL` | Redis Stack URL, mặc định `redis://localhost:6379/0` |
| `SEMANTIC_CACHE_ENABLED` | Bật/tắt Redis semantic cache |
| `YOUTUBE_API_KEY` | Dùng khi crawl playlist YouTube |
| `PUQ_DATA_DIR` | Thư mục transcript/data |
| `PUQ_VECTOR_DB_DIR` | Thư mục ChromaDB |
| `PUQ_VIDEOS_DIR` | Thư mục metadata video |

---

## Workflow request chat

```txt
User gửi câu hỏi
↓
Frontend stream request tới /api/v1/chat/stream
↓
Tra lượt chat đã lưu trong PostgreSQL
├─ Thử lại cùng lượt và câu hỏi → phát lại metadata đã lưu và [DONE]
└─ Lượt mới → đọc lịch sử của cuộc hội thoại đang mở
              ↓
            Tra Redis exact/semantic cache
            ├─ Hit → stream câu trả lời trong cache
            └─ Miss → chọn agent LangGraph và stream câu trả lời
              ↓
            Kiểm tra phản hồi, lưu câu hỏi và câu trả lời trong một transaction
              ↓
            Áp dụng điều kiện ghi cache cho câu trả lời mới sinh
              ↓
            Gửi metadata cuối và [DONE]
```

Xem [quy tắc cache chat](backend/app/core/cache/README.md) để biết điều kiện tra cứu và ghi.

---

## Data/RAG workflow

```txt
YouTube/transcript data
↓
Data pipeline xử lý nội dung
↓
Chunking + metadata
↓
Embedding vào ChromaDB
↓
Runtime retrieval: vector + keyword
↓
Reranker chọn context tốt nhất
↓
Tutor agent sinh câu trả lời có citation
```

---

## Lệnh hữu ích

### Cài Python dependencies

```powershell
pip install -r requirements.txt
pip install -r backend/requirements.txt
```

### Chạy backend

Từ thư mục gốc, chỉ chạy Uvicorn sau khi Alembic thành công.

```powershell
python -m alembic -c backend/alembic.ini upgrade head
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Chạy frontend

```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```

### Chạy Redis local

Nếu đã cài Redis local sẵn trên máy:

```powershell
redis-server
```

Hoặc chạy bằng Docker:

```powershell
docker compose --profile redis up -d redis-stack
```

Redis endpoint local:

```txt
REDIS_URL=redis://localhost:6379/0
RedisInsight: http://localhost:8001
```

### Chạy data pipeline

```powershell
python -m src.data_pipeline.data_loader.pipeline
```

### Compile nhanh Python files đã sửa

```powershell
python -m compileall backend/app src
```

---

## Lưu ý vận hành

- PostgreSQL là **source of truth** cho user, session và chat history.
- [Khôi phục cache chat và quyền Redis](backend/app/core/cache/README.md#vòng-đời-và-quyền-redis).
- `artifacts/` là runtime data lớn, thường không commit toàn bộ.
- Khi khởi động, backend nạp trước tài nguyên RAG ở chế độ nền.
- Prompt/response/UI ưu tiên tiếng Việt.

---

## Benchmark & Đánh giá

Toàn bộ pipeline benchmark nằm trong `experiments/`. Xem [experiments/README.md](experiments/README.md) để biết cách setup và reproduce.

### Tóm tắt kết quả benchmark

22 configs được test qua các strategy chunking, embedding models và rerankers. Winner: **C21** — hybrid search + chunking `timestamp_150_50_raw` + embedding `bge_m3-finetuned-v3` + Jina reranker.

| Config | Chunk strategy | Embedding | Hit@5 | MRR@10 | NDCG@10 |
|---|---|---|---:|---:|---:|
| **C21** | `timestamp_150_50_raw` | `bge_m3-finetuned-v3` | **0.9467** | **0.8085** | **0.6092** |
| C02 | `recursive` | `bge_m3` | 0.8967 | 0.7471 | 0.5205 |
| C19 | `semantic` | `bge_m3-finetuned-v3` | 0.9033 | 0.7387 | 0.5355 |
| C22 | `parent_child_180s_45s` | `bge_m3-finetuned-v3` | 0.9067 | 0.6723 | 0.5494 |

#### Tối ưu hóa suy luận CPU (CPU Inference Acceleration)

Để hệ thống chạy mượt trên các máy tính/server không có GPU rời, mô hình Jina Reranker v2 được tối ưu hóa đa runtime:

| Runtime / Precision | Mean Latency | P50 Latency | P95 Latency | Tăng tốc (Mean) |
|---|---:|---:|---:|---:|
| **PyTorch CPU FP32** *(Gốc)* | 52.12 s | 54.01 s | 59.52 s | 1.0x *(Gốc)* |
| **ONNX Runtime INT8** | 3.53 s | **0.66 s** | 9.33 s | 14.8x |
| **OpenVINO Runtime INT8** | **1.91 s** | 1.85 s | **2.22 s** | **27.3x** |

Các số trên chỉ dùng để đối chiếu độ trễ của benchmark 20 query, pool 10. Kết quả so khớp thứ hạng của lượt chạy đó đã bị loại vì phát hiện backend tối ưu từng bỏ qua query; chất lượng sau khi sửa query được ghi riêng trong báo cáo CPU reranker bên dưới.

### Báo cáo đánh giá chi tiết

- [End-to-end retrieval benchmark (22 configs)](experiments/docs/evaluation/end_to_end_retrieval.md) — bảng kết quả đầy đủ, phân tích winner
- [So sánh embedding models (7 models)](experiments/docs/evaluation/embedding.md) — BGE-M3 variants, multilingual-e5-large, halong_embedding
- [So sánh reranker models (6 models)](experiments/docs/evaluation/reranker.md) — Jina v2 thắng, phân tích latency
- [Tối ưu hóa suy luận Reranker CPU (OpenVINO vs ONNX INT8)](docs/reranker-cpu-int8-openvino-research.md) — phân tích chi tiết CPU acceleration, benchmark 3-way, độ trễ p50/p95, dung lượng model
- [QA quality metrics (BERTScore + RAGAS)](experiments/docs/evaluation/qa_metrics.md) — faithfulness, context precision/recall, answer relevancy
- [**Báo cáo Ablation Study**](docs/ablation_report.md) — 4 giai đoạn bóc tách: embedding → reranker → chunking (E2E) → chất lượng sinh. Giải thích lý do chọn C21 làm cấu hình production.
### Đối chiếu & Xác minh Kết quả (Audit Trail)

Để xác minh tính trung thực và chính xác của toàn bộ số liệu được công bố trong các báo cáo thử nghiệm, bạn có thể đối chiếu trực tiếp với các tệp kết quả thô (`metrics.json` và `eval_results.json`) được lưu vết đầy đủ trong thư mục `experiments/runs/`:

* **Thử nghiệm Embedding (`embedding.md`)**:
  * Mô hình Fine-tuned V3 (Raw): `experiments/runs/embedding/recursive/experiments-runs-finetune-embedding-20260616-120132/20260628T153959Z_be65f4988205/`
  * Các mô hình khác: Xem trong các thư mục con tương ứng tại `experiments/runs/embedding/` hoặc `experiments/runs/hybrid/`.
* **Thử nghiệm Reranker (`reranker.md`)**:
  * Các lượt chạy thô được lưu trữ trong `experiments/runs/reranker/recursive/20260615T185033Z/` (dưới các thư mục riêng của từng mô hình).
* **Truy hồi End-to-End (`end_to_end_retrieval.md`)**:
  * Kết quả thô của từng cấu hình trong số 22 cấu hình thử nghiệm (C01 đến C22) được lưu trữ tương ứng trong các thư mục từ `experiments/runs/e2e_reranked/C01/` đến `experiments/runs/e2e_reranked/C22/`.
  * Ví dụ: Kết quả của cấu hình C21 (Production) nằm tại: `experiments/runs/e2e_reranked/C21/metrics.json`.
* **Thử nghiệm Chất lượng QA (`qa_metrics.md`)**:
  * Log câu trả lời được sinh ra và dữ liệu đầu vào tính toán RAGAS: `experiments/runs/qa_metrics/`.

### Reproduce benchmarks

```powershell
# Build ChromaDB index
python experiments/scripts/build_index.py --config experiments/configs/index/<config>.yaml

# Chạy end-to-end retrieval benchmark
python experiments/scripts/benchmark_end_to_end_retrieval.py

# Chạy embedding benchmark
python experiments/scripts/benchmark_embeddings.py --config experiments/configs/embedding/<config>.yaml

# Chạy reranker benchmark
python experiments/scripts/benchmark_rerankers.py

# Chạy QA quality benchmark (BERTScore + RAGAS)
python experiments/scripts/benchmark_qa_metrics.py
```

Output lưu trong `experiments/runs/`.

---

## Tài liệu nâng cấp liên quan

- [Redis plan](docs/upgrade_system/redis.md)
- [Redis architecture](docs/upgrade_system/redis_architecture.md)
- [Deployment notes](DEPLOYMENT.md)
- [Agent rules](AGENTS.md)
- [Fine-tuned Embedding Model Card](models/bge-m3-finetuned/MODEL_CARD.md) — chi tiết huấn luyện, bộ dữ liệu, hyperparameters, kết quả đánh giá cho `bge-m3-finetuned-v3`
