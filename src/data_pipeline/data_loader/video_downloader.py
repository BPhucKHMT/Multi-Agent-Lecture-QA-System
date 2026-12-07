import subprocess
import json
from collections.abc import Collection
from fractions import Fraction
from pathlib import Path
from typing import Dict, Any

class VideoDownloader:
    """Download videos từ YouTube playlist và lấy metadata kỹ thuật."""
    
    def __init__(self, output_root: str = "artifacts/videos"):
        self.output_root = Path(output_root)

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
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"❌ Lỗi tải video: {getattr(e, 'stderr', None) or e}")
            return {"status": "failed"}

    def get_frame_times(self, folder_name: str, video_ids: Collection[str]) -> dict[str, list[float]]:
        """Đọc mốc trình chiếu từ video có nhịp frame cố định đã xác minh."""
        video_dir = self.output_root / folder_name
        timelines = {}
        for video_id in sorted(video_ids):
            v_path = video_dir / f"{video_id}.mp4"
            if not v_path.is_file():
                continue
            try:
                probe = subprocess.run(
                    ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames", "-show_streams",
                     "-show_entries", "stream=time_base:frame=pts", "-of", "json", str(v_path)],
                    check=True, capture_output=True, text=True,
                )
                data = json.loads(probe.stdout)
                time_base = Fraction(data["streams"][0]["time_base"])
                ticks = [frame["pts"] for frame in data["frames"]]
                steps = {current - previous for previous, current in zip(ticks, ticks[1:])}
                if (
                    probe.stderr or time_base <= 0 or not ticks or ticks[0] != 0
                    or not all(type(tick) is int for tick in ticks) or len(steps) > 1
                    or any(step <= 0 for step in steps)
                ):
                    raise ValueError("Mốc trình chiếu thiếu hoặc nhịp frame không cố định")
                timelines[video_id] = [float(tick * time_base) for tick in ticks]
            except (OSError, subprocess.CalledProcessError, ValueError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
                print(f"⚠️ Không xác minh được mốc frame của {video_id}: {exc}")
        return timelines
