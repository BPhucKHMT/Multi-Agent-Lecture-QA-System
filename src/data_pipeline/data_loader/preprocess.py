"""
File: preprocess.py
Purpose:
- Scan all transcripts in data/<playlist>/transcripts/
- Detect corrupted transcript files (empty, garbled chars, hallucinations, repetition, language switching, timestamp gaps)
- Proofread spelling via OpenAI API (GPT)
- Refetch corrupted transcripts with Whisper (trying multiple model sizes)
- Save processed files into data/<playlist>/processed_transcripts/
- Preserve original files in transcripts/

Usage:
    python -m src.data_pipeline.data_loader.preprocess                    # Validate all
    python -m src.data_pipeline.data_loader.preprocess --force-refetch    # Refetch corrupted files
    python -m src.data_pipeline.data_loader.preprocess --playlist <n>     # Process one playlist
"""

from __future__ import annotations
from pathlib import Path
from typing import Optional, Tuple
import json
import argparse
import re
import os
import sys
from dotenv import load_dotenv

# Fix Unicode encoding on Windows
if sys.stdout.encoding is None or sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        # Python < 3.7 lacks reconfigure
        pass

from .youtube_fetchers import (
    TranscriptWhisperFetcher,
    normalize_whisper_segments,
    segments_to_txt_with_timestamp,
    save_json,
)
from .llm_utils import correct_transcript_spelling
from .utils import CAPTION_LINE, is_indexable_caption, write_transcript

# =====================================================================
# Paths
# =====================================================================
ROOT_DIR = Path(__file__).resolve().parents[3]
DATA_ROOT = ROOT_DIR / "data"

# Load env
load_dotenv()


# =====================================================================
# TranscriptValidator - Corruption detection
# =====================================================================
class TranscriptValidator:
    """Detect corrupted or low-quality transcripts."""

    @staticmethod
    def is_corrupted(text: str) -> Tuple[bool, str]:
        """
        Check whether a transcript is corrupted.
        Returns: (is_corrupted: bool, reason: str)
        """
        if not text or len(text.strip()) < 50:
            return True, "empty_or_too_short"

        # Ratio of unexpected characters
        weird_chars = sum(
            1 for c in text if not c.isalnum() and c not in " .,!?-\n'\"()[]:"
        )
        if len(text) > 0 and weird_chars / len(text) > 0.3:
            return True, "too_many_weird_chars"

        # 1. Detect Whisper hallucinations (keep Vietnamese outro phrases for the Vietnamese lecture corpus)
        hallucination_patterns = [
            "thank you for watching",
            "subscribe to my channel",
            "like and subscribe",
            "cảm ơn các bạn đã xem",
            "đăng ký kênh",
            "nhấn like",
            "nhấn subscribe",
            "don't forget to subscribe",
            "thanks for watching",
        ]
        text_lower = text.lower()
        repeated_count = sum(text_lower.count(p) for p in hallucination_patterns)
        if repeated_count > 5:
            return True, "whisper_hallucination"

        # 2. Detect consecutive line repetition
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        if len(lines) > 5:
            consecutive_repeats = 0
            for i in range(len(lines) - 1):
                # Strip leading timestamp
                text1 = re.sub(r"^\d+:\d+:\d+ - \d+:\d+:\d+,\s*", "", lines[i])
                text2 = re.sub(r"^\d+:\d+:\d+ - \d+:\d+:\d+,\s*", "", lines[i + 1])

                if text1 == text2:
                    consecutive_repeats += 1
                    if consecutive_repeats >= 3:
                        return True, "excessive_line_repetition"
                else:
                    consecutive_repeats = 0

        # 3. Detect excessive word repetition
        words = text.split()
        if len(words) > 10:
            unique_ratio = len(set(words)) / len(words)
            if unique_ratio < 0.1:
                return True, "excessive_word_repetition"

        # 4. Detect unexpected language switching away from Vietnamese source lectures
        latin_chars = sum(1 for c in text if c.isalpha() and ord(c) < 128)
        vietnamese_chars = sum(1 for c in text if c.isalpha() and ord(c) >= 128)
        total_chars = latin_chars + vietnamese_chars

        if total_chars > 100:
            if latin_chars / total_chars > 0.8:
                english_words = [
                    "the",
                    "and",
                    "is",
                    "are",
                    "was",
                    "were",
                    "have",
                    "has",
                    "will",
                    "can",
                ]
                english_count = sum(1 for word in english_words if word in text_lower)
                if english_count >= 5:
                    return True, "language_switched_to_english"

        # 5. Detect large timestamp discontinuities
        timestamp_pattern = r"(\d+):(\d+):(\d+) - (\d+):(\d+):(\d+)"
        timestamps = re.findall(timestamp_pattern, text)

        if len(timestamps) > 2:
            gaps = []
            for i in range(len(timestamps) - 1):
                # End time of current line
                h1, m1, s1 = (
                    int(timestamps[i][3]),
                    int(timestamps[i][4]),
                    int(timestamps[i][5]),
                )
                end_time1 = h1 * 3600 + m1 * 60 + s1

                # Start time of next line
                h2, m2, s2 = (
                    int(timestamps[i + 1][0]),
                    int(timestamps[i + 1][1]),
                    int(timestamps[i + 1][2]),
                )
                start_time2 = h2 * 3600 + m2 * 60 + s2

                gap = start_time2 - end_time1
                gaps.append(gap)

            # Flag gaps exceeding 60 seconds
            if any(gap > 60 for gap in gaps):
                return True, "timestamp_discontinuous"

        return False, "ok"


# =====================================================================
# LLMSpellChecker - LLM spell checking (OpenAI)
# =====================================================================
class LLMSpellChecker:
    """Spell checker backed by an OpenAI LLM."""

    def __init__(self):
        print("[OK] LLM spell checker (OpenAI) ready")

    def correct_text(self, text: str) -> tuple[str, bool]:
        """Return corrected text and whether every batch succeeded."""
        lines = text.split('\n')
        batch_size = 20  # Correct 20 lines per batch
        corrected_lines = []
        all_batches_corrected = True

        print(f"   (Batching: {len(lines)} lines -> {len(lines)//batch_size + 1} batch(es))")

        def caption_times(batch: str):
            timestamps = []
            for line in batch.splitlines():
                if not line.strip():
                    continue
                match = CAPTION_LINE.fullmatch(line.strip())
                if not match:
                    return None
                timestamps.append((*match.group(1, 2), is_indexable_caption(line)))
            return timestamps

        for i in range(0, len(lines), batch_size):
            batch = "\n".join(lines[i:i + batch_size])
            if not batch.strip():
                continue

            corrected_batch = correct_transcript_spelling(batch)
            original_times = caption_times(batch)
            if corrected_batch and original_times and caption_times(corrected_batch) == original_times:
                corrected_lines.append(corrected_batch)
            else:
                # Preserve original batch on API error to avoid losing data
                corrected_lines.append(batch)
                all_batches_corrected = False

        return "\n".join(corrected_lines), all_batches_corrected


# =====================================================================
# TranscriptPreprocessor - Main
# =====================================================================
class TranscriptPreprocessor:
    """Main transcript preprocessing module."""

    def __init__(self, use_llm: bool = True):
        self.validator = TranscriptValidator()

        if use_llm:
            self.spell_checker = LLMSpellChecker()
        else:
            self.spell_checker = None

        self.whisper_fetcher = None

    def process_all_playlists(self, force_refetch: bool = False):
        """Process all playlists in data/."""
        if not DATA_ROOT.exists():
            print(f"[WARN] Data directory not found: {DATA_ROOT}")
            return

        for playlist_folder in DATA_ROOT.iterdir():
            if not playlist_folder.is_dir():
                continue
            if playlist_folder.name in ["logs"]:
                continue

            print(f"\n{'=' * 70}")
            print(f"📂 Playlist: {playlist_folder.name}")
            print(f"{'=' * 70}")
            self.process_playlist(playlist_folder, force_refetch)

    def process_playlist(self, playlist_folder: Path, force_refetch: bool = False):
        """Process one playlist."""
        transcripts_dir = playlist_folder / "transcripts"
        if not transcripts_dir.exists():
            print(f"[SKIP] No transcripts directory found, skipping")
            return

        # Create processed_transcripts directory
        processed_dir = playlist_folder / "processed_transcripts"
        processed_dir.mkdir(exist_ok=True)
        print(f"[DIR] Output folder: {processed_dir.resolve()}\n")

        # Load metadata for video titles and indices
        metadata_file = playlist_folder / "metadata.json"
        video_info = {}  # {video_id: {"title": ..., "index": ...}}
        if metadata_file.exists():
            try:
                metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
                for idx, video in enumerate(metadata.get("videos", []), start=1):
                    video_info[video["video_id"]] = {
                        "title": video.get("title", "Unknown"),
                        "index": idx,
                    }
            except Exception as e:
                print(f"[WARN] Unable to read metadata: {e}")

        audio_dir = playlist_folder / "audio"
        corrupted_log = playlist_folder / "corrupted_transcripts.json"
        corrupted_data = []

        txt_files = list(transcripts_dir.glob("*.txt"))
        if not txt_files:
            print("[SKIP] No transcript files found")
            return

        print(f"[STAT] Found {len(txt_files)} transcript(s)\n")

        processed_count = 0
        skipped_count = 0

        for txt_file in txt_files:
            video_id = txt_file.stem
            info = video_info.get(video_id, {"title": "Unknown", "index": "?"})

            print(f"\n{'─' * 70}")
            print(f"[SEARCH] Video #{info['index']}: {info['title']}")
            print(f"📄 Source: {txt_file.resolve()}")

            # Read original transcript
            try:
                text = txt_file.read_text(encoding="utf-8")
            except Exception as e:
                print(f"[ERR] Failed to read file: {e}")
                skipped_count += 1
                continue

            # Skip if already processed
            output_file = processed_dir / f"{video_id}.txt"

            if output_file.exists() and not force_refetch:
                print(f"[SKIP] Already processed, skipping")
                skipped_count += 1
                continue

            # 1. Validate
            is_corrupted, reason = self.validator.is_corrupted(text)

            if is_corrupted:
                print(f"[ERR] Corrupted file: {reason}")
                corrupted_data.append(
                    {
                        "video_id": video_id,
                        "video_index": info["index"],
                        "title": info["title"],
                        "reason": reason,
                        "source_path": str(txt_file.relative_to(playlist_folder.parent)),
                    }
                )

                if force_refetch:
                    print(f"[RETRY] Refetching transcript...")
                    refetched_text = self._refetch_transcript(video_id, audio_dir)

                    if refetched_text:
                        write_transcript(output_file, refetched_text)
                        print(f"💾 Saved: {output_file.resolve()}")
                        processed_count += 1
                    else:
                        print(f"[WARN] Unable to refetch, skipping file")
                        skipped_count += 1
                else:
                    print(f"[WARN] Pass --force-refetch to refetch automatically")
                    skipped_count += 1
                continue

            # 2. File OK - Spell-check with LLM
            print(f"[OK] File OK")
            final_text = text
            correction_succeeded = True

            if self.spell_checker:
                print(f"[EDIT] Proofreading with LLM...")
                corrected, correction_succeeded = self.spell_checker.correct_text(text)

                if corrected:
                    # Re-validate after correction
                    is_corrupted_after, reason_after = self.validator.is_corrupted(
                        corrected
                    )

                    if is_corrupted_after:
                        print(f"[WARN] LLM output failed validation ({reason_after})")
                        correction_succeeded = False
                    else:
                        if corrected != text:
                            print(f"[OK] Spelling corrected")
                        else:
                            print(f"[SKIP] No changes needed")
                        final_text = corrected
                else:
                    print(f"[WARN] LLM error")
                    correction_succeeded = False
            else:
                print(f"[SKIP] Skipping spell check (no OpenAI API key)")

            # 3. Save to processed_transcripts
            if not write_transcript(output_file, final_text, replace_existing=correction_succeeded):
                print("[SKIP] Keeping existing processed transcript")
                skipped_count += 1
                continue
            print(f"💾 Saved: {output_file.resolve()}")
            processed_count += 1

        # Save corrupted files log
        if corrupted_data:
            save_json({"corrupted_files": corrupted_data}, corrupted_log)
            print(f"\n📋 Saved corrupted files report: {corrupted_log.resolve()}")
            print(f"   Total corrupted files: {len(corrupted_data)}")

        # Summary
        print(f"\n{'=' * 70}")
        print(f"[STAT] SUMMARY:")
        print(f"   [OK] Processed: {processed_count}")
        print(f"   [SKIP] Skipped: {skipped_count}")
        print(f"   [ERR] Corrupted: {len(corrupted_data)}")
        print(f"{'=' * 70}")

    def _refetch_transcript(self, video_id: str, audio_dir: Path) -> Optional[str]:
        """
        Refetch a transcript with Whisper, trying larger model sizes on failure.
        Returns: transcript text or None
        """
        model_sizes = ["base", "small", "medium", "large"]

        try:
            for model_size in model_sizes:
                print(f"   [RETRY] Trying Whisper model '{model_size}'...")

                try:
                    fetcher = TranscriptWhisperFetcher(
                        audio_dir=str(audio_dir), model_size=model_size
                    )

                    whisper_data = fetcher.fetch_transcript_from(
                        video_id,
                        cleanup=False,  # Keep audio to retry other model sizes
                        show_segments=False,
                    )

                    if not whisper_data or not whisper_data.get("segments"):
                        print(f"   [WARN] Model '{model_size}' returned no segments")
                        continue

                    segments = normalize_whisper_segments(whisper_data["segments"])
                    txt = segments_to_txt_with_timestamp(segments)

                    is_corrupted, reason = self.validator.is_corrupted(txt)

                    if is_corrupted:
                        print(f"   [WARN] Model '{model_size}' still failed validation: {reason}")
                        continue

                    print(f"   [OK] Succeeded with model '{model_size}'!")
                    self._cleanup_audio(video_id, audio_dir)
                    return txt

                except Exception as e:
                    print(f"   [ERR] Error with model '{model_size}': {e}")
                    continue

            print(f"   [ERR] All Whisper models failed")
            self._cleanup_audio(video_id, audio_dir)
            return None

        except Exception as e:
            print(f"   [ERR] Refetch error: {e}")
            self._cleanup_audio(video_id, audio_dir)
            return None

    def _cleanup_audio(self, video_id: str, audio_dir: Path):
        """Remove temporary audio file."""
        try:
            audio_file = audio_dir / f"{video_id}.wav"
            if audio_file.exists():
                audio_file.unlink()
                print(f"   [CLEAN] Removed temporary audio")
        except Exception as e:
            print(f"   [WARN] Failed to remove audio: {e}")


# =====================================================================
# CLI
# =====================================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Transcript Preprocessor - Version 2.0",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Process all playlists (validate + spell check)
  python -m src.data_pipeline.data_loader.preprocess
  
  # Process all + refetch corrupted files
  python -m src.data_pipeline.data_loader.preprocess --force-refetch
  
  # Process a single playlist
  python -m src.data_pipeline.data_loader.preprocess --playlist "cs431-cac-ki-thuat-hoc-sau-va-ung-dung"
        """,
    )

    parser.add_argument(
        "--force-refetch",
        action="store_true",
        help="Automatically refetch corrupted transcripts with Whisper",
    )

    parser.add_argument(
        "--playlist", type=str, help="Process only one playlist (folder name)"
    )

    parser.add_argument(
        "--api-key",
        type=str,
        help="OpenAI API key (myAPIKey). Defaults to the myAPIKey env var",
    )

    args = parser.parse_args()

    # Override API key if passed on CLI
    if args.api_key:
        os.environ["myAPIKey"] = args.api_key

    preprocessor = TranscriptPreprocessor(use_llm=True)

    if args.playlist:
        playlist_folder = DATA_ROOT / args.playlist
        if not playlist_folder.exists():
            print(f"[ERR] Playlist not found: {args.playlist}")
        else:
            preprocessor.process_playlist(playlist_folder, args.force_refetch)
    else:
        preprocessor.process_all_playlists(args.force_refetch)
