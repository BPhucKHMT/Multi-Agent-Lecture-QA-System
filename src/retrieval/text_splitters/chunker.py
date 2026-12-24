import os
import json
import re
from collections import deque
from pathlib import Path
from typing import List, Any
from dotenv import load_dotenv
from langchain_core.documents import Document

from src.data_pipeline.data_loader.utils import load_config


def load_chunk_config() -> tuple[str, dict]:
    """Load config and normalize the strategy name used for chunk files."""
    try:
        config = load_config().get("pipeline", {})
        strategy = config.get("chunk_strategy", "recursive")
    except Exception as e:
        print(f"[WARN] Unable to read config.yaml, using recursive: {e}")
        return "recursive", {}

    if strategy.startswith("timestamp"):
        parts = strategy.split("_")
        window, overlap = (int(parts[1]), int(parts[2])) if len(parts) >= 3 else (150, 50)
        strategy = f"timestamp_{window}_{overlap}"
    elif strategy not in ("recursive", "semantic"):
        print(f"[WARN] Unknown chunk strategy '{strategy}', falling back to recursive")
        strategy = "recursive"
    return strategy, config


def chunk_output_path(output_dir: str, strategy: str) -> Path:
    """Return the canonical chunk file path for a strategy."""
    return Path(output_dir) / f"chunks_{strategy}.json"


# Timestamp utility (copied from experiments/src/time_utils.py)
def timestamp_to_seconds(timestamp: Any) -> int:
    """Convert timestamp string (HH:MM:SS or MM:SS) to seconds."""
    if timestamp in (None, ""):
        return 0
    if isinstance(timestamp, (int, float)):
        return int(timestamp)

    parts = [int(part) for part in str(timestamp).strip().split(":")]
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return hours * 3600 + minutes * 60 + seconds
    if len(parts) == 2:
        minutes, seconds = parts
        return minutes * 60 + seconds
    return parts[0]


def caption_bounds(positions: list[dict]) -> tuple[str | None, str | None]:
    if not positions:
        return None, None
    first = min(positions, key=lambda row: timestamp_to_seconds(row["start"]))
    last = max(positions, key=lambda row: timestamp_to_seconds(row["end"]))
    return first["start"], last["end"]


def verified_offsets(full_text: str, chunks: list[str]) -> list[tuple[int, int]]:
    offsets = []
    end = 0
    for chunk in chunks:
        if not chunk.strip():
            raise ValueError("Chunk contains no text")
        pattern = re.compile(r"\s+".join(re.escape(word) for word in chunk.split()))
        boundary = end
        while boundary < len(full_text) and full_text[boundary].isspace():
            boundary += 1
        match = pattern.match(full_text, boundary)
        if not match:
            raise ValueError("Unable to verify chunk position in transcript")
        end = match.end()
        offsets.append(match.span())
    if full_text[end:].strip():
        raise ValueError("Chunks do not cover the full transcript")
    return offsets


def seconds_to_timestamp(value: int) -> str:
    """Convert seconds to timestamp string (MM:SS or HH:MM:SS)."""
    hours, remainder = divmod(value, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


# ==========================================================
# Base Chunker
# ==========================================================
class BaseChunker:
    """Base class for all chunking strategies."""

    strategy: str

    def chunk(self, documents: List[dict], output_dir: str) -> List[dict]:
        """Chunk documents and return list of chunk dicts."""
        raise NotImplementedError

    def output_path(self, output_dir: str) -> Path:
        return chunk_output_path(output_dir, self.strategy)

    def _save_chunks(self, all_chunks: List[dict], output_dir: str):
        """Save chunks to JSON file with strategy-specific filename."""
        output_path = self.output_path(output_dir)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with output_path.open("w", encoding="utf-8") as f:
            json.dump([
                {"page_content": chunk.page_content, "metadata": chunk.metadata}
                for chunk in all_chunks
            ], f, ensure_ascii=False, indent=4)

        print(f"Saved {len(all_chunks)} chunks to {output_path} (strategy: {self.strategy})")


# ==========================================================
# Recursive Chunker (Baseline)
# ==========================================================
class RecursiveChunker(BaseChunker):
    """Recursively split by separators while preserving transcript offsets."""

    strategy = "recursive"

    def __init__(self, chunk_size: int = 700, chunk_overlap: int = 100):
        if not 0 <= chunk_overlap <= chunk_size or chunk_size < 1:
            raise ValueError("Invalid chunk size or overlap")
        self.size = chunk_size
        self.overlap = chunk_overlap

    def split_spans(self, text: str) -> list[tuple[int, int]]:
        def trim(first, last):
            part = text[first:last]
            if part.strip():
                yield first + len(part) - len(part.lstrip()), first + len(part.rstrip())

        def merge(parts):
            window = deque()
            for first, last in parts:
                if window and last - window[0][0] > self.size:
                    yield from trim(window[0][0], window[-1][1])
                    while window and (first - window[0][0] > self.overlap or last - window[0][0] > self.size):
                        window.popleft()
                window.append((first, last))
            if window:
                yield from trim(window[0][0], window[-1][1])

        def split(first, last, separators):
            if first == last:
                return
            for index, separator in enumerate(separators):
                if not separator:
                    starts = range(first, last)
                    break
                matches = list(re.compile(re.escape(separator)).finditer(text, first, last))
                if matches:
                    starts = [first, *(match.start() for match in matches if match.start() > first)]
                    break
            pending = []
            ends = list(starts[1:]) + [last]
            for left, right in zip(starts, ends, strict=True):
                if right - left < self.size or not separator:
                    pending.append((left, right))
                else:
                    yield from merge(pending)
                    pending.clear()
                    yield from split(left, right, separators[index + 1:])
            yield from merge(pending)

        return list(split(0, len(text), ("\n\n", "\n", ". ", " ", "")))

    def chunk(self, documents: List[dict], output_dir: str) -> List[dict]:
        all_chunks = []

        for item in documents:
            full_text = item["full_text"]
            position_map = item["position_map"]
            playlist = item["playlist"]
            filename = item["filename"]
            title = item["title"]
            url = item["url"]

            for i, (start_index, end_index) in enumerate(self.split_spans(full_text)):

                matched_ts = [
                    pos for pos in position_map
                    if pos["pos_end"] > start_index and pos["pos_start"] < end_index
                ]
                first, last = caption_bounds(matched_ts)

                metadata = {
                    "playlist": playlist,
                    "video_url": url,
                    "filename": filename,
                    "title": title,
                    "chunk_id": i,
                    "chunk_strategy": self.strategy,
                    "start_timestamp": first,
                    "end_timestamp": last,
                }

                doc = Document(page_content=full_text[start_index:end_index], metadata=metadata)
                all_chunks.append(doc)

        self._save_chunks(all_chunks, output_dir)
        return all_chunks


# ==========================================================
# Timestamp Chunker
# ==========================================================
class TimestampChunker(BaseChunker):
    """Timestamp-based sliding window chunking."""

    def __init__(self, window_seconds: int = 150, overlap_seconds: int = 50):
        self.window = window_seconds
        self.overlap = overlap_seconds
        self.strategy = f"timestamp_{self.window}_{self.overlap}"

    def chunk(self, documents: List[dict], output_dir: str) -> List[dict]:
        all_chunks = []

        for item in documents:
            position_map = item["position_map"]
            playlist = item["playlist"]
            filename = item["filename"]
            title = item["title"]
            url = item["url"]

            if not position_map:
                continue

            # Convert timestamps to seconds and sort
            segments = []
            for seg in position_map:
                start_sec = timestamp_to_seconds(seg["start"])
                end_sec = timestamp_to_seconds(seg["end"])
                if end_sec >= start_sec:
                    segments.append({
                        "start_sec": start_sec,
                        "end_sec": end_sec,
                        "start": seg["start"],
                        "end": seg["end"],
                        "text": seg["text"]
                    })

            if not segments:
                continue

            # Sort by start time
            segments.sort(key=lambda s: s["start_sec"])

            # Get video time bounds
            video_start = min(seg["start_sec"] for seg in segments)
            video_stop = max(seg["end_sec"] + (seg["start_sec"] == seg["end_sec"]) for seg in segments)

            # Sliding window
            stride = self.window - self.overlap
            window_chunks = []
            chunk_id = 0
            start = video_start

            while start < video_stop:
                end = min(start + self.window, video_stop)

                # Find segments that overlap with this window
                window_segments = [
                    seg for seg in segments
                    if seg["start_sec"] < end and (
                        seg["end_sec"] > start or seg["start_sec"] == seg["end_sec"] == start
                    )
                ]

                if window_segments:
                    # Concatenate text
                    chunk_text = " ".join(seg["text"] for seg in window_segments)
                    last = max(window_segments, key=lambda seg: seg["end_sec"])

                    metadata = {
                        "playlist": playlist,
                        "video_url": url,
                        "filename": filename,
                        "title": title,
                        "chunk_id": chunk_id,
                        "chunk_strategy": self.strategy,
                        "start_timestamp": window_segments[0]["start"],
                        "end_timestamp": last["end"],
                        "start_seconds": window_segments[0]["start_sec"],
                        "end_seconds": last["end_sec"],
                        "window_seconds": self.window,
                        "overlap_seconds": self.overlap
                    }

                    doc = Document(page_content=chunk_text, metadata=metadata)
                    window_chunks.append(doc)
                    chunk_id += 1

                start += stride

            all_chunks.extend(window_chunks)

        self._save_chunks(all_chunks, output_dir)
        return all_chunks


# ==========================================================
# Semantic Chunker (LangChain SemanticChunker)
# ==========================================================
class SemanticChunker(BaseChunker):
    """
    Semantic chunking using LangChain's SemanticChunker with embeddings.
    Splits text based on semantic similarity (embedding cosine distance).
    """

    strategy = "semantic"

    def __init__(self, embedding_provider: str = "openai", bge_model_path: str = None):
        """
        Args:
            embedding_provider: "openai" or "bge"
            bge_model_path: Path to finetuned BGE model (optional, only used when embedding_provider="bge")
        """
        self.embedding_provider = embedding_provider
        self.bge_model_path = bge_model_path
        self.text_splitter = self._create_splitter()

    def _create_splitter(self):
        """Create SemanticChunker with the configured embedding model."""
        from langchain_experimental.text_splitter import SemanticChunker

        load_dotenv()

        if self.embedding_provider == "openai":
            try:
                from langchain_openai import OpenAIEmbeddings

                api_key = os.getenv("myAPIKey") or os.getenv("OPENAI_API_KEY")
                if not api_key:
                    raise ValueError("Missing OpenAI API key (myAPIKey or OPENAI_API_KEY)")

                print(f"[SEMANTIC] Using OpenAI embeddings (text-embedding-3-large)")
                embeddings = OpenAIEmbeddings(
                    model="text-embedding-3-large",
                    api_key=api_key,
                    dimensions=3072,
                    chunk_size=256
                )
            except ImportError as e:
                raise ImportError(f"Missing langchain-openai: {e}. Install: pip install langchain-openai")
        else:
            # BGE finetuned model - use path from config or default
            model_path = self.bge_model_path or Path("experiments/runs/finetune/embedding/20260616-120132")

            if not Path(model_path).exists():
                print(f"[WARN] BGE model not found at {model_path}, falling back to OpenAI")
                return self._create_splitter("openai")

            try:
                from langchain_huggingface import HuggingFaceEmbeddings

                print(f"[SEMANTIC] Using BGE-M3 finetuned embeddings from: {model_path}")
                embeddings = HuggingFaceEmbeddings(
                    model_name=str(model_path),
                    model_kwargs={"device": "cpu"}
                )
            except ImportError as e:
                raise ImportError(f"Missing langchain-huggingface: {e}. Install: pip install langchain-huggingface")

        return SemanticChunker(
            embeddings=embeddings,
            buffer_size=1,
            breakpoint_threshold_type="percentile",
            breakpoint_threshold_amount=95
        )

    def chunk(self, documents: List[dict], output_dir: str) -> List[dict]:
        all_chunks = []

        for item in documents:
            full_text = item["full_text"]
            position_map = item["position_map"]
            playlist = item["playlist"]
            filename = item["filename"]
            title = item["title"]
            url = item["url"]

            # Create Document for SemanticChunker
            doc = Document(
                page_content=full_text,
                metadata={
                    "playlist": playlist,
                    "video_url": url,
                    "filename": filename,
                    "title": title
                }
            )

            # Split with SemanticChunker
            try:
                split_docs = self.text_splitter.split_documents([doc])
            except Exception as e:
                print(f"[ERR] Semantic chunking failed for {filename}: {e}")
                print(f"       Falling back to recursive chunker for this video.")
                # Fallback: use recursive chunker for this video
                offsets = RecursiveChunker().split_spans(full_text)
                split_docs = [
                    Document(page_content=full_text[first:last], metadata=doc.metadata)
                    for first, last in offsets
                ]
            else:
                offsets = verified_offsets(full_text, [chunk.page_content for chunk in split_docs])

            # Process each chunk: map timestamps
            for i, (chunk_doc, (start_idx, end_idx)) in enumerate(zip(split_docs, offsets, strict=True)):
                chunk_metadata = dict(chunk_doc.metadata)
                chunk_metadata.pop("start_index", None)

                # Find timestamps from position_map
                matched_ts = [
                    pos for pos in position_map
                    if pos["pos_end"] > start_idx and pos["pos_start"] < end_idx
                ]
                first, last = caption_bounds(matched_ts)

                # Update metadata
                chunk_metadata.update({
                    "chunk_id": i,
                    "chunk_strategy": self.strategy,
                    "start_timestamp": first,
                    "end_timestamp": last,
                })

                chunk_doc.metadata = chunk_metadata
                all_chunks.append(chunk_doc)

        self._save_chunks(all_chunks, output_dir)
        return all_chunks


# ==========================================================
# TranscriptChunker - Factory
# ==========================================================
class TranscriptChunker:
    """
    Factory class to select the chunking strategy from config.

    Config from config.yaml → pipeline section:
    - chunk_strategy: recursive | timestamp_150_50 | timestamp_90_30 | semantic
    - semantic_embedding_provider: openai | bge
    - bge_model_path: path to finetuned BGE model (optional)
    """

    def __init__(self, open_api_key: str = None):
        self.strategy, pipeline_config = load_chunk_config()
        self.semantic_provider = pipeline_config.get("semantic_embedding_provider", "openai")
        self.bge_model_path = pipeline_config.get("bge_model_path")

        self.open_api_key = open_api_key

        if self.strategy == "recursive":
            self.chunker = RecursiveChunker()
        elif self.strategy == "semantic":
            # Semantic chunker with embeddings
            print(f"[INFO] Using semantic chunking with {self.semantic_provider} embeddings")
            try:
                self.chunker = SemanticChunker(embedding_provider=self.semantic_provider, bge_model_path=self.bge_model_path)
            except Exception as e:
                print(f"[WARN] Failed to initialize SemanticChunker: {e}")
                print(f"       Falling back to recursive chunker")
                self.chunker = RecursiveChunker()
        else:
            _, window, overlap = self.strategy.split("_")
            self.chunker = TimestampChunker(window_seconds=int(window), overlap_seconds=int(overlap))

    def output_path(self, output_dir: str) -> Path:
        """Return the output path written by the active chunker."""
        return self.chunker.output_path(output_dir)

    def __call__(self, documents: List[dict], output_dir: str) -> List[dict]:
        return self.chunker.chunk(documents, output_dir)
