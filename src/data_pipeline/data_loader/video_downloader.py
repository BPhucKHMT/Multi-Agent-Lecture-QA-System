import subprocess
import json
import math
from collections.abc import Collection
from pathlib import Path
from typing import Dict, Any
import cv2

class VideoDownloader:
    """Download videos từ YouTube playlist và lấy metadata kỹ thuật."""
    
    def __init__(self, output_root: str = "artifacts/videos"):
        self.output_root = Path(output_root)
        self.output_root.mkdir(parents=True, exist_ok=True)

    def download_playlist(self, playlist_url: str, folder_name: str, limit: int = None) -> Dict[str, Any]:
        """
        Download tất cả video trong playlist.
        """
        output_dir = self.output_root / folder_name
        output_dir.mkdir(parents=True, exist_ok=True)
        
        archive_file = output_dir / "download_archive.txt"
        
        template = str(output_dir / "%(id)s.%(ext)s")
        
        cmd = [
            "yt-dlp",
            "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]",
            "--merge-output-format", "mp4",
            "-o", template,
            "--download-archive", str(archive_file),
            "--no-post-overwrites",
            playlist_url
        ]
        
        if limit:
            cmd.extend(["--playlist-end", str(limit)])
            
        print(f"🎬 Đang tải playlist vào: {output_dir}")
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, encoding='utf-8', errors='ignore')
            return {"status": "success", "output": output_dir}
        except subprocess.CalledProcessError as e:
            print(f"❌ Lỗi tải video: {e.stderr}")
            return {"status": "failed", "error": str(e)}

    def get_technical_data(self, folder_name: str, video_ids: Collection[str]) -> Dict[str, Any]:
        """
        Lấy FPS và thời lượng của tất cả video đã tải.
        Lưu vào video_info.json trong folder_name.
        """
        video_dir = self.output_root / folder_name
        info_file = video_dir / "video_info.json"
        
        data = {}
        for video_id in sorted(video_ids):
            v_path = video_dir / f"{video_id}.mp4"
            if not v_path.is_file():
                continue
            cap = cv2.VideoCapture(str(v_path))
            try:
                if cap.isOpened():
                    fps = cap.get(cv2.CAP_PROP_FPS)
                    frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
                    if math.isfinite(fps) and fps > 0 and math.isfinite(frame_count) and frame_count >= 1:
                        data[v_path.name] = {
                            "fps": fps,
                            "frame_count": int(frame_count),
                            "duration": frame_count / fps,
                        }
            finally:
                cap.release()
        
        if data:
            with open(info_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        
        return data
