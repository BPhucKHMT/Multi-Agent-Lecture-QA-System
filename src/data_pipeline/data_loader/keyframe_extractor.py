import cv2
from pathlib import Path
from typing import List
from .utils import atomic_write, keyframe_path, read_keyframe, read_scenes
from .video_downloader import VideoDownloader

class KeyframeExtractor:
    """Extract keyframes from videos based on scene boundaries."""
    
    def __init__(self, output_root: str = "artifacts/data_extraction/Keyframes"):
        self.output_root = Path(output_root)
        self.output_root.mkdir(parents=True, exist_ok=True)

    def sample_frames_from_shot(self, start_idx: int, end_idx: int) -> List[int]:
        """
        Adaptive sampling: pick the midpoint frame, or multiple frames for longer shots.
        """
        length = end_idx - start_idx
        if length <= 0: return []
        
        # Sample at 20%, 50%, 80% when shot exceeds 90 frames
        if length > 90:
            return [
                start_idx + int(length * 0.2),
                start_idx + int(length * 0.5),
                start_idx + int(length * 0.8)
            ]
        else:
            return [start_idx + (length // 2)]

    def extract_keyframes(self, video_path: str, indices: set[int],
                         output_dir: Path) -> int:
        """Extract keyframes for one video."""
        output_dir.mkdir(parents=True, exist_ok=True)
        cap = cv2.VideoCapture(video_path)
        count = 0
        
        for f_idx in sorted(indices):
            if not cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx):
                continue
            ret, frame = cap.read()
            if ret and cap.get(cv2.CAP_PROP_POS_FRAMES) == f_idx + 1:
                out_path = keyframe_path(output_dir, f_idx)
                # OpenCV imwrite has issues with Unicode paths on Windows
                # Workaround: imencode then write to file
                ret_enc, buffer = cv2.imencode(".webp", frame, [cv2.IMWRITE_WEBP_QUALITY, 80])
                if ret_enc:
                    atomic_write(out_path, buffer)
                    count += 1
        
        cap.release()
        return count

    def process_playlist(
        self, video_dir: str, scene_root: str, folder_name: str, video_ids: set[str], downloader: VideoDownloader,
    ) -> dict[str, dict[int, float]]:
        """Extract keyframes and return verified presentation timestamps."""
        video_dir = Path(video_dir)
        scene_dir = Path(scene_root) / folder_name
        output_root = self.output_root / folder_name
        
        frame_times = {}
        
        video_files = [path for path in video_dir.glob("*.mp4") if path.stem in video_ids]
        for v_path in video_files:
            video_id = v_path.stem
            v_output_dir = output_root / video_id
            
            scene_json = scene_dir / f"{video_id}.json"
            try:
                scenes = read_scenes(scene_json)
            except (OSError, ValueError) as exc:
                print(f"⚠️ Failed to read scene JSON for {video_id}: {exc}")
                continue
            indices = {index for start, end in scenes for index in self.sample_frames_from_shot(start, end)}
            if not indices:
                continue
            verified = downloader.get_frame_times(folder_name, {video_id: indices}, require_constant_spacing=True)
            if video_id not in verified:
                continue
            missing = {index for index in indices if read_keyframe(keyframe_path(v_output_dir, index)) is None}
            if missing:
                print(f"🖼️ Extracting keyframes: {v_path.name}")
                self.extract_keyframes(str(v_path), missing, v_output_dir)
                if any(read_keyframe(keyframe_path(v_output_dir, index)) is None for index in missing):
                    continue
            frame_times.update(verified)
            
        return frame_times
