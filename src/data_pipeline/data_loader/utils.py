import os
from pathlib import Path
from time import sleep
from typing import Dict, Any
from uuid import uuid4

import yaml

from src.shared.config import get_path


def write_transcript(path: Path, content: str, *, replace_existing: bool = True) -> bool:
    temporary = path.with_name(f".{uuid4().hex}.tmp")
    stream = temporary.open("x", encoding="utf-8")
    try:
        with stream:
            stream.write(content)
        if not replace_existing:
            try:
                if os.name == "nt":
                    temporary.rename(path)
                else:
                    path.hardlink_to(temporary)
            except FileExistsError:
                return False
            return True

        for attempt in range(3):
            try:
                temporary.replace(path)
                return True
            except OSError as error:
                if getattr(error, "winerror", None) != 32 or attempt == 2:
                    raise
                sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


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
    
    # Đảm bảo các thư mục tồn tại
    for key, p in paths.items():
        if "file" not in key:
            Path(p).mkdir(parents=True, exist_ok=True)
            
    return paths

def slugify(text: str) -> str:
    """Chuyển tiêu đề thành dạng folder-name-chuan."""
    import re
    import unicodedata
    
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
    text = re.sub(r'[^\w\s-]', '', text).strip().lower()
    return re.sub(r'[-\s]+', '-', text)
