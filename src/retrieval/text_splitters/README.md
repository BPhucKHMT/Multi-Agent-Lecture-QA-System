# Chunking Configuration Guide

## Overview

Chọn strategy qua `pipeline.chunk_strategy` trong `config.yaml`. Cấu hình mặc định của dự án dùng `timestamp_150_50`.

## Available Strategies

| Strategy | Description | Use Case |
|----------|-------------|----------|
| `recursive` | RecursiveCharacterTextSplitter (700 chars, 100 overlap) | Baseline, nhanh, không cần API |
| `timestamp_150_50` | Sliding window 150 giây, overlap 50 giây | Lecture QA, ổn định theo thời gian |
| `timestamp_90_30` | Sliding window 90 giây, overlap 30 giây | Các khóa học ngắn, query cục bộ |
| `semantic` | Semantic boundary detection dựa trên embedding | Khi cần chunk theo ngữ nghĩa |

## Output

Mỗi strategy ghi `artifacts/chunks/<playlist>/chunks_<strategy>.json`. Có thể đổi thư mục gốc bằng `PUQ_CHUNKS_DIR`. Gộp OCR, index và backup dùng cùng file chunks đã chọn.

Khi tái sử dụng chunks với `--skip-transcript`, pipeline ưu tiên file của strategy đã cấu hình và đọc `semantic_chunks.json` nếu file đó chưa có.

### Metadata fields

- **Common**: `playlist`, `video_url`, `filename`, `title`, `chunk_id`, `start_timestamp`, `end_timestamp`
- **Recursive**: `chunk_strategy="recursive"`
- **Timestamp**: `chunk_strategy="timestamp_150_50"`, `window_seconds`, `overlap_seconds`, `start_seconds`, `end_seconds`

## Running Pipeline

```bash
# Run chunking
python -m src.data_pipeline.data_loader.file_loader

# Hoặc chạy full pipeline
python -m src.data_pipeline.data_loader.pipeline
```

Lệnh chunk riêng không ghi đè artifact đã được pipeline quản lý. Dùng lệnh pipeline để cập nhật
artifact đó hoặc đặt `PUQ_CHUNKS_DIR` sang thư mục khác để xuất chunks riêng.

## Development

Thêm strategy mới:

1. Tạo class mới kế thừa `BaseChunker` trong `src/retrieval/text_splitters/chunker.py`
2. Implement method `chunk(self, documents, output_dir) -> List[dict]`
3. Thêm logic trong `TranscriptChunker.__init__()` để xử lý strategy mới
4. Test với `test_chunker.py`

## Notes

- Nếu strategy không tồn tại, hệ thống sẽ fallback về `recursive` và in warning.
