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
- **`data_loader/video_downloader.py`**: Tải tệp MP4 theo ID video bằng yt-dlp và đọc mốc trình chiếu bằng ffprobe.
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

# Bỏ qua tải video và trích xuất hình ảnh mới
python -m src.data_pipeline.data_loader.pipeline --skip-visual

# Xem trạng thái tiến độ của các playlist
python -m src.data_pipeline.data_loader.pipeline --status
```

Khi chạy theo `config.yaml`, pipeline tiếp tục với các playlist còn lại nếu một playlist gặp lỗi và
trả mã thoát khác 0 sau khi xử lý xong.

### 3. Làm mới transcript đã index

Lưu bản transcript đã chỉnh sửa vào `processed_transcripts/<video_id>.txt` trong thư mục playlist.
Chạy lại pipeline cho playlist đó. Tránh dùng `--force-refetch` vì bước tiền xử lý có thể ghi đè bản
chỉnh sửa. Viết mỗi đoạn trên một dòng theo định dạng `H:MM:SS - H:MM:SS, nội dung`. Có thể dùng
`--skip-visual` khi dữ liệu OCR hiện có vẫn đủ để gộp vào các chunk thay thế. Giữ tệp
`<video_id>.mp4` và OCR `<video_id>.json` với chỉ số frame. Cài `ffprobe` trên `PATH` nếu chạy ngoài
Docker để pipeline đối chiếu mốc trình chiếu của các frame OCR. Trích xuất keyframe yêu cầu nhịp frame
cố định.
Khi cả playlist không cần chia lại chunk, lệnh chạy đầy đủ vẫn có thể bổ sung OCR cho các video đã
index transcript nhưng chưa có OCR. Với `--skip-visual`, video không đổi giữ nguyên chunk mà không đọc
video. Nếu lần chạy cần xóa chunk đã có OCR, bản thay thế phải tái tạo đúng nội dung OCR đã xác minh
cho cùng video và cùng khoảng thời gian. Chunk đã xuất bản chỉ lưu nội dung OCR đã gộp. Nếu thay đổi mốc thời gian,
nội dung trùng nhau không xác nhận đủ các frame gốc. Khi không xác minh được bản thay thế, pipeline
giữ corpus cũ và yêu cầu tạo lại OCR trong chỉ mục mới.

Nếu thiếu dữ liệu OCR đã xác minh, khôi phục dữ liệu ở `PUQ_DATA_EXTRACTION_DIR` hoặc tạo lại OCR trước
khi thay chỉ mục. Với dữ liệu cũ chỉ có tên bài học, giữ các tệp cũ và chọn thư mục trống cho
`PUQ_VIDEOS_DIR` và `PUQ_DATA_EXTRACTION_DIR`. Chạy lại pipeline không dùng `--skip-visual` để tải
video theo ID, đọc mốc trình chiếu từ đúng tệp và tạo lại keyframe cùng OCR. Video thiếu dữ liệu hình
ảnh vẫn có thể cập nhật transcript khi chưa có OCR đã xuất bản cần thay thế.

- Pipeline lấy ID playlist từ `metadata.json` do crawler ghi. Pipeline tái sử dụng chunk khi URL
  video và SHA-256 của transcript khớp, cùng với tập ID chunk của phiên bản đó trong Chroma. Khi
  lần bổ sung OCR bị gián đoạn, pipeline cũng có thể xác minh cặp chunk trước và sau khi gộp OCR.
  Khi có transcript cần cập nhật, pipeline chỉ đọc hoặc tạo OCR cho các video cần tạo lại chunk.
- Khi playlist đổi tên, crawler giữ thư mục cũ theo ID trong `metadata.json`. Nếu nhiều thư mục
  cùng khai báo ID đó, crawler liệt kê các đường dẫn và dừng để người vận hành xác minh nguồn.
- Pipeline dừng nếu không xác minh được playlist sở hữu dữ liệu đã xuất bản hoặc nếu video dùng chung
  còn phiên bản khác trong một playlist khác. Khôi phục các transcript đã xử lý còn thiếu và đối chiếu
  bản transcript của video dùng chung ở các playlist liên quan. Nếu cần xây dựng lại, trước tiên giữ
  corpus cũ và ghi danh sách cặp ID playlist, ID video, cùng các khoảng thời gian và nội dung OCR đã
  phục vụ. Đối chiếu với metadata nguồn nếu
  bản ghi cũ thiếu ID. Chọn thư mục trống qua `PUQ_VECTOR_DB_DIR` và `PUQ_CHUNKS_DIR`, rồi chạy đầy đủ
  các playlist từ transcript đã xác minh cùng dữ liệu OCR tương ứng. So sánh danh sách nguồn trong
  Chroma mới với danh sách đã ghi. Đối chiếu cả độ bao phủ của các khoảng OCR và thứ tự nội dung trong
  từng khoảng, rồi khôi phục dữ liệu còn thiếu trước khi chuyển API.
- Pipeline tạo artifact tạm, ghi vectors mới và thay artifact trước khi xóa các ID cũ của nguồn đã làm
  mới. Transcript rỗng hoặc không hợp lệ làm lần cập nhật dừng trước khi thay chỉ mục.
- `--skip-transcript` vẫn chạy crawler và đọc các transcript đã xử lý. Chế độ này bỏ qua tiền xử lý
  và chia chunk khi artifact thuộc đúng playlist, URL video và hash khớp với nguồn hiện tại và tập
  ID chunk khớp hoàn toàn với Chroma. Pipeline dùng file của strategy đã cấu hình, hoặc
  `chunks_recursive.json` nếu dùng `semantic` và chỉ mục chỉ có chunk `recursive`. Nếu file được
  chọn chưa có, pipeline thử `semantic_chunks.json`. Dùng thêm `--skip-visual` để chỉ xác minh kết
  quả đã index sau bước crawl. Khi Chroma trống hoặc dữ liệu thiếu hay lệch phiên bản, bỏ
  `--skip-transcript` để tạo lại chunk từ transcript đã xử lý.
- Dừng các tiến trình phục vụ RAG khi cập nhật Chroma cục bộ và chạy một pipeline tại một thời điểm.
  Giữ nguyên các transcript trong khi pipeline đang chạy. Nếu tiến trình bị ngắt, chạy lại thành công
  trước khi mở phục vụ.

## 🛡️ Cơ chế an toàn (Safety)

- **Backup**. Pipeline sao lưu tệp chunk ở các bước chia và gộp vào `artifacts/backups/` trừ khi dùng
  `--no-backup`. Sao lưu Chroma riêng trước khi cập nhật chỉ mục.
- **State Management**. Dùng `--status` để xem trạng thái ghi nhận của từng bước. Sau khi bị gián đoạn,
  chạy lại theo hướng dẫn làm mới transcript ở trên.
- **Ghi transcript**. Pipeline ghi xong tệp UTF-8 tạm trong cùng thư mục rồi mới công bố bản gốc hoặc bản đã xử lý bằng thao tác nguyên tử. Khi YouTube API trả nội dung rỗng, pipeline thử Whisper. Kết quả Whisper rỗng không được ghi. Trên Windows, pipeline thử lại tối đa hai lần khi thao tác thay thế gặp lỗi chia sẻ tệp.
- **Làm mới transcript**. `--force-refetch` chạy lại bước tiền xử lý và thử lấy lại bằng Whisper khi bản gốc bị lỗi. Khi sửa chính tả thất bại hoặc kết quả bị từ chối, pipeline giữ tệp đã xử lý hiện có và chỉ ghi bản dự phòng nếu đích chưa tồn tại.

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

1. Dừng API khi cập nhật Chroma và chặn lưu lượng chat trong suốt quá trình chuyển đổi. Nếu lần chạy
   trước bị ngắt, chạy lại pipeline đầy đủ để xử lý các phiên bản chunk còn sót.
2. Đặt `SEMANTIC_CACHE_ENABLED=false` trong cấu hình dùng để khởi chạy API và trỏ tất cả tiến trình
   API tới chỉ mục vừa cập nhật. Với Docker Compose, đặt chỉ mục dưới thư mục dùng chung `./artifacts`.
   Ví dụ, chạy pipeline ở thư mục gốc với `PUQ_VECTOR_DB_DIR=artifacts/corpus-v2` và dùng cùng giá trị
   tương đối trong `.env` của Compose. Container sẽ đọc `/app/artifacts/corpus-v2`. Kiểm tra biến
   môi trường của shell dùng để chạy Compose và tạo lại container API sau khi Redis đã sẵn sàng.
   Với GPU, thay profile `cpu` và service `api-cpu` bằng `gpu` và `api-gpu`.

   ```bash
   docker compose --profile cpu up -d --force-recreate --no-deps api-cpu
   ```

3. Kiểm tra cấu hình và dữ liệu thực tế trong từng container API trước khi cho phép lưu lượng chat.
   Thay đường dẫn ví dụ bằng đường dẫn trong container của chỉ mục vừa cập nhật.

   ```bash
   docker compose --profile cpu exec -T api-cpu python - <<'PY'
   from pathlib import Path

   from chromadb import PersistentClient
   from backend.app.core.config import settings
   from src.shared.config import get_path

   index = Path(get_path("vector_db_dir")).resolve()
   assert settings.SEMANTIC_CACHE_ENABLED is False
   assert index == Path("/app/artifacts/corpus-v2"), index
   assert (index / "chroma.sqlite3").is_file(), index
   rows = PersistentClient(path=str(index)).get_collection("langchain").get(include=["metadatas"])
   assert rows["ids"], "Chỉ mục trống"
   for source in sorted({
       (row.get("playlist") or "", row.get("filename") or "", row.get("transcript_sha256") or "")
       for row in rows["metadatas"]
   }):
       print(*source)
   for interval in sorted({
       (row.get("playlist") or "", row.get("filename") or "", row.get("start_timestamp") or "",
        row.get("end_timestamp") or "", row["ocr_content"])
       for row in rows["metadatas"] if row.get("ocr_content")
   }):
       print(repr(interval))
   PY
   ```

4. Với API chạy trực tiếp trên máy chủ, chạy đoạn Python bằng `python -` trong cùng thư mục làm việc
   và môi trường với API, dùng đường dẫn tuyệt đối của chỉ mục trên máy chủ. Đối chiếu các cặp
   playlist và video với phạm vi dự kiến, kiểm tra hash của transcript đã chỉnh sửa và so sánh các
   khoảng OCR với bản ghi từ corpus cũ. Xác nhận truy xuất và trích dẫn từ chỉ mục dense và BM25 mới
   trước khi mở lại chat.
   Giữ semantic cache tắt cho đến khi triển khai namespace cache theo phiên bản corpus.

Nếu thay đổi schema metadata của chunk/video, cần kiểm tra:

- `src/retrieval/`;
- `src/rag_core/agents/tutor.py`;
- backend stream context;
- frontend citation renderer.
