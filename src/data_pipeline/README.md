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

# Chỉ chạy cho 1 playlist cụ thể (folder name)
python -m src.data_pipeline.data_loader.pipeline --playlist "cs114-may-hoc"

# Bỏ qua phần tải và xử lý video (chỉ lấy transcript)
python -m src.data_pipeline.data_loader.pipeline --skip-visual

# Xem trạng thái tiến độ của các playlist
python -m src.data_pipeline.data_loader.pipeline --status
```

### 3. Làm mới transcript đã index

Sau khi sửa file trong `processed_transcripts/`, chạy lại pipeline cho playlist tương ứng. Có thể dùng
`--skip-visual` để giữ dữ liệu OCR hiện có. Nếu sửa transcript gốc trong `transcripts/`, dùng
`--force-refetch` để preprocess lại trước khi chia chunk.

- Pipeline lấy ID playlist từ `metadata.json` do crawler ghi. Pipeline chỉ bỏ qua chia chunk khi
  SHA-256 của transcript khớp và artifact của strategy đang dùng chứa cùng tập ID chunk với Chroma.
  Chunk mới và chunk hiện hành đều được gộp OCR trước khi cập nhật Chroma.
- Với bản ghi Chroma thiếu ID playlist, pipeline đối chiếu ID chunk kiểu cũ, filename và URL video
  với metadata của crawler. Nếu có dấu hiệu bản ghi thuộc nguồn đang làm mới mà thiếu thông tin
  xác minh, hãy sửa metadata từ nguồn đã kiểm chứng hoặc xây dựng lại chỉ mục từ transcript hiện tại
  trước khi mở phục vụ.
- Pipeline tạo artifact tạm, ghi vectors mới và thay artifact trước khi xóa các ID cũ của nguồn đã làm
  mới. Transcript rỗng hoặc lỗi ghi giữ lại kết quả trước đó.
- `--skip-transcript` chỉ tái sử dụng artifact khi đầy đủ nguồn và hash khớp với các file
  `processed_transcripts/` hiện tại, kể cả khi Chroma trống hoặc pipeline chọn `semantic_chunks.json`.
  Nếu thiếu hash, thiếu nguồn hoặc Chroma còn chunk từ lần cập nhật trước, chạy lại pipeline đầy đủ
  (bỏ `--skip-transcript`) để tạo lại artifact và thay các chunk cũ.
- Dừng các tiến trình phục vụ RAG khi cập nhật Chroma cục bộ và chạy một pipeline tại một thời điểm.
  Nếu tiến trình bị ngắt, chạy lại thành công trước khi mở phục vụ.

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
2. Đặt `SEMANTIC_CACHE_ENABLED=false` trước khi khởi động lại tất cả tiến trình API trỏ tới cùng
   `PUQ_VECTOR_DB_DIR`. Cấu hình này tắt tra cứu câu trả lời đã cache và việc nạp lại cache từ lịch sử
   khi khởi động.
3. Kiểm tra nội dung và trích dẫn mới sau khi tiến trình đã mở chỉ mục dense mới và dựng lại BM25 từ
   Chroma. Giữ semantic cache tắt sau khi mở lại chat, cho đến khi triển khai namespace cache theo
   phiên bản corpus.

Nếu thay đổi schema metadata của chunk/video, cần kiểm tra:

- `src/retrieval/`;
- `src/rag_core/agents/tutor.py`;
- backend stream context;
- frontend citation renderer.
