import os
import json
import importlib.util
import numpy as np
import cv2
from pathlib import Path
from typing import List, Dict, Any
from .utils import atomic_write, read_scenes

class SceneDetector:
    """Detect scene boundaries using TransNetV2 or an OpenCV fallback."""

    def __init__(self, output_root: str = "artifacts/data_extraction/SceneJSON"):
        self.output_root = Path(output_root)
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.model = None

    def _load_model(self):
        """Lazy load TransNetV2 model."""
        if self.model is not None:
            return

        print("🧠 Loading TransNetV2 model...")

        transnet_path = Path(os.getenv("TRANSNET_V2_PATH", "artifacts/data_extraction/TransNetV2"))
        if not transnet_path.exists():
            print(f"⚠️ TRANSNET_V2_PATH not found: {transnet_path}")
            self.model = "fallback"
            return

        tf_inference_path = transnet_path / "inference" / "transnetv2.py"
        tf_weights_path = transnet_path / "inference" / "transnetv2-weights"
        if not tf_inference_path.exists() or not tf_weights_path.exists():
            print(f"⚠️ TransNetV2 TensorFlow artifact not found in {transnet_path}")
            print("   Using OpenCV fallback.")
            self.model = "fallback"
            return

        try:
            spec = importlib.util.spec_from_file_location("artifact_transnetv2", tf_inference_path)
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot import {tf_inference_path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            self.model = module.TransNetV2(model_dir=str(tf_weights_path))
            print(f"✅ Loaded TransNetV2 TensorFlow from {tf_weights_path}")
        except Exception as e:
            print(f"⚠️ Failed to load TransNetV2 TensorFlow: {e}")
            print("   Using OpenCV fallback.")
            self.model = "fallback"

    def _extract_all_frames(self, video_path: str) -> np.ndarray:
        """Read all video frames resized to TransNetV2 input dimensions."""
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Cannot open video: {video_path}")

        frames = []
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            frame = cv2.resize(frame, (48, 27))
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frames.append(frame)

        cap.release()
        if not frames:
            raise ValueError("Video has no frames")
        return np.stack(frames, axis=0).astype(np.uint8)

    def detect_scenes(self, video_path: str) -> List[List[int]]:
        """
        Detect scene boundaries for one video.
        Returns: list of [start_frame, end_frame] pairs
        """
        self._load_model()

        if self.model == "fallback":
            return self._simple_opencv_detection(video_path)

        # TransNet V2 inference
        try:
            frames = self._extract_all_frames(video_path)
            single_frame_pred, _ = self.model.predict_frames(frames)
            return self.model.predictions_to_scenes(single_frame_pred).tolist()

        except Exception as e:
            print(f"❌ Error running TransNetV2: {e}")
            import traceback
            traceback.print_exc()
            return self._simple_opencv_detection(video_path)

    def _simple_opencv_detection(self, video_path: str) -> List[List[int]]:
        """Simple OpenCV fallback: split every 60 seconds when no AI model is available."""
        cap = cv2.VideoCapture(video_path)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.release()

        interval_sec = 60
        interval_frames = int(interval_sec * fps)

        scenes = []
        for start in range(0, frame_count, interval_frames):
            end = min(start + interval_frames - 1, frame_count - 1)
            scenes.append([start, end])
        return scenes

    def process_playlist(self, video_dir: str, folder_name: str, video_ids: set[str]) -> Dict[str, Any]:
        """Detect scenes for the videos selected by ID."""
        video_dir = Path(video_dir)
        output_dir = self.output_root / folder_name
        output_dir.mkdir(parents=True, exist_ok=True)

        video_files = [path for path in video_dir.glob("*.mp4") if path.stem in video_ids]
        results = {"processed": 0, "skipped": 0}

        for v_path in video_files:
            video_id = v_path.stem
            out_json = output_dir / f"{video_id}.json"

            try:
                read_scenes(out_json)
            except (OSError, ValueError):
                pass
            else:
                results["skipped"] += 1
                continue

            print(f"🎬 Detecting scenes for: {v_path.name}")
            try:
                scenes = self.detect_scenes(str(v_path))
                if not scenes:
                    raise ValueError("No scenes detected in video")

                payload = {
                    "video_filename": v_path.name,
                    "total_scenes": len(scenes),
                    "scenes": scenes,
                }
                atomic_write(out_json, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
                results["processed"] += 1
            except Exception as e:
                print(f"❌ Error processing {v_path.name}: {e}")
                results["skipped"] += 1

        return results
