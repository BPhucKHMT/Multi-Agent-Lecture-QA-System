import json
import torch
import re
from pathlib import Path
from typing import Dict, Any
from src.data_pipeline.combine_content import read_ocr_frames
from .llm_utils import correct_ocr_text
from .utils import atomic_write, keyframe_path, read_keyframe

class OCRProcessor:
    """OCR keyframes using EasyOCR + text cleaning."""
    
    def __init__(self, output_root: str = "artifacts/data_extraction/OCR/ocr_output_final", use_llm: bool = True):
        self.output_root = Path(output_root)
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.reader = None
        self.use_llm = use_llm
        self.device = "cuda" if torch.cuda.is_available() else "cpu"

    def _load_reader(self):
        if self.reader is None:
            print(f"🔍 Initializing EasyOCR on {self.device}...")
            import easyocr
            # Default to ['vi'] for the Vietnamese lecture slides
            self.reader = easyocr.Reader(['vi'], gpu=(self.device == "cuda"))

    def clean_ocr_text(self, text: str) -> str:
        """Clean OCR text."""
        # Strip garbage characters while keeping Vietnamese Unicode letters
        text = re.sub(r'[^\w\sÀ-ỹ.,?!:/-]', ' ', text, flags=re.UNICODE)
        # Collapse repeated whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        
        # Strip Vietnamese university slide watermarks and contact footers
        noise_patterns = [
            r"Trường Đại học Công nghệ Thông tin",
            r"ĐHQG-HCM",
            r"Website: .*",
            r"Email: .*"
        ]
        for p in noise_patterns:
            text = re.sub(p, "", text, flags=re.IGNORECASE)
            
        return text.strip()

    def process_image(self, img) -> str:
        """Run OCR on one image."""
        self._load_reader()
        results = self.reader.readtext(img)
        texts = [res[1] for res in results if res[2] > 0.4]
        full_text = " ".join(texts)
        cleaned_text = self.clean_ocr_text(full_text)
        
        if self.use_llm and len(cleaned_text) > 5:
            print(f"   ✨ Cleaning OCR text with LLM...")
            corrected_val = correct_ocr_text(cleaned_text)
            if corrected_val:
                corrected_str = str(corrected_val).strip()
                if len(corrected_str) > 2:
                    return corrected_str
            
        return cleaned_text

    def process_playlist(
        self, keyframe_root: str, folder_name: str, frame_times: dict[str, dict[int, float]],
    ) -> Dict[str, Any]:
        """Process playlist."""
        keyframe_dir = Path(keyframe_root) / folder_name
        output_dir = self.output_root / folder_name
        output_dir.mkdir(parents=True, exist_ok=True)
        
        results = {"total_ocr_files": 0, "processed_videos": 0}
        
        for video_id, timestamps in sorted(frame_times.items()):
            v_folder = keyframe_dir / video_id
            out_json = output_dir / f"{video_id}.json"

            if not timestamps:
                continue
            try:
                read_ocr_frames(out_json, timestamps)
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError):
                pass
            else:
                continue
                
            print(f"📖 Running OCR for video: {video_id}")
            ocr_data = []
            for frame_idx in sorted(timestamps):
                img = read_keyframe(keyframe_path(v_folder, frame_idx))
                if img is None:
                    print(f"⚠️ Failed to read keyframe {frame_idx} for video {video_id}.")
                    break
                text = self.process_image(img)
                if len(text) >= 2: # Low threshold to keep short labels/names
                    timestamp_sec = timestamps[frame_idx]
                    ocr_data.append({
                        "frame_idx": frame_idx,
                        "timestamp": self._format_timestamp(timestamp_sec),
                        "timestamp_s": timestamp_sec,
                        "text": text
                    })
            else:
                atomic_write(out_json, json.dumps(ocr_data, indent=2, ensure_ascii=False).encode("utf-8"))

                results["total_ocr_files"] += 1
                results["processed_videos"] += 1
            
        return results

    def _format_timestamp(self, seconds: float) -> str:
        td = int(seconds)
        m, s = divmod(td, 60)
        h, m = divmod(m, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"
