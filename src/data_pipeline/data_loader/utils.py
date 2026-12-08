import re
import yaml
from pathlib import Path
from typing import Dict, Any

from src.shared.config import get_path

CAPTION_LINE = re.compile(r"(\d+:[0-5]?\d:[0-5]?\d)\s*-\s*(\d+:[0-5]?\d:[0-5]?\d),\s*(\S.*)")

def load_config(config_path: str = "config.yaml") -> Dict[str, Any]:
    """Load config.yaml file."""
    path = Path(config_path)
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def get_playlist_paths(folder_name: str) -> Dict[str, str]:
    """
    Tự động sinh các đường dẫn cho một playlist dựa trên folder_name.
    folder_name thường được lấy từ metadata của playlist (slugified title).
    """
    data_dir = Path(get_path("data_dir")) / folder_name
    extraction_dir = Path(get_path("data_extraction_dir"))
    
    paths = {
        "videos_dir": str(Path(get_path("videos_dir")) / folder_name),
        "data_dir": str(data_dir),
        "chunks_dir": str(Path(get_path("chunks_dir")) / folder_name),
        "scene_dir": str(extraction_dir / "SceneJSON" / folder_name),
        "keyframes_dir": str(extraction_dir / "Keyframes" / folder_name),
        "ocr_dir": str(extraction_dir / "OCR" / "ocr_output_final" / folder_name),
        "metadata_file": str(data_dir / "metadata.json"),
    }
    
    return paths

def keyframe_path(folder: Path, index: int) -> Path:
    return folder / f"{index:06d}.webp"


def read_keyframe(path: Path):
    import cv2
    import numpy as np

    try:
        data = path.read_bytes()
        if data:
            return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    except (OSError, cv2.error):
        return None


def slugify(text: str) -> str:
    """Chuyển tiêu đề thành dạng folder-name-chuan."""
    import re
    import unicodedata
    
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
    text = re.sub(r'[^\w\s-]', '', text).strip().lower()
    return re.sub(r'[-\s]+', '-', text)
