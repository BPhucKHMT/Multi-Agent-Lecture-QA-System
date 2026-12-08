import cv2
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import List
from .utils import keyframe_path, read_keyframe
from .video_downloader import VideoDownloader

class KeyframeExtractor:
    """Extract keyframes từ video dựa trên scene boundaries."""
    
    def __init__(self, output_root: str = "artifacts/data_extraction/Keyframes"):
        self.output_root = Path(output_root)
        self.output_root.mkdir(parents=True, exist_ok=True)

    def sample_frames_from_shot(self, start_idx: int, end_idx: int) -> List[int]:
        """
        Adaptive sampling: Lấy frame ở giữa hoặc nhiều frame nếu shot dài.
        """
        length = end_idx - start_idx
        if length <= 0: return []
        
        # Công thức: Lấy frame ở mức 20%, 50%, 80% nếu shot > 60 frames (2s)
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
        """Extract keyframes cho 1 video."""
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
                    with NamedTemporaryFile(dir=output_dir, delete=False) as stream:
                        temp = Path(stream.name)
                        try:
                            stream.write(buffer)
                            stream.close()
                            temp.replace(out_path)
                        finally:
                            temp.unlink(missing_ok=True)
                    count += 1
        
        cap.release()
        return count

    def process_playlist(
        self, video_dir: str, scene_root: str, folder_name: str, video_ids: set[str], downloader: VideoDownloader,
    ) -> dict[str, dict[int, float]]:
        """Trích xuất keyframe và trả về mốc trình chiếu đã xác minh."""
        video_dir = Path(video_dir)
        scene_dir = Path(scene_root) / folder_name
        output_root = self.output_root / folder_name
        
        frame_times = {}
        
        video_files = [path for path in video_dir.glob("*.mp4") if path.stem in video_ids]
        for v_path in video_files:
            video_id = v_path.stem
            v_output_dir = output_root / video_id
            
            scene_json = scene_dir / f"{video_id}.json"
            if not scene_json.is_file():
                print(f"⚠️ Không tìm thấy scene JSON cho: {video_id}")
                continue
            scene_data = json.loads(scene_json.read_text(encoding="utf-8"))
            scenes = scene_data.get("scenes", []) if isinstance(scene_data, dict) else scene_data
            indices = {index for start, end in scenes for index in self.sample_frames_from_shot(start, end)}
            if not indices:
                continue
            verified = downloader.get_frame_times(folder_name, {video_id: indices}, require_constant_spacing=True)
            if video_id not in verified:
                continue
            missing = {index for index in indices if read_keyframe(keyframe_path(v_output_dir, index)) is None}
            if missing:
                print(f"🖼️ Đang trích xuất keyframes: {v_path.name}")
                self.extract_keyframes(str(v_path), missing, v_output_dir)
                if any(read_keyframe(keyframe_path(v_output_dir, index)) is None for index in missing):
                    continue
            frame_times.update(verified)
            
        return frame_times
