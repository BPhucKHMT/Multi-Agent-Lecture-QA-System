import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from difflib import SequenceMatcher
from typing import List, Dict, Any

from src.shared.config import get_path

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

def dedup_ocr_frames(frames: List[Dict[str, Any]]) -> List[str]:
    """
    Dedup các OCR frames đã sort theo timestamp.
    Chiến thuật: Ưu điểm cho frame sau nếu nó bao hàm frame trước (animation slide).
    """
    if not frames:
        return []

    processed_frames = []
    for f in frames:
        t = f.get("text", "")
        t = clean_ocr_text(t)
        if len(t) >= MIN_OCR_LENGTH:
            processed_frames.append(t)
            
    if not processed_frames:
        return []

    unique_texts = []
    last_kept = ""

    for current in processed_frames:
        if not last_kept:
            unique_texts.append(current)
            last_kept = current
            continue

        if is_subset_or_similar(last_kept, current):
            unique_texts[-1] = current
            last_kept = current
        elif is_subset_or_similar(current, last_kept):
            continue
        else:
            unique_texts.append(current)
            last_kept = current

    return unique_texts

class ContentCombiner:
    """Lớp điều phối việc gộp OCR vào transcript chunks."""

    def build_ocr_index(self, ocr_dir: str) -> Dict[str, List[Dict[str, Any]]]:
        """
        Đọc tất cả file OCR JSON trong thư mục và nhóm theo video_id.
        """
        ocr_index = {}
        ocr_path = Path(ocr_dir)
        
        if not ocr_path.exists():
            return {}

        for json_file in ocr_path.glob("*.json"):
            try:
                with open(json_file, 'r', encoding='utf-8') as f:
                    frames = json.load(f)
                    
                # video_id chính là tên file JSON
                v_id = json_file.stem
                
                # Biến đổi frames về format chuẩn (text, timestamp_s)
                normalized_frames = []
                for fr in frames:
                    txt = fr.get("text") or fr.get("ocr_text", "")
                    ts = fr.get("timestamp_s")
                    if ts is None:
                        ts = fr.get("timestamp_seconds")
                    timestamp = float(ts)
                    if not math.isfinite(timestamp) or timestamp < 0:
                        raise ValueError(f"Timestamp OCR không hợp lệ: {ts}")
                    
                    normalized_frames.append({
                        "timestamp_s": timestamp,
                        "text": txt
                    })
                
                ocr_index[v_id] = normalized_frames
                    
            except Exception as e:
                print(f"ERROR: Lỗi đọc file OCR {json_file}: {e}")

        # Sort mỗi video_id list theo timestamp_s
        for v_id in ocr_index:
            ocr_index[v_id].sort(key=lambda x: x.get("timestamp_s", 0))
            
        return ocr_index

    def combine_for_playlist(
        self, folder_name: str, ocr_dir: str, chunks_file: str | Path, *, protected_ocr: list[dict] | None = None
    ) -> int:
        """Gộp OCR vào transcript chunks cho 1 playlist."""
        chunks_path = Path(chunks_file)
        if not chunks_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy file chunks: {chunks_path}")

        print(f"📦 Đang gộp nội dung OCR cho: {folder_name}")
        
        ocr_index = self.build_ocr_index(ocr_dir)
        if not ocr_index and not protected_ocr:
            print(f"⚠️ Không tìm thấy dữ liệu OCR tại: {ocr_dir}")
            return 0

        # Load metadata mapping if available
        meta_path = Path(get_path("data_dir")) / folder_name / "metadata.json"
        video_mapping = {}
        if meta_path.exists():
            try:
                with open(meta_path, 'r', encoding='utf-8') as f:
                    meta = json.load(f)
                    for v in meta.get("videos", []):
                        video_mapping[v["video_id"]] = v["title"]
            except Exception as e:
                print(f"⚠️ Lỗi đọc metadata mapping: {e}")

        with open(chunks_path, 'r', encoding='utf-8') as f:
            chunks = json.load(f)

        enriched_count = 0
        
        def norm_title(s):
            s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('utf-8')
            return re.sub(r'[^\w]', '', s).lower()

        titles = {video_id: norm_title(title) for video_id, title in video_mapping.items() if title}
        title_counts = Counter(titles.values())
        ocr_by_title = defaultdict(list)
        for key, frames in ocr_index.items():
            if key not in video_mapping:
                title = norm_title(re.sub(r"^\d+\s+-\s+", "", key))
                ocr_by_title[title].append(frames)

        def span(metadata):
            filename = metadata.get("filename")
            start = metadata.get("start_timestamp")
            end = metadata.get("end_timestamp")
            if not filename or not all(re.fullmatch(r"\d+(?::\d+){0,2}(?:\.\d+)?", str(ts)) for ts in (start, end)):
                return None
            start, end = timestamp_to_seconds(start), timestamp_to_seconds(end)
            if start <= end:
                return filename, start, end

        def texts_in_span(video_id, start, end):
            frames = ocr_index.get(video_id)
            if frames is None:
                title = titles.get(video_id)
                candidates = ocr_by_title.get(title, [])
                if title and title_counts[title] == 1 and len(candidates) == 1:
                    frames = candidates[0]
            return dedup_ocr_frames([frame for frame in frames or () if start <= frame["timestamp_s"] <= end])

        output_texts = defaultdict(set)
        for chunk in chunks:
            metadata = chunk.get("metadata", {})
            key = span(metadata)
            if key is None:
                continue
            unique_texts = texts_in_span(*key)
            if unique_texts:
                metadata["ocr_content"] = "\n---\n".join(unique_texts)
                enriched_count += 1
            output_texts[key].update(filter(None, (metadata.get("ocr_content") or "").split("\n---\n")))

        for row in protected_ocr or ():
            key = span(row)
            previous_texts = set(row["ocr_content"].split("\n---\n"))
            if key is not None:
                if previous_texts <= output_texts.get(key, set()):
                    continue
                video_id, start, end = key
                if previous_texts <= set(texts_in_span(*key)):
                    overlaps = [
                        texts for (name, first, last), texts in output_texts.items()
                        if name == video_id and first <= end and start <= last
                    ]
                    if not overlaps or previous_texts <= set().union(*overlaps):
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
