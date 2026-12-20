"""
Description:
- YouTube API data collection module
- Fetches playlist and video metadata
- Saves metadata JSON and transcript (.txt) files
"""

from googleapiclient.discovery import build
from youtube_transcript_api import (
    YouTubeTranscriptApi,
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
)
from dotenv import load_dotenv
from typing import Optional, List, Dict, Any, Union, Tuple
from pathlib import Path
import yt_dlp
import os
import glob
import json
import re
import whisper
import subprocess
import torch

# --------------------------------------------------------
# Initialize YouTube API client
# --------------------------------------------------------
load_dotenv()
youtube_api_key = os.environ["YOUTUBE_API_KEY"]
youtube = build("youtube", "v3", developerKey=youtube_api_key)


# --------------------------------------------------------
# Helper
# --------------------------------------------------------
def _resolve_device(device: Optional[str]) -> str:
    """
    'auto' → prefer cuda > mps > cpu
    """
    device = (device or "auto").lower()
    if device != "auto":
        return device

    try:

        if torch.cuda.is_available():
            return "cuda"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


def _fmt_ts(t: float) -> str:
    """
    Convert seconds -> H:MM:SS
    - Examples: 3.5s  -> 0:00:03
                65s   -> 0:01:05
                3661s -> 1:01:01
    """
    t = max(0.0, float(t))
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = int(t % 60)
    return f"{h}:{m:02d}:{s:02d}"


# --------------------------------------------------------
# Playlist metadata
# --------------------------------------------------------
class PlaylistMetadataFetch:
    def __init__(self, playlist_id: str):
        """Initialize with playlist_id"""
        self.playlist_id = playlist_id
        self.playlist_name: Optional[str] = None
        self.playlist: Optional[Dict[str, Any]] = None
        self.videos: Optional[Dict[str, Any]] = None
        self.playlist_data: Optional[Dict[str, Any]] = None

    def fetch_playlist_info(self) -> Dict[str, Any]:
        """Fetch playlist metadata"""
        try:
            self.playlist = (
                youtube.playlists().list(part="snippet", id=self.playlist_id).execute()
            )
            if not self.playlist.get("items"):
                raise ValueError(
                    f"Playlist {self.playlist_id} does not exist or is private"
                )
            return self.playlist
        except Exception as e:
            print(f"Error fetching playlist {self.playlist_id}: {e}")
            raise

    def fetch_videos_info(self) -> Dict[str, Any]:
        """Fetch playlist videos (with pagination)"""
        all_videos: List[Dict[str, Any]] = []
        next_page_token: Optional[str] = None

        try:
            while True:
                response = (
                    youtube.playlistItems()
                    .list(
                        part="snippet",
                        playlistId=self.playlist_id,
                        maxResults=50,
                        pageToken=next_page_token,
                    )
                    .execute()
                )

                all_videos.extend(response.get("items", []))
                next_page_token = response.get("nextPageToken")

                if not next_page_token:
                    break

            self.videos = {"items": all_videos}
            return self.videos

        except Exception as e:
            print(f"Error fetching video list: {e}")
            raise

    def get_important_info(self) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """Extract key fields from playlist and videos"""
        self.fetch_playlist_info()
        self.fetch_videos_info()
        playlist_data = self.playlist["items"][0]["snippet"]
        playlist_important_info = {
            "playlist_id": self.playlist_id,
            "title": playlist_data["title"],
            "description": playlist_data["description"],
            "published_at": playlist_data["publishedAt"],
            "channel_title": playlist_data["channelTitle"],
        }

        video_items = self.videos["items"]
        videos: List[Dict[str, Any]] = []
        for video in video_items:
            snippet = video["snippet"]
            video_id = snippet["resourceId"]["videoId"]

            # Skip deleted or private videos
            if video_id == "Deleted video" or snippet["title"] == "Private video":
                continue

            video_info = {
                "video_id": video_id,
                "title": snippet["title"],
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "published_at": snippet["publishedAt"],
            }
            videos.append(video_info)

        return playlist_important_info, videos

    def convert_to_json_data(self) -> Dict[str, Any]:
        """Convert fetched data into the standard JSON payload"""
        playlist_info, videos = self.get_important_info()
        playlist_title = playlist_info["title"]

        # Build a safe folder name
        folder_name = self._sanitize_folder_name(playlist_title)

        data = {**playlist_info, "total_videos": len(videos), "videos": videos}
        self.playlist_name = folder_name
        self.playlist_data = data
        return data

    @staticmethod
    def _sanitize_folder_name(name: str) -> str:
        """Create a safe folder name from the playlist title"""
        # Strip forbidden path characters
        name = re.sub(r'[<>:"/\\|?*]', "", name)
        # Lowercase and replace spaces with hyphens
        name = name.lower().strip().replace(" ", "-")
        # Collapse consecutive hyphens
        name = re.sub(r"-+", "-", name)
        # Limit length
        return name[:100]


# --------------------------------------------------------
# Transcript via YouTubeTranscriptAPI
# --------------------------------------------------------
class TranscriptAPIFetcher:
    def __init__(self, preferred_langs: Optional[List[str]] = None):
        """
        Fetch YouTube video transcripts via YouTubeTranscriptAPI
        """
        self.preferred_langs = preferred_langs or ["vi", "en"]
        self.transcript = None

    def fetch_transcript_from(self, video_id: str) -> Optional[List[Dict[str, Any]]]:
        """Fetch transcript for a video_id"""
        api = YouTubeTranscriptApi()
        try:
            transcript_list = api.list(video_id)

            # Prefer manually-created captions
            for lang in self.preferred_langs:
                try:
                    transcript = transcript_list.find_manually_created_transcript(
                        [lang]
                    )
                    self.transcript = transcript
                    return transcript.fetch().to_raw_data()
                except NoTranscriptFound:
                    continue

            # Next prefer auto-generated captions
            for lang in self.preferred_langs:
                try:
                    transcript = transcript_list.find_generated_transcript([lang])
                    self.transcript = transcript
                    return transcript.fetch().to_raw_data()
                except NoTranscriptFound:
                    continue

            # Fallback: accept any matching transcript
            try:
                transcript = transcript_list.find_transcript(self.preferred_langs)
                self.transcript = transcript
                return transcript.fetch().to_raw_data()
            except NoTranscriptFound:
                return None

        except (TranscriptsDisabled, VideoUnavailable) as e:
            print(f"Video {video_id} has no available transcript: {e}")
            return None
        except Exception as e:
            print(f"Unexpected error fetching transcript for {video_id}: {e}")
            return None


# --------------------------------------------------------
# Transcript via Whisper (openai-whisper)
# --------------------------------------------------------
class TranscriptWhisperFetcher:
    def __init__(
        self,
        audio_dir: str = "audio",
        model_size: str = "medium",
        language: str = "vi",
        device: str = "auto",
        initial_prompt: Optional[str] = None,
    ):
        """
        Fetch transcripts locally with openai-whisper:
        - Download audio from YouTube
        - Transcribe full audio
        - Return text + timestamped segments
        """
        self.audio_dir = Path(audio_dir)
        self.audio_dir.mkdir(exist_ok=True)

        self.model_size = model_size
        self.language = language
        self.device = _resolve_device(device)
        # Keep Vietnamese hint prompt for transcribing Vietnamese ML lecture audio.
        self.initial_prompt = initial_prompt or (
            "Chủ đề: học sâu, machine learning, logistic regression, CNN, ImageNet."
        )

        print(
            f"🔧 Loading Whisper (openai-whisper) model='{self.model_size}' on {self.device}..."
        )
        self.model = whisper.load_model(self.model_size, device=self.device)
        print("✅ Whisper model ready!")

    def _decode_options(self) -> Dict[str, Any]:
        opts: Dict[str, Any] = {
            "verbose": False,
            "condition_on_previous_text": False,
        }
        if self.language:
            opts["language"] = self.language
        if self.initial_prompt:
            opts["initial_prompt"] = self.initial_prompt
        return opts

    def get_audio_from(self, video_id: str) -> Path:
        """
        Download audio from YouTube and convert to .wav.
        Returns the path to the wav file in self.audio_dir.
        """
        url = f"https://www.youtube.com/watch?v={video_id}"
        raw_outtmpl = str(self.audio_dir / f"{video_id}.%(ext)s")
        final_audio_path = self.audio_dir / f"{video_id}.wav"

        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": raw_outtmpl,
            "quiet": True,
            "no_warnings": True,
            "proxy": "",
        }

        print(f"📥 Downloading audio from YouTube: {url}")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        # Locate downloaded file (any extension; prefer non-.wav if an old wav exists)
        raw_files = glob.glob(str(self.audio_dir / f"{video_id}.*"))
        if not raw_files:
            raise FileNotFoundError(
                f"Downloaded audio file not found for video: {video_id}"
            )

        # Prefer non-.wav source file
        raw_path: Optional[Path] = None
        for p in raw_files:
            if not p.lower().endswith(".wav"):
                raw_path = Path(p)
                break
        if raw_path is None:
            raw_path = Path(raw_files[0])

        # Remove any stale wav file first
        if final_audio_path.exists():
            try:
                final_audio_path.unlink()
            except Exception as e:
                print(f"⚠ Failed to remove old wav file: {final_audio_path} - {e}")

        # Convert to 16kHz mono wav via ffmpeg
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            str(final_audio_path),
        ]
        print("🎬 Running ffmpeg:", " ".join(cmd))
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore"
        )

        if proc.returncode != 0:
            print("❌ ffmpeg error:")
            print(proc.stderr)
            raise RuntimeError("ffmpeg failed converting audio to wav")

        # Remove original file if distinct from wav
        try:
            if raw_path.exists() and raw_path != final_audio_path:
                raw_path.unlink()
        except Exception as e:
            print(f"⚠ Failed to remove original audio file: {raw_path} - {e}")

        if not final_audio_path.exists():
            raise FileNotFoundError("Failed to create WAV file for Whisper")

        print(f"🎧 Converted audio: {final_audio_path}")
        return final_audio_path

    def transcribe_audio_from(
        self,
        audio_path: Union[str, Path],
        show_segments: bool = True,
    ) -> Dict[str, Any]:
        """
        Transcribe one audio file with Whisper (openai-whisper).

        Returns:
            {
              "text": "<plain text (one segment per line)>",
              "segments": [
                  {"start": float, "end": float, "text": str},
                  ...
              ]
            }
        """
        audio_path = Path(audio_path)
        if not audio_path.exists():
            print(f"❌ Audio file does not exist: {audio_path}")
            return {"text": "", "segments": []}

        print(f"📝 Starting transcription: {audio_path}")
        try:
            result = self.model.transcribe(str(audio_path), **self._decode_options())
        except Exception as e:
            print(f"❌ Error transcribing {audio_path}: {e}")
            return {"text": "", "segments": []}

        raw_segments = result.get("segments") or []
        segments: List[Dict[str, Any]] = []

        if show_segments:
            print("\n========== SEGMENTS ==========\n")

        for idx, seg in enumerate(raw_segments):
            start = float(seg.get("start", 0.0))
            end = float(seg.get("end", start))
            text = (seg.get("text") or "").strip()
            if not text:
                continue

            if show_segments:
                print(f"[{idx + 1:03d}] {_fmt_ts(start)} - {_fmt_ts(end)} | {text}")

            segments.append(
                {
                    "start": start,
                    "end": end,
                    "text": text,
                }
            )

        if show_segments:
            print("\n========== DONE ==========\n")

        lines = [s["text"] for s in segments]
        full_text = "\n".join(lines).strip()

        return {
            "text": full_text,
            "segments": segments,
        }

    def fetch_transcript_from(
        self,
        video_id: str,
        cleanup: bool = True,
        show_segments: bool = True,
    ) -> Dict[str, Any]:
        """
        Full pipeline: download audio → transcribe → optionally remove temp audio
        """
        audio_path: Optional[Path] = None
        try:
            audio_path = self.get_audio_from(video_id)
            data = self.transcribe_audio_from(audio_path, show_segments=show_segments)
            return data
        finally:
            if cleanup and audio_path is not None and audio_path.exists():
                try:
                    audio_path.unlink()
                    print(f"🧹 Removed temporary audio file: {audio_path}")
                except Exception as e:
                    print(f"⚠ Failed to remove temporary audio file: {e}")


# --------------------------------------------------------
# Utility functions
# --------------------------------------------------------
def extract_playlist_id(url: str) -> Optional[str]:
    """Extract playlist ID from URL"""
    patterns = [
        r"list=([a-zA-Z0-9_-]+)",
        r"playlist\?list=([a-zA-Z0-9_-]+)",
    ]

    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)

    # Already a bare playlist ID
    if re.match(r"^[a-zA-Z0-9_-]+$", url):
        return url

    return None


def save_json(data: Dict[str, Any], file_path: Union[str, Path]) -> None:
    """Save data to a JSON file"""
    try:
        file_path = Path(file_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"Saved: {file_path}")
    except Exception as e:
        print(f"Error saving file {file_path}: {e}")
        raise


def load_json(file_path: Union[str, Path]) -> Optional[Dict[str, Any]]:
    """Read data from a JSON file"""
    file_path = Path(file_path)
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except Exception as e:
        print(f"Error reading file {file_path}: {e}")
        return None


# --------------------------------------------------------
# Segment normalization & TXT formatting
# --------------------------------------------------------
def normalize_api_segments(raw_segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    API: [{'text':..., 'start':..., 'duration':...}, ...]
    → [{'start':..., 'end':..., 'text':...}, ...]
    """
    norm: List[Dict[str, Any]] = []
    for seg in raw_segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        start = float(seg.get("start", 0.0))
        dur = float(seg.get("duration", 0.0))
        end = start + max(0.0, dur)
        norm.append(
            {
                "start": start,
                "end": end,
                "text": text.replace("\n", " "),
            }
        )
    return norm


def normalize_whisper_segments(
    raw_segments: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Whisper: [{'start':..., 'end':..., 'text':...}]
    → same format as API: [{'start', 'end', 'text'}, ...]
    """
    norm: List[Dict[str, Any]] = []
    for seg in raw_segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        norm.append(
            {
                "start": float(seg.get("start", 0.0)),
                "end": float(seg.get("end", 0.0)),
                "text": text.replace("\n", " "),
            }
        )
    return norm


def segments_to_txt_with_timestamp(segments: List[Dict[str, Any]]) -> str:
    """
    Input:  [{'start':..., 'end':..., 'text':...}]
    Output: multi-line string (one segment per line):
      H:MM:SS - H:MM:SS, content
    """
    lines: List[str] = []
    for seg in segments:
        s_ts = _fmt_ts(seg["start"])
        e_ts = _fmt_ts(seg["end"])
        text = seg["text"]
        lines.append(f"{s_ts} - {e_ts}, {text}")
    return "\n".join(lines)
