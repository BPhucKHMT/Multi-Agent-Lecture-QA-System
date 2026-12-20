import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep
from typing import Dict, Any
from uuid import uuid4

import yaml

from src.shared.config import get_path

CAPTION_LINE = re.compile(r"(\d+:[0-5]?\d:[0-5]?\d)\s*-\s*(\d+:[0-5]?\d:[0-5]?\d),\s*(\S.*)")


def is_indexable_caption(line: str) -> bool:
    # Keep Vietnamese YouTube auto-caption music tag because the lecture transcripts are Vietnamese.
    return bool(line.strip()) and "[âm nhạc]" not in line.lower()


def playlist_folder(root: Path, playlist_id: str, folder_name: str) -> Path:
    matches = []
    target = root / folder_name
    for path in sorted(root.glob("*/metadata.json")):
        try:
            metadata = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            if path.parent == target:
                raise
            continue
        if isinstance(metadata, dict) and metadata.get("playlist_id") == playlist_id:
            matches.append(path.parent)
    if len(matches) > 1:
        raise ValueError(f"Multiple folders found for playlist {playlist_id}: {', '.join(map(str, matches))}")
    if matches:
        return matches[0]
    if (target / "metadata.json").exists() or any(
        any((target / name).glob("*.txt")) for name in ("transcripts", "processed_transcripts")
    ):
        raise ValueError(f"Unable to verify playlist {playlist_id} at {target / 'metadata.json'}")
    return target


def atomic_write(path: Path, data: bytes):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def read_scenes(path: Path) -> list:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = data.get("scenes") if isinstance(data, dict) else data
    if not isinstance(scenes, list) or not scenes or not all(
        isinstance(scene, list) and len(scene) == 2 and all(type(i) is int for i in scene)
        and 0 <= scene[0] <= scene[1]
        for scene in scenes
    ):
        raise ValueError(f"Invalid scene list: {path}")
    return scenes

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
    Generate standard directory paths for a playlist based on folder_name.
    folder_name is typically the slugified playlist title from metadata.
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
