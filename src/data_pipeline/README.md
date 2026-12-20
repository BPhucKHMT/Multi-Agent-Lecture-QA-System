# Data Pipeline Module

This module collects, processes, and enriches YouTube lecture data for ingestion into the RAG system. It combines both audio information (Transcript) and visual information (OCR from lecture slides).

## Workflow Architecture (8 Steps)

The system uses a Parallel-then-Merge model:

```
Branch A: Transcript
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
                                              Branch B: Visual (Visual Extraction)
```

## Module Components

- **`data_loader/pipeline.py`**: Main entry point. Coordinates all 8 steps.
- **`data_loader/coordinator.py`**: Manages YouTube API, fetches playlist info and transcripts (API/Whisper).
- **`data_loader/video_downloader.py`**: Downloads MP4 files by video ID via yt-dlp and reads presentation timestamps via ffprobe.
- **`data_loader/scene_detector.py`**: Uses AI (TransNetV2) to detect slide transitions.
- **`data_loader/keyframe_extractor.py`**: Extracts representative frames from each scene.
- **`data_loader/ocr_processor.py`**: Uses EasyOCR to read slide text and assign timestamps.
- **`combine_content.py`**: Merge logic that attaches OCR text to each transcript segment's metadata.
- **`data_loader/pipeline_state.py`**: Manages step progress (Status) and backups (Backup).
- **`data_loader/utils.py`**: Dynamic path and configuration utilities.

## Operations Guide

### 1. Configuration
Open `config.yaml` at the project root to add playlists:
```yaml
playlists:
  - url: "https://www.youtube.com/playlist?list=..."
    enabled: true
```

### 2. Run the Pipeline
All commands run through the `pipeline` module:

```bash
# Run all 8 steps for all enabled playlists
python -m src.data_pipeline.data_loader.pipeline

# Run a single playlist by ID or YouTube URL
python -m src.data_pipeline.data_loader.pipeline --playlist "PLb62OySGqC9wDaL2dnF_5J8f49e_YNi2f"

# Skip video download and new visual extraction
python -m src.data_pipeline.data_loader.pipeline --skip-visual

# View progress status for playlists
python -m src.data_pipeline.data_loader.pipeline --status
```

When running from `config.yaml`, the pipeline continues with remaining playlists if one fails and exits non-zero after processing all of them.

### 3. Refresh Indexed Transcripts

Save the edited transcript to `processed_transcripts/<video_id>.txt` in the playlist directory.
Re-run the pipeline for that playlist. Avoid `--force-refetch` because preprocessing may overwrite your edits. Write each segment on one line in the format `H:MM:SS - H:MM:SS, content`. You may pass `--skip-visual` when existing OCR data is still sufficient to merge into the replacement chunks. Keep `<video_id>.mp4` and the OCR `<video_id>.json` with frame indices. Install `ffprobe` on `PATH` when running outside Docker so the pipeline can cross-check presentation timestamps of OCR frames. Keyframe extraction requires a constant frame rate.

When a playlist does not need re-chunking, a full run can still add OCR for videos whose transcript is already indexed without OCR. With `--skip-visual`, unchanged videos keep their chunks without reading the video file. If a run needs to delete chunks that already contain OCR, the replacement must reproduce the exact verified OCR content for the same video and time intervals. Published chunks only store merged OCR content. If timestamps change, matching text alone does not confirm all original frames are present. When replacement cannot be verified, the pipeline keeps the old corpus and requires regenerating OCR in a new index.

If verified OCR data is missing, restore it in `PUQ_DATA_EXTRACTION_DIR` or regenerate OCR before replacing the index. For legacy data containing only lecture names, keep the old files and point `PUQ_VIDEOS_DIR` and `PUQ_DATA_EXTRACTION_DIR` to empty directories. Re-run the pipeline without `--skip-visual` to download videos by ID, read presentation timestamps from the right file, and regenerate keyframes and OCR. Videos without visual data can still update transcripts when no published OCR needs replacement.

- The pipeline reads playlist IDs from `metadata.json` written by the crawler. It reuses chunks when the video URL and transcript SHA-256 match, along with the chunk ID set for that version in Chroma. When an OCR backfill is interrupted, the pipeline can also verify the chunk pair before and after OCR merging. When transcripts need updates, the pipeline only reads or generates OCR for videos that require re-chunking.
- When a playlist is renamed, the crawler keeps the old directory according to the ID in `metadata.json`. If multiple directories declare the same ID, the crawler lists the paths and stops so the operator can verify the source.
- The pipeline stops if it cannot verify which playlist owns published data or if a shared video has another version in another playlist. Restore missing processed transcripts and compare the shared video's transcripts across related playlists. If a rebuild is needed, first preserve the old corpus and record the list of playlist IDs, video IDs, time intervals, and served OCR content. Cross-check against source metadata if legacy records lack IDs. Select empty directories via `PUQ_VECTOR_DB_DIR` and `PUQ_CHUNKS_DIR`, then run all playlists from verified transcripts and matching OCR data. Compare the source list in the new Chroma index against the recorded list. Verify both OCR interval coverage and content ordering inside each interval, then restore any missing data before cutting over the API.
- The pipeline builds temporary artifacts, writes new vectors, and replaces artifacts before deleting old IDs for the refreshed source. Empty or invalid transcripts stop the update before replacing the index.
- `--skip-transcript` still runs the crawler and reads processed transcripts. It skips preprocessing and chunking when the artifact belongs to the right playlist, the video URL and hash match the current source, and the chunk ID set matches Chroma exactly. The pipeline uses the configured strategy file, or `chunks_recursive.json` if `semantic` is configured and the index only contains `recursive` chunks. If the selected file is missing, it falls back to `semantic_chunks.json`. Add `--skip-visual` to only verify the indexed result after crawling. When Chroma is empty, data is missing, or versions drift, omit `--skip-transcript` to rebuild chunks from processed transcripts.
- Stop processes serving RAG while updating Chroma locally and run only one pipeline instance at a time. Keep transcripts unchanged while the pipeline is running. If interrupted, complete a successful re-run before reopening service.

## Safety Mechanisms

- **Backup**. The pipeline backs up chunk files during splitting and merging into `artifacts/backups/` unless `--no-backup` is passed. Back up Chroma separately before updating the index.
- **State Management**. Use `--status` to check recorded status per step. After an interruption, re-run following the transcript refresh instructions above.
- **Transcript Writes**. The pipeline writes a temporary UTF-8 file in the same directory before atomically publishing the raw or processed copy. When the YouTube API returns empty content, it tries Whisper. Empty Whisper output is not written. On Windows, it retries up to two times on file-sharing replacement errors.
- **Transcript Refresh**. `--force-refetch` reruns preprocessing and retries Whisper when the raw copy fails. When spelling correction fails or output is rejected, the pipeline keeps the existing processed file and writes a fallback only if the destination does not exist.

## Technical Notes

- **GPU Acceleration**: OCR (Step 6) and Scene Detection (Step 5) automatically use CUDA when a GPU is available. On CPU, processing takes roughly 5–10x longer.
- **YouTube Blocking**: If YouTube blocks your IP (often in Step 1 or Step 4), the system logs the error and pauses. Use a proxy or wait 24 hours before retrying.

## Link to Runtime RAG

Pipeline output is used by the backend/AI engine at runtime:

```txt
artifacts/data + artifacts/chunks
  ↓
Embedding/indexing
  ↓
artifacts/database_semantic
  ↓
src/retrieval
  ↓
Tutor agent in src/rag_core
```

### Cut Over the API to an Updated Corpus

1. Stop the API while updating Chroma and block chat traffic throughout the cutover. If a previous run was interrupted, re-run the full pipeline to clean up leftover chunk versions.
2. Set `SEMANTIC_CACHE_ENABLED=false` in the config used to launch the API and point all API processes to the updated index. For Docker Compose, place the index under the shared `./artifacts` directory. For example, run the pipeline at the root with `PUQ_VECTOR_DB_DIR=artifacts/corpus-v2` and use the same relative value in Compose's `.env`. The container will read `/app/artifacts/corpus-v2`. Verify the shell environment used to run Compose and recreate the API container after Redis is ready. For GPU, replace profile `cpu` and service `api-cpu` with `gpu` and `api-gpu`.

   ```bash
   docker compose --profile cpu up -d --force-recreate --no-deps api-cpu
   ```

3. Verify the actual config and data inside each API container before allowing chat traffic. Replace the example path with the container path of the updated index.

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
   assert rows["ids"], "Index is empty"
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

4. For a host-run API, run the Python snippet with `python -` in the same working directory and environment as the API, using the absolute index path on the host. Compare playlist/video pairs against the expected scope, verify edited transcript hashes, and compare OCR intervals against records from the old corpus. Confirm retrieval and citations from both dense and BM25 indices before reopening chat. Keep semantic cache disabled until corpus-versioned cache namespaces are implemented.

If you change the chunk/video metadata schema, check:

- `src/retrieval/`;
- `src/rag_core/agents/tutor.py`;
- backend stream context;
- frontend citation renderer.
