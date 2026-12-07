# 🧠 Data Pipeline Module

Module này chịu trách nhiệm thu thập, xử lý và làm giàu dữ liệu từ YouTube để nạp vào hệ thống RAG. Nó kết hợp cả thông tin âm thanh (Transcript) và hình ảnh (OCR từ Slide bài giảng).

## 🏗️ Kiến trúc Workflow (8 Steps)

Hệ thống hoạt động theo mô hình Parallel-then-Merge (Song song sau đó Gộp):

```
Luồng A: Transcript
Step 1: Crawl Metadata/Transcript (coordinator.py)
Step 2: Preprocess & Spelling Fix (preprocess.py)
Step 3: Semantic Chunking (file_loader.py)
          │
          ▼
Step 7: Combine Content (combine_content.py) ◄── Step 6: OCR Keyframes (ocr_processor.py)
          │                                        ▲
          ▼                                        │
Step 8: Index to Vector DB (pipeline.py)      Step 5: Scene & Keyframe (scene_detector.py)
                                                   ▲
                                                   │
                                              Step 4: Download Video (video_downloader.py)
                                              Luồng B: Visual (Visual Extraction)
```

## 📂 Thành phần module

- **`data_loader/pipeline.py`**: Entry point chính. Điều phối toàn bộ 8 bước.
- **`data_loader/coordinator.py`**: Quản lý YouTube API, lấy playlist info và transcript (API/Whisper).
- **`data_loader/video_downloader.py`**: Tải video (yt-dlp) và lấy thông số kỹ thuật (với OpenCV).
- **`data_loader/scene_detector.py`**: Sử dụng AI (TransNetV2) để phát hiện các đoạn chuyển cảnh slide.
- **`data_loader/keyframe_extractor.py`**: Trích xuất các khung hình đại diện từ mỗi cảnh quay.
- **`data_loader/ocr_processor.py`**: Sử dụng EasyOCR để đọc chữ trên slide và gán timestamp.
- **`combine_content.py`**: Thuật toán logic để gộp thông tin OCR vào metadata của từng đoạn transcript.
- **`data_loader/pipeline_state.py`**: Quản lý tiến độ (Status) và sao lưu dữ liệu (Backup).
- **`data_loader/utils.py`**: Tiện ích quản lý đường dẫn động và config.

## 🚀 Hướng dẫn vận hành

### 1. Cấu hình
Mở file `config.yaml` ở root project để thêm playlist:
```yaml
playlists:
  - url: "https://www.youtube.com/playlist?list=..."
    enabled: true
```

### 2. Chạy Pipeline
Mọi lệnh đều được thực hiện thông qua module `pipeline`:

```bash
# Chạy toàn bộ 8 bước cho tất cả playlist đã enable
python -m src.data_pipeline.data_loader.pipeline

# Chỉ chạy cho 1 playlist theo ID hoặc URL YouTube
python -m src.data_pipeline.data_loader.pipeline --playlist "PLb62OySGqC9wDaL2dnF_5J8f49e_YNi2f"

# Bỏ qua phần tải và xử lý video (chỉ lấy transcript)
python -m src.data_pipeline.data_loader.pipeline --skip-visual

# Xem trạng thái tiến độ của các playlist
python -m src.data_pipeline.data_loader.pipeline --status
```

### 3. Làm mới transcript đã index

Lưu bản transcript đã chỉnh sửa trong `processed_transcripts/` trước khi chạy lại pipeline cho playlist
tương ứng. Có thể dùng `--skip-visual` khi dữ liệu OCR hiện có vẫn đủ để gộp vào các chunk thay thế.
Nếu pipeline báo thiếu OCR, khôi phục dữ liệu ở `PUQ_DATA_EXTRACTION_DIR` hoặc tạo lại OCR cho video
trước khi chạy lại.

- Pipeline lấy ID playlist từ `metadata.json` do crawler ghi. Pipeline chỉ bỏ qua chia chunk khi
  SHA-256 của transcript khớp và artifact của strategy đang dùng chứa cùng tập ID chunk với Chroma.
  Chunk mới và chunk hiện hành đều được gộp OCR trước khi cập nhật Chroma.
- Pipeline dừng nếu không xác minh được playlist sở hữu dữ liệu đã xuất bản hoặc nếu video dùng chung
  còn phiên bản khác trong một playlist khác. Khôi phục các transcript đã xử lý còn thiếu và đối chiếu
  bản transcript của video dùng chung ở các playlist liên quan. Nếu cần xây dựng lại, giữ bản corpus cũ
  và chọn thư mục trống qua `PUQ_VECTOR_DB_DIR` và `PUQ_CHUNKS_DIR`. Chạy đầy đủ các playlist cần phục vụ
  từ transcript đã xác minh, cùng dữ liệu OCR tương ứng, trước khi trỏ API sang chỉ mục mới.
- Pipeline tạo artifact tạm, ghi vectors mới và thay artifact trước khi xóa các ID cũ của nguồn đã làm
  mới. Transcript rỗng hoặc lỗi ghi giữ lại kết quả trước đó.
- `--skip-transcript` chỉ tái sử dụng artifact có ID playlist và URL video chuẩn khi hash khớp với
  `processed_transcripts/` hiện tại và Chroma xác nhận đủ ID chunk. Quy tắc này áp dụng cho cả
  `semantic_chunks.json`. Khi Chroma trống hoặc dữ liệu thiếu hay lệch phiên bản, chạy lại pipeline
  từ transcript đã xử lý bằng cách bỏ `--skip-transcript`.
- Dừng các tiến trình phục vụ RAG khi cập nhật Chroma cục bộ và chạy một pipeline tại một thời điểm.
  Giữ nguyên các transcript trong khi pipeline đang chạy. Nếu tiến trình bị ngắt, chạy lại thành công
  trước khi mở phục vụ.

## 🛡️ Cơ chế an toàn (Safety)

- **Backup**: Trước khi thay đổi các file quan trọng (như Index hay Chunks), hệ thống sẽ tạo một bản sao tại `artifacts/backups/`.
- **State Management**: Nếu pipeline bị ngắt quãng (mất điện, lỗi mạng), bạn có thể kiểm tra `--status` để biết chính xác bước nào đã xong và chạy tiếp từ đó.
- **Dynamic Paths**: Mọi dữ liệu được lưu trữ cách ly theo tên playlist trong thư mục `artifacts/`, đảm bảo không bị ghi đè lẫn nhau.

## ⚠️ Lưu ý kỹ thuật

- **GPU Acceleration**: Các bước OCR (Step 6) và Scene Detection (Step 5) sẽ tự động sử dụng CUDA nếu có GPU. Nếu chạy trên CPU, thời gian xử lý sẽ lâu hơn khoảng 5-10 lần.
- **YouTube Blocking**: Nếu bị YouTube chặn IP (thường xảy ra ở Step 1 hoặc Step 4), hệ thống sẽ ghi log và tạm dừng. Bạn nên sử dụng Proxy hoặc chờ 24h trước khi chạy lại.

## 🔗 Liên kết với runtime RAG

Output của pipeline được backend/AI engine dùng ở runtime:

```txt
artifacts/data + artifacts/chunks
  ↓
Embedding/indexing
  ↓
artifacts/database_semantic
  ↓
src/retrieval
  ↓
Tutor agent trong src/rag_core
```

### Chuyển API sang corpus đã chỉnh sửa

1. Giữ API ngừng phục vụ đến khi pipeline cập nhật Chroma thành công. Nếu lần chạy trước bị ngắt,
   chạy lại pipeline đầy đủ để xử lý các phiên bản chunk còn sót.
2. Đặt `SEMANTIC_CACHE_ENABLED=false` trong cấu hình dùng để khởi chạy API và trỏ tất cả tiến trình
   API tới cùng `PUQ_VECTOR_DB_DIR`. Khi dùng Docker Compose, lưu cấu hình vào `.env` và kiểm tra
   biến môi trường của shell dùng để chạy Compose. Tạo lại container API để nạp cấu hình mới. Ví dụ
   với CPU, chạy các lệnh sau khi Redis đã sẵn sàng. Với GPU, dùng profile `gpu` và service `api-gpu`.

   ```bash
   docker compose --profile cpu up -d --force-recreate --no-deps api-cpu
   docker compose --profile cpu exec -T api-cpu python -c "from backend.app.core.config import settings; assert settings.SEMANTIC_CACHE_ENABLED is False"
   ```

3. Trước khi mở lại chat, xác nhận `settings.SEMANTIC_CACHE_ENABLED` là `False` trong môi trường chạy
   của từng API. Lệnh kiểm tra Python ở trên cũng dùng được trực tiếp với API chạy trên máy chủ.
   Kiểm tra nội dung và trích dẫn sau khi API đã mở chỉ mục dense mới và dựng lại BM25 từ Chroma.
   Giữ semantic cache tắt cho đến khi triển khai namespace cache theo phiên bản corpus.

Nếu thay đổi schema metadata của chunk/video, cần kiểm tra:

- `src/retrieval/`;
- `src/rag_core/agents/tutor.py`;
- backend stream context;
- frontend citation renderer.
