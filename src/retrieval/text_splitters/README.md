# Chunking Configuration Guide

## Overview

Chọn strategy qua `pipeline.chunk_strategy` trong `config.yaml`. Cấu hình mặc định của dự án dùng `timestamp_150_50`.

## Available Strategies

| Strategy | Description | Use Case |
|----------|-------------|----------|
| `recursive` | Chia đệ quy theo dấu phân cách, giữ vị trí trong transcript (700 ký tự, overlap 100) | Baseline, nhanh, không cần API |
| `timestamp_150_50` | Sliding window 150 giây, overlap 50 giây | Lecture QA, ổn định theo thời gian |
| `timestamp_90_30` | Sliding window 90 giây, overlap 30 giây | Các khóa học ngắn, query cục bộ |
| `semantic` | Semantic boundary detection dựa trên embedding | Khi cần chunk theo ngữ nghĩa |

## Output

Mỗi strategy ghi `artifacts/chunks/<playlist>/chunks_<strategy>.json`. Có thể đổi thư mục gốc bằng `PUQ_CHUNKS_DIR`.

Xem [hướng dẫn làm mới transcript](../../data_pipeline/README.md#3-làm-mới-transcript-đã-index) để biết cách pipeline chọn và xác minh artifact khi tái sử dụng chunk.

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
4. Bổ sung kiểm thử đường đi từ transcript đến chunk trong [test_pipeline_chunk_paths.py](../../../tests/data_pipeline/data_loader/test_pipeline_chunk_paths.py)

## Notes

- Nếu strategy không tồn tại, hệ thống sẽ fallback về `recursive` và in warning.
