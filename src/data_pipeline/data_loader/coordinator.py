"""
File: coordinator.py
Purpose:
- Coordinate the YouTube data collection pipeline for a playlist
- Fetch playlist metadata
- Fetch transcripts (prefer API → Whisper fallback)
- Normalize and save transcripts to .txt
- Update playlists_index.json to manage multiple playlists
- Support reading from config.yaml to process multiple playlists automatically

Directory structure (relative to repo root, e.g. Rag_QABot/):
- Rag_QABot/
    - loader/
        - youtube_fetchers.py
        - coordinator.py   (this file)
    - config.yaml       (config file)
    - data/
        - playlists_index.json
        - logs/
        - <playlist_folder>/
            - metadata.json
            - transcripts/
                - <video_id>.txt
            - audio/        (temporary audio for Whisper; .wav files removed after)
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Any, Optional
import json
import datetime
import argparse
import time
import yaml

from src.shared.config import get_path
from .utils import atomic_write, playlist_folder, write_transcript

# ================================================================
# Import from youtube_fetchers.py
#   NOTE: this file lives in the same directory as coordinator.py
#   Run with: python -m src.data_pipeline.data_loader.coordinator from repo root
# ================================================================
from .youtube_fetchers import (
    PlaylistMetadataFetch,
    TranscriptAPIFetcher,
    TranscriptWhisperFetcher,
    normalize_api_segments,
    normalize_whisper_segments,
    segments_to_txt_with_timestamp,
    extract_playlist_id,
)

# =====================================================================
# Path: data/ sits at the configured artifact data_dir
# =====================================================================
# __file__ = <root>/src/ingestion/data_loader/coordinator.py
# parents[0] = <root>/src/ingestion/data_loader
# parents[1] = <root>/src/ingestion
# parents[2] = <root>/src
# parents[3] = <root>
ROOT_DIR = Path(__file__).resolve().parents[3]
_data_dir = Path(get_path("data_dir"))
DATA_ROOT = _data_dir if _data_dir.is_absolute() else ROOT_DIR / _data_dir
LOGS_DIR = DATA_ROOT / "logs"
INDEX_FILE = DATA_ROOT / "playlists_index.json"
CONFIG_FILE = ROOT_DIR / "config.yaml"


# =====================================================================
# Helper
# =====================================================================
def ensure_dirs() -> None:
    """Create data/ and data/logs/ directories if they do not exist"""
    DATA_ROOT.mkdir(exist_ok=True)
    LOGS_DIR.mkdir(exist_ok=True)


def load_index() -> Dict[str, Any]:
    """Read playlists_index.json (returns an empty structure if missing)"""
    if not INDEX_FILE.exists():
        return {"playlists": []}
    try:
        return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"playlists": []}


def save_index(data: Dict[str, Any]) -> None:
    """Save playlists_index.json"""
    INDEX_FILE.parent.mkdir(exist_ok=True)
    INDEX_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"💾 Updated index: {INDEX_FILE}")


def upsert_index(
    index: Dict[str, Any], playlist_info: Dict[str, Any], folder_name: str
) -> None:
    """
    Update or insert a playlist entry in playlists_index.json
    """
    pid = playlist_info["playlist_id"]
    playlists = index.setdefault("playlists", [])

    for item in playlists:
        if item["playlist_id"] == pid:
            item.update(
                {
                    "title": playlist_info.get("title"),
                    "folder_name": folder_name,
                    "total_videos": playlist_info.get("total_videos"),
                    "processed_videos": playlist_info.get("processed_videos"),
                    "failed_videos": playlist_info.get("failed_videos"),
                    "updated_at": datetime.datetime.now().isoformat(),
                }
            )
            return

    playlists.append(
        {
            "playlist_id": pid,
            "folder_name": folder_name,
            "title": playlist_info.get("title"),
            "total_videos": playlist_info.get("total_videos"),
            "processed_videos": playlist_info.get("processed_videos", 0),
            "failed_videos": playlist_info.get("failed_videos", 0),
            "created_at": datetime.datetime.now().isoformat(),
        }
    )


def save_txt(content: str, path: str | Path) -> str:
    """
    Save content to a .txt file
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_transcript(path, content)
    print(f"💾 Saved transcript TXT: {path}")
    return str(path)


def is_youtube_block_error(err: Exception | str) -> bool:
    """
    Detect YouTube IP blocking errors from the message
    """
    msg = str(err)
    return "YouTube is blocking requests from your IP" in msg


# =====================================================================
# COORDINATOR
# =====================================================================
class DataCoordinator:
    def __init__(self, sleep_between_videos: float = 2.0):
        """
        sleep_between_videos: pause duration (seconds) between videos
        to reduce the chance of YouTube IP blocking.
        """
        ensure_dirs()
        self.index = load_index()
        self.api_fetcher = TranscriptAPIFetcher()
        self.sleep_between_videos = sleep_between_videos

    # ------------------------------------------------------------
    # Run pipeline for 1 playlist
    # ------------------------------------------------------------
    def process_playlist(self, playlist_url_or_id: str, limit: Optional[int] = None) -> str:
        """
        playlist_url_or_id: playlist URL or ID
        limit: optional cap on videos to process (None processes all)
        """
        pid = extract_playlist_id(playlist_url_or_id)
        if not pid:
            raise ValueError("No valid playlist ID found!")

        print(f"🔎 Processing playlist: {pid}")
        meta_fetcher = PlaylistMetadataFetch(pid)
        playlist_data = meta_fetcher.convert_to_json_data()
        if playlist_data.get("playlist_id") != pid:
            raise ValueError(f"Metadata does not match playlist: {pid}")

        # Playlist folder: data/<playlist_folder>/
        playlist_dir = playlist_folder(DATA_ROOT, pid, meta_fetcher.playlist_name)
        folder_name = playlist_dir.name
        playlist_dir.mkdir(parents=True, exist_ok=True)

        # Save metadata.json
        metadata_path = playlist_dir / "metadata.json"
        atomic_write(metadata_path, json.dumps(playlist_data, ensure_ascii=False, indent=2).encode("utf-8"))

        # Transcripts directory: data/<playlist_folder>/transcripts/
        transcripts_dir = playlist_dir / "transcripts"
        transcripts_dir.mkdir(exist_ok=True)

        # Audio directory per playlist: data/<playlist_folder>/audio/
        audio_dir = playlist_dir / "audio"
        audio_dir.mkdir(exist_ok=True)

        # Whisper fetcher uses this playlist's audio_dir
        whisper_fetcher = TranscriptWhisperFetcher(audio_dir=str(audio_dir))

        # Write log: data/logs/<playlist_folder>.log
        log_file = LOGS_DIR / f"{folder_name}.log"
        log_f = log_file.open("a", encoding="utf-8")
        log_f.write(f"\n\n=== Process start {datetime.datetime.now()} ===\n")

        videos = playlist_data["videos"]
        if limit is not None:
            videos = videos[:limit]

        total_videos = len(videos)
        success_count = 0
        fail_count = 0

        # Flag tracking whether YouTube has blocked our IP
        blocked_by_youtube = False

        # ------------------------------------------------------------
        # Iterate through each video in the playlist
        # ------------------------------------------------------------
        for idx, vid in enumerate(videos, start=1):
            video_id = vid["video_id"]
            video_title = vid["title"]

            if blocked_by_youtube:
                msg = "⛔ Skipping video due to earlier YouTube IP block."
                print(msg)
                log_f.write(msg + "\n")
                fail_count += 1
                continue

            log_f.write(
                f"\n>>> VIDEO {idx}/{total_videos}: {video_id} | {video_title}\n"
            )
            print(f"\n🎬 VIDEO {idx}/{total_videos}: {video_id} | {video_title}")

            txt_path = transcripts_dir / f"{video_id}.txt"

            # Skip if transcript already exists
            if txt_path.exists():
                print("⏭ Transcript already exists, skipping.")
                log_f.write("⏭ Skipped (exists)\n")
                success_count += 1
                time.sleep(self.sleep_between_videos)
                continue

            # --------------------------------------------------------
            # 1) Try API transcript
            # --------------------------------------------------------
            api_segments = None
            try:
                api_segments = self.api_fetcher.fetch_transcript_from(video_id)
            except Exception as e:
                print(f"⚠ API transcript error: {e}")
                log_f.write(f"⚠ API error: {e}\n")
                if is_youtube_block_error(e):
                    blocked_by_youtube = True

            if api_segments and not blocked_by_youtube:
                segments = normalize_api_segments(api_segments)
                txt = segments_to_txt_with_timestamp(segments)
                if txt.strip():
                    save_txt(txt, txt_path)
                    log_f.write("✓ API transcript OK\n")
                    print("📄 API transcript fetched successfully.")
                    success_count += 1
                    time.sleep(self.sleep_between_videos)
                    continue

            # --------------------------------------------------------
            # 2) Fallback → Whisper
            # --------------------------------------------------------
            if blocked_by_youtube:
                msg = "⛔ YouTube IP blocked → skipping Whisper fallback to avoid spam."
                print(msg)
                log_f.write(msg + "\n")
                fail_count += 1
                continue

            print("⚠ API transcript unavailable → falling back to Whisper...")
            log_f.write("⚠ API failed → Whisper\n")

            try:
                whisper_data = whisper_fetcher.fetch_transcript_from(
                    video_id, cleanup=True, show_segments=True
                )
                segments = normalize_whisper_segments(whisper_data["segments"])
                txt = segments_to_txt_with_timestamp(segments)
                if not txt.strip():
                    raise ValueError("Whisper returned an empty transcript.")
                save_txt(txt, txt_path)
                success_count += 1
                log_f.write("✓ Whisper transcript OK\n")
            except Exception as e:
                err_msg = f"❌ Whisper failed: {e}"
                print(err_msg)
                log_f.write(err_msg + "\n")
                fail_count += 1
                if is_youtube_block_error(e):
                    blocked_by_youtube = True

            # Pause briefly after each video
            time.sleep(self.sleep_between_videos)

        # ------------------------------------------------------------
        # Update playlists_index.json
        # ------------------------------------------------------------
        playlist_data["processed_videos"] = success_count
        playlist_data["failed_videos"] = fail_count

        upsert_index(self.index, playlist_data, folder_name)
        save_index(self.index)

        log_f.write(
            f"\n=== Done {datetime.datetime.now()} | success={success_count}, fail={fail_count} ===\n"
        )
        log_f.close()

        print("\n🎉 Playlist pipeline complete!")
        print(f"📁 Saved to: {playlist_dir}")
        print(f"📄 Log: {log_file}")
        if blocked_by_youtube:
            print(
                "⛔ Note: Signs of YouTube IP blocking detected; consider waiting before retrying."
            )

        return folder_name


# =====================================================================
# CONFIG-BASED COORDINATOR
# =====================================================================
class ConfigBasedCoordinator:
    """
    Config-driven coordinator reading from config.yaml
    to discover and process playlists automatically
    """

    def __init__(self, config_path: Optional[str] = None):
        if config_path is None:
            config_path = str(CONFIG_FILE)

        self.config_path = Path(config_path)
        self.config = self._load_config()

        # Load settings
        settings = self.config.get("settings", {})
        sleep = settings.get("sleep_between_videos", 2.0)

        self.coordinator = DataCoordinator(sleep_between_videos=sleep)

    def _load_config(self) -> Dict[str, Any]:
        """Load config.yaml"""
        if not self.config_path.exists():
            print(f"⚠️ Config file not found: {self.config_path}")
            print("   Creating sample config.yaml...")
            self._create_sample_config()
            return self._load_config()

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception as e:
            print(f"❌ Error reading config: {e}")
            return {}

    def _create_sample_config(self):
        """Create a sample config.yaml"""
        sample = {
            "playlists": [
                {
                    "url": "https://www.youtube.com/playlist?list=PLxxxxxx",
                    "enabled": True,
                },
            ],
            "settings": {
                "sleep_between_videos": 2.0,
                "limit_per_playlist": None,
            },
        }
        CONFIG_FILE.parent.mkdir(exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            yaml.dump(sample, f, allow_unicode=True, default_flow_style=False)
        print(f"✅ Created sample config: {CONFIG_FILE}")

    def process_all_enabled_playlists(self):
        """Process all enabled playlists in config"""
        playlists = self.config.get("playlists", [])
        if not playlists:
            print("⚠️ No playlists found in config")
            return

        enabled_playlists = [p for p in playlists if p.get("enabled", True)]

        if not enabled_playlists:
            print("⚠️ No playlists enabled in config")
            return

        print(f"📋 Found {len(enabled_playlists)} playlist(s) to process\n")

        for idx, playlist in enumerate(enabled_playlists, 1):
            url = playlist["url"]
            print(f"\n{'=' * 60}")
            print(f"📌 Playlist {idx}/{len(enabled_playlists)}")
            print(f"🔗 URL: {url}")
            print(f"{'=' * 60}\n")

            try:
                limit = self.config["settings"].get("limit_per_playlist")
                self.coordinator.process_playlist(url, limit=limit)
            except Exception as e:
                print(f"❌ Error processing playlist: {e}")
                continue

        print("\n🎉 Finished processing all playlists!")

    def add_playlist(self, url: str, enabled: bool = True):
        """Add a new playlist to config"""
        playlists = self.config.setdefault("playlists", [])

        # Check duplicates
        if any(p["url"] == url for p in playlists):
            print("⚠️ Playlist already exists in config")
            return False

        playlists.append({"url": url, "enabled": enabled})
        self._save_config()
        print(f"✅ Added playlist to config: {url}")
        return True

    def _save_config(self):
        """Save config.yaml"""
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.dump(self.config, f, allow_unicode=True, default_flow_style=False)


# =====================================================================
# CLI
# =====================================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="YouTube Data Coordinator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Process 1 playlist (single mode)
  python -m src.data_pipeline.data_loader.coordinator --playlist "https://youtube.com/playlist?list=PLxxx"
  
  # Process all playlists from config.yaml
  python -m src.data_pipeline.data_loader.coordinator --config
  
  # Add a playlist to config
  python -m src.data_pipeline.data_loader.coordinator --add-playlist "https://youtube.com/playlist?list=PLxxx"
        """,
    )

    # Single-playlist mode
    parser.add_argument(
        "--playlist", type=str, help="Playlist URL or ID (single-playlist mode)"
    )

    # Config-based mode
    parser.add_argument("--config", action="store_true", help="Run using config.yaml")

    parser.add_argument(
        "--add-playlist", type=str, help="Add a new playlist to config.yaml"
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum videos to process (e.g. 5). Default: process all.",
    )

    parser.add_argument(
        "--sleep",
        type=float,
        default=2.0,
        help="Seconds to pause between videos to avoid YouTube blocking. Default: 2.0",
    )

    args = parser.parse_args()

    if args.config:
        # Config-based mode
        config_coord = ConfigBasedCoordinator()
        config_coord.process_all_enabled_playlists()

    elif args.add_playlist:
        # Add playlist to config
        config_coord = ConfigBasedCoordinator()
        config_coord.add_playlist(args.add_playlist)

    elif args.playlist:
        # Single-playlist mode
        coord = DataCoordinator(sleep_between_videos=args.sleep)
        coord.process_playlist(args.playlist, limit=args.limit)

    else:
        parser.print_help()
