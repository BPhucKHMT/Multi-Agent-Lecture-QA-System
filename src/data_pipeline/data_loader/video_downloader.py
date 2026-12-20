import subprocess
import json
from fractions import Fraction
from pathlib import Path
from typing import Dict, Any

class VideoDownloader:
    """Download videos from a YouTube playlist and inspect technical metadata."""
    
    def __init__(self, output_root: str = "artifacts/videos"):
        self.output_root = Path(output_root)

    def download_videos(self, video_urls: dict[str, str], folder_name: str) -> Dict[str, Any]:
        """
        Download videos that need updating.
        """
        output_dir = self.output_root / folder_name
        output_dir.mkdir(parents=True, exist_ok=True)
        
        missing = {name: url for name, url in video_urls.items() if not (output_dir / f"{name}.mp4").is_file()}
        if not missing:
            return {"status": "success", "output": output_dir}
        template = str(output_dir / "%(id)s.%(ext)s")
        
        cmd = [
            "yt-dlp",
            "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]",
            "--merge-output-format", "mp4",
            "-o", template,
            "--no-post-overwrites",
            "--no-playlist", "--", *missing.values(),
        ]
            
        print(f"🎬 Downloading playlist into: {output_dir}")
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, encoding='utf-8', errors='ignore')
            absent = [name for name in missing if not (output_dir / f"{name}.mp4").is_file()]
            if absent:
                print(f"❌ Missing downloaded video file(s): {', '.join(absent)}")
                return {"status": "failed"}
            return {"status": "success", "output": output_dir}
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"❌ Video download error: {getattr(e, 'stderr', None) or e}")
            return {"status": "failed"}

    def get_frame_times(
        self, folder_name: str, requested: dict[str, set[int]], *, require_constant_spacing: bool = False,
    ) -> dict[str, dict[int, float]]:
        """Read presentation timestamps for the requested OCR frames."""
        video_dir = self.output_root / folder_name
        timelines = {}
        for video_id, indices in sorted(requested.items()):
            v_path = video_dir / f"{video_id}.mp4"
            if not v_path.is_file():
                continue
            try:
                probe = subprocess.run(
                    ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames", "-show_streams",
                     "-show_entries", "stream=time_base:frame=pts,pkt_pts", "-of", "json", str(v_path)],
                    check=True, capture_output=True, text=True,
                )
                data = json.loads(probe.stdout)
                time_base = Fraction(data["streams"][0]["time_base"])
                # FFprobe 4.4 may only expose presentation timestamps in pkt_pts.
                ticks = [frame["pts"] if "pts" in frame else frame["pkt_pts"] for frame in data["frames"]]
                if (
                    probe.stderr or time_base <= 0 or not ticks or ticks[0] != 0
                    or not all(type(tick) is int for tick in ticks)
                    or any(current <= previous for previous, current in zip(ticks, ticks[1:]))
                    or not all(0 <= index < len(ticks) for index in indices)
                ):
                    raise ValueError("Presentation timestamps are missing or invalid")
                if require_constant_spacing and len({b - a for a, b in zip(ticks, ticks[1:])}) > 1:
                    raise ValueError("Cannot extract keyframes when frame spacing varies")
                timelines[video_id] = {index: float(ticks[index] * time_base) for index in indices}
            except (OSError, subprocess.CalledProcessError, ValueError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
                print(f"⚠️ Failed to verify frame timestamps for {video_id}: {exc}")
        return timelines
