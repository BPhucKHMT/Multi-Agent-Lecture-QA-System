import json
import math
import re
from pathlib import Path
from difflib import SequenceMatcher
from typing import List, Dict, Any

# Constants
SIMILARITY_THRESHOLD = 0.85
MIN_OCR_LENGTH = 2
# Keep Vietnamese university watermark patterns because the lecture slides remain Vietnamese.
NOISE_PATTERNS = [
    "Trường Đại học Công nghệ Thông tin",
    "ĐHQG-HCM",
    "đhqg-hcm",
    "HCMCity University of Technology",
    "VNU-HCM",
]

def timestamp_to_seconds(ts: str) -> float:
    """Convert 'H:MM:SS', 'MM:SS', or 'H:MM:SS.ms' to seconds."""
    if not ts:
        return 0.0
    try:
        parts = ts.split(':')
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        elif len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(ts)
    except (ValueError, TypeError):
        return 0.0


def ocr_span(metadata):
    filename = metadata.get("filename")
    start = metadata.get("start_timestamp")
    end = metadata.get("end_timestamp")
    if not filename or not all(re.fullmatch(r"\d+(?::\d+){0,2}(?:\.\d+)?", str(ts)) for ts in (start, end)):
        return None
    start, end = timestamp_to_seconds(str(start)), timestamp_to_seconds(str(end))
    if math.isfinite(end) and start <= end:
        return filename, start, end

def clean_ocr_text(text: str) -> str:
    """Remove noise patterns, normalize whitespace, and filter OCR artifacts."""
    if not text:
        return ""
    
    # 1. Remove noise patterns (watermark, footer)
    for pattern in NOISE_PATTERNS:
        text = re.sub(re.escape(pattern), "", text, flags=re.IGNORECASE)
    
    # 2. Normalize whitespace
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    
    # 3. Filter overly short lines (typically OCR noise)
    filtered_lines = [l for l in lines if len(l) > 2]
    
    return '\n'.join(filtered_lines)

def is_subset_or_similar(text1: str, text2: str) -> bool:
    """
    Check whether text1 is a substring of text2 or the two texts are very similar.
    """
    if text1 in text2:
        return True
    
    ratio = SequenceMatcher(None, text1, text2).ratio()
    return ratio >= SIMILARITY_THRESHOLD

def dedup_ocr_frames(frames: List[Dict[str, Any]]) -> list[str]:
    """Merge content from consecutive frames showing the same slide."""
    slides = []
    for frame in frames:
        current = clean_ocr_text(frame["text"])
        if len(current) < MIN_OCR_LENGTH:
            continue
        if not slides:
            slides.append(current)
        elif is_subset_or_similar(slides[-1], current):
            slides[-1] = current
        elif not is_subset_or_similar(current, slides[-1]):
            slides.append(current)
    return slides


def read_ocr_frames(path: Path, timestamps: dict[int, float] | None = None) -> dict[int, dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("OCR file must contain a list of frames")
    frames = {}
    for row in rows:
        index = row["frame_idx"]
        if type(index) is not int or index < 0 or index in frames:
            raise ValueError(f"Invalid frame index: {index}")
        supplied = [float(row[key]) for key in ("timestamp_s", "timestamp_seconds") if row.get(key) is not None]
        if not supplied or not all(math.isfinite(ts) and ts >= 0 for ts in supplied):
            raise ValueError(f"Invalid OCR timestamp at frame {index}")
        timestamp = supplied[0] if timestamps is None else timestamps[index]
        if not all(math.isclose(ts, timestamp, rel_tol=0, abs_tol=1e-6) for ts in supplied):
            raise ValueError(f"Timestamp does not match presentation time for frame {index}")
        text = row.get("text") or row.get("ocr_text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Invalid OCR content at frame {index}")
        frames[index] = {"frame_idx": index, "timestamp_s": timestamp, "text": text}
    return frames


class ContentCombiner:
    """Coordinates merging OCR text into transcript chunks."""

    def build_ocr_index(self, ocr_dir: str, frame_times: dict[str, dict[int, float]]) -> dict:
        """Validate OCR entries against verified frame presentation timestamps."""
        ocr_index = {}
        for video_id, timestamps in frame_times.items():
            json_file = Path(ocr_dir) / f"{video_id}.json"
            if not json_file.is_file():
                continue
            try:
                by_frame = read_ocr_frames(json_file, timestamps)
                ocr_index[video_id] = [by_frame[index] for index in sorted(by_frame)]
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                print(f"⚠️ Failed to verify OCR frames in {json_file}: {exc}")
        return ocr_index

    def combine_for_playlist(
        self, folder_name: str, ocr_dir: str, chunks_file: str | Path, *,
        frame_times: dict[str, dict[int, float]],
    ) -> int:
        """Merge OCR text into transcript chunks for one playlist."""
        chunks_path = Path(chunks_file)
        if not chunks_path.is_file():
            raise FileNotFoundError(f"Chunks file not found: {chunks_path}")

        print(f"📦 Merging OCR content for: {folder_name}")
        
        chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        ocr_index = self.build_ocr_index(ocr_dir, frame_times)
        if not ocr_index:
            print(f"⚠️ No OCR data found at: {ocr_dir}")
            return 0

        enriched_count = 0

        def slides_in_span(video_id, start, end):
            return dedup_ocr_frames([
                frame for frame in ocr_index.get(video_id, ()) if start <= frame["timestamp_s"] <= end
            ])

        for chunk in chunks:
            metadata = chunk["metadata"]
            key = ocr_span(metadata)
            if key is None:
                continue
            slides = slides_in_span(*key)
            if slides:
                metadata["ocr_content"] = "\n---\n".join(slides)
                enriched_count += 1

        if enriched_count > 0:
            with open(chunks_path, 'w', encoding='utf-8') as f:
                json.dump(chunks, f, ensure_ascii=False, indent=4)
                
        print(f"SUCCESS: Merged {enriched_count}/{len(chunks)} chunks for {folder_name}")
        return enriched_count
