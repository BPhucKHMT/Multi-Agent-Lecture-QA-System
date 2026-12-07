import json
import math
import re
from collections import defaultdict
from pathlib import Path
from difflib import SequenceMatcher
from typing import List, Dict, Any

# Constants
SIMILARITY_THRESHOLD = 0.85
MIN_OCR_LENGTH = 2
NOISE_PATTERNS = [
    "Trường Đại học Công nghệ Thông tin",
    "ĐHQG-HCM",
    "đhqg-hcm",
    "HCMCity University of Technology",
    "VNU-HCM",
]

def timestamp_to_seconds(ts: str) -> float:
    """Chuyển 'H:MM:SS' hoặc 'MM:SS' hoặc 'H:MM:SS.ms' sang seconds."""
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

def clean_ocr_text(text: str) -> str:
    """Loại bỏ noise patterns, normalize và fix lỗi marker."""
    if not text:
        return ""
    
    # 1. Loại bỏ các noise patterns (watermark, footer)
    for pattern in NOISE_PATTERNS:
        text = re.sub(re.escape(pattern), "", text, flags=re.IGNORECASE)
    
    # 2. Normalize whitespace
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    
    # 3. Filter dòng quá ngắn (thường là rác OCR)
    filtered_lines = [l for l in lines if len(l) > 2]
    
    return '\n'.join(filtered_lines)

def is_subset_or_similar(text1: str, text2: str) -> bool:
    """
    Kiểm tra xem text2 có phải là bản mở rộng (subset) của text1 
    hoặc cực kỳ giống nhau không.
    """
    if text1 in text2:
        return True
    
    ratio = SequenceMatcher(None, text1, text2).ratio()
    return ratio >= SIMILARITY_THRESHOLD

def dedup_ocr_frames(frames: List[Dict[str, Any]]) -> list[tuple[str, set[int]]]:
    """
    Dedup các OCR frames đã sort theo timestamp.
    Chiến thuật: Ưu điểm cho frame sau nếu nó bao hàm frame trước (animation slide).
    """
    slides = []
    for frame in frames:
        current = clean_ocr_text(frame["text"])
        if len(current) < MIN_OCR_LENGTH:
            continue
        if not slides:
            slides.append((current, {frame["frame_idx"]}))
            continue
        last, indices = slides[-1]
        if current == last:
            indices.add(frame["frame_idx"])
        elif is_subset_or_similar(last, current):
            slides[-1] = (current, {frame["frame_idx"]})
        elif not is_subset_or_similar(current, last):
            slides.append((current, {frame["frame_idx"]}))
    return slides


def contains_slide_sequence(required: list[str], texts: list[str]) -> bool:
    remaining = iter(texts)
    return all(text in remaining for text in required)


def covers_interval(start: float, end: float, spans: list[tuple[float, float]]) -> bool:
    for first, last in sorted(spans):
        if last < start:
            continue
        if first > start:
            return False
        start = last
        if start >= end:
            return True
    return False

class ContentCombiner:
    """Lớp điều phối việc gộp OCR vào transcript chunks."""

    def build_ocr_index(self, ocr_dir: str, video_ids: set[str], video_info: dict, require_ocr: bool) -> dict:
        """Đối chiếu mốc OCR với frame và FPS của đúng video."""
        ocr_index = {}
        for video_id in sorted(video_ids):
            json_file = Path(ocr_dir) / f"{video_id}.json"
            if not json_file.is_file():
                if require_ocr:
                    raise ValueError(f"Thiếu tệp OCR cho video {video_id}. Hãy tạo lại dữ liệu OCR.")
                continue
            try:
                info = video_info[f"{video_id}.mp4"]
                fps = info["fps"]
                frame_count = info["frame_count"]
                if not math.isfinite(fps) or fps <= 0:
                    raise ValueError("FPS không hợp lệ")
                frames = json.loads(json_file.read_text(encoding="utf-8"))
                if not isinstance(frames, list):
                    raise ValueError("Tệp OCR phải chứa danh sách frame")
                by_frame = {}
                for frame in frames:
                    index = frame["frame_idx"]
                    if type(index) is not int or not 0 <= index < frame_count or index in by_frame:
                        raise ValueError(f"Chỉ số frame không hợp lệ: {index}")
                    timestamp = index / fps
                    supplied = [frame[key] for key in ("timestamp_s", "timestamp_seconds") if frame.get(key) is not None]
                    if not supplied or not all(math.isclose(float(ts), timestamp, rel_tol=0, abs_tol=1e-6) for ts in supplied):
                        raise ValueError(f"Timestamp không khớp FPS của frame {index}")
                    by_frame[index] = {
                        "frame_idx": index, "timestamp_s": timestamp,
                        "text": frame.get("text") or frame.get("ocr_text", ""),
                    }
                ocr_index[video_id] = [by_frame[index] for index in sorted(by_frame)]
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise ValueError(
                    f"Không xác minh được FPS hoặc frame OCR trong {json_file}. Hãy tạo lại dữ liệu OCR."
                ) from exc
        return ocr_index

    def combine_for_playlist(
        self, folder_name: str, ocr_dir: str, chunks_file: str | Path, *,
        protected_ocr: list[dict], video_info: dict, require_ocr: bool,
    ) -> int:
        """Gộp OCR vào transcript chunks cho 1 playlist."""
        chunks_path = Path(chunks_file)
        if not chunks_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy file chunks: {chunks_path}")

        print(f"📦 Đang gộp nội dung OCR cho: {folder_name}")
        
        chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        video_ids = {chunk["metadata"]["filename"] for chunk in chunks}
        ocr_index = self.build_ocr_index(ocr_dir, video_ids, video_info, require_ocr)
        if not ocr_index and not protected_ocr:
            print(f"⚠️ Không tìm thấy dữ liệu OCR tại: {ocr_dir}")
            return 0

        enriched_count = 0

        def span(metadata):
            filename = metadata.get("filename")
            start = metadata.get("start_timestamp")
            end = metadata.get("end_timestamp")
            if not filename or not all(re.fullmatch(r"\d+(?::\d+){0,2}(?:\.\d+)?", str(ts)) for ts in (start, end)):
                return None
            start, end = timestamp_to_seconds(start), timestamp_to_seconds(end)
            if start <= end:
                return filename, start, end

        def slides_in_span(video_id, start, end):
            return dedup_ocr_frames([
                frame for frame in ocr_index.get(video_id, ()) if start <= frame["timestamp_s"] <= end
            ])

        output_sequences = defaultdict(list)
        output_frames = defaultdict(set)
        output_spans = defaultdict(set)
        for chunk in chunks:
            metadata = chunk.get("metadata", {})
            key = span(metadata)
            if key is None:
                continue
            video_id, start, end = key
            slides = slides_in_span(*key)
            if slides:
                metadata["ocr_content"] = "\n---\n".join(text for text, _ in slides)
                enriched_count += 1
                output_frames[video_id].update((text, index) for text, indices in slides for index in indices)
            output_sequences[key].append((metadata.get("ocr_content") or "").split("\n---\n"))
            output_spans[video_id].add((start, end))

        for row in protected_ocr:
            key = span(row)
            previous_texts = row["ocr_content"].split("\n---\n")
            if key is not None:
                if any(contains_slide_sequence(previous_texts, texts) for texts in output_sequences[key]):
                    continue
                video_id, start, end = key
                retained_texts = [
                    text for text, indices in slides_in_span(*key)
                    if any((text, index) in output_frames[video_id] for index in indices)
                ]
                if covers_interval(start, end, output_spans[video_id]) and contains_slide_sequence(previous_texts, retained_texts):
                    continue
            raise ValueError(
                f"Không xác minh được đầy đủ OCR cho video {row['filename']} "
                f"({row.get('start_timestamp')}–{row.get('end_timestamp')}). "
                "Khôi phục dữ liệu OCR trước khi thay chunks."
            )

        if enriched_count > 0:
            with open(chunks_path, 'w', encoding='utf-8') as f:
                json.dump(chunks, f, ensure_ascii=False, indent=4)
                
        print(f"SUCCESS: Đã gộp thành công {enriched_count}/{len(chunks)} chunks cho {folder_name}")
        return enriched_count
