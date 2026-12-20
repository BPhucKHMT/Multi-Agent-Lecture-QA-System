# Chunking Configuration Guide

## Overview

Select the strategy via `pipeline.chunk_strategy` in `config.yaml`. The default project configuration uses `timestamp_150_50`.

## Available Strategies

| Strategy | Description | Use Case |
|----------|-------------|----------|
| `recursive` | Recursive splitting by separators while preserving transcript positions (700 chars, 100 overlap) | Baseline, fast, no API required |
| `timestamp_150_50` | 150-second sliding window, 50-second overlap | Lecture QA, temporally stable |
| `timestamp_90_30` | 90-second sliding window, 30-second overlap | Short courses, localized queries |
| `semantic` | Embedding-based semantic boundary detection | When semantic chunking is needed |

## Output

Each strategy writes `artifacts/chunks/<playlist>/chunks_<strategy>.json`. Override the root directory via `PUQ_CHUNKS_DIR`.

See the [transcript refresh guide](../../data_pipeline/README.md#3-refresh-indexed-transcripts) for how the pipeline selects and verifies artifacts when reusing chunks.

### Metadata Fields

- **Common**: `playlist`, `video_url`, `filename`, `title`, `chunk_id`, `start_timestamp`, `end_timestamp`
- **Recursive**: `chunk_strategy="recursive"`
- **Timestamp**: `chunk_strategy="timestamp_150_50"`, `window_seconds`, `overlap_seconds`, `start_seconds`, `end_seconds`

## Running the Pipeline

```bash
# Run chunking
python -m src.data_pipeline.data_loader.file_loader

# Or run the full pipeline
python -m src.data_pipeline.data_loader.pipeline
```

The standalone chunking command does not overwrite artifacts managed by the pipeline. Use the pipeline command to update those artifacts, or set `PUQ_CHUNKS_DIR` to another directory to export chunks separately.

## Development

To add a new strategy:

1. Create a new class inheriting `BaseChunker` in `src/retrieval/text_splitters/chunker.py`
2. Implement `chunk(self, documents, output_dir) -> List[dict]`
3. Add logic in `TranscriptChunker.__init__()` to handle the new strategy
4. Add transcript-to-chunk tests in [test_pipeline_chunk_paths.py](../../../tests/data_pipeline/data_loader/test_pipeline_chunk_paths.py)

## Notes

- If the strategy does not exist, the system falls back to `recursive` and logs a warning.
