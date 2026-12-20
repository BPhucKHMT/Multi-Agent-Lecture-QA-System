"""
Service managing the video catalog from artifacts.
"""

import json as json_lib
import logging
import os
import re
import unicodedata
import uuid
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from pydantic import AnyHttpUrl, ValidationError

logger = logging.getLogger(__name__)

_VIDEO_ID_NAMESPACE = uuid.UUID("f3f5771b-ec86-4f13-9ef2-8f8ca7617d58")


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


def _normalize_search_text(value: str) -> str:
    return _normalize_text(value.replace("đ", "d").replace("Đ", "D"))


def _normalize_video_title(stem: str) -> str:
    cleaned = re.sub(r"\.f\d+$", "", stem, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\d+\s*-\s*", "", cleaned)
    return cleaned.strip()


def _stable_video_uuid(key: str) -> uuid.UUID:
    """Generate a stable UUID from an internal key to match the response schema."""
    return uuid.uuid5(_VIDEO_ID_NAMESPACE, key)


def _video_id(value: object) -> str | None:
    if isinstance(value, str):
        value = value.strip()
        if re.fullmatch(r"[A-Za-z0-9_-]+", value):
            return value
    return None


def _video_url(value: object) -> AnyHttpUrl | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not re.match(r"https?://[^/]", value, re.IGNORECASE):
        return None
    if re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return None
    try:
        url = AnyHttpUrl(value)
    except ValidationError:
        return None
    return url if url.username is None and url.password is None else None


def _source_key(video_id: str | None, url: AnyHttpUrl | None, title: str) -> tuple[str, str]:
    if video_id:
        return "video", video_id
    if url is None:
        return "legacy", title

    path = url.path or ""
    if url.host == "youtu.be":
        video_id = _video_id(path.removeprefix("/"))
    elif url.host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if path == "/watch":
            values = parse_qs(url.query or "").get("v", [])
            if len(values) == 1:
                video_id = _video_id(values[0])
        else:
            match = re.fullmatch(r"/(?:embed|shorts|live)/([^/]+)", path)
            if match:
                video_id = _video_id(match[1])
    return ("video", video_id) if video_id else ("url", str(url))


@lru_cache(maxsize=1)
def _build_video_index() -> list[dict[str, Any]]:
    videos_dir = os.getenv("PUQ_VIDEOS_DIR", "artifacts/videos")
    videos_root = Path(videos_dir)
    if not videos_root.exists() or not videos_root.is_dir():
        logger.warning(f"Videos directory does not exist: {videos_root}")
        return []

    deduped: dict[tuple[str, str, str], dict[str, Any]] = {}

    # Read only from metadata.json (do not scan physical video files to save resources)
    for metadata_file in videos_root.glob("*/metadata.json"):
        course_name = metadata_file.parent.name
        try:
            payload = json_lib.loads(metadata_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            logger.warning(
                "Failed to read metadata at %s: %s", metadata_file, type(exc).__name__
            )
            continue

        videos = payload.get("videos") if isinstance(payload, dict) else None
        if not isinstance(videos, list):
            logger.warning("Invalid video list at %s", metadata_file)
            continue

        skipped = 0
        for video in videos:
            raw_title = video.get("title") if isinstance(video, dict) else None
            title = raw_title.strip() if isinstance(raw_title, str) else ""
            normalized_title = _normalize_video_title(title)
            if not normalized_title or re.search(r"[\ud800-\udfff]", normalized_title):
                skipped += 1
                continue

            video_id = _video_id(video.get("video_id"))
            parsed_url = _video_url(video.get("url"))
            video_url = str(parsed_url) if parsed_url is not None else None
            identity = (course_name, *_source_key(video_id, parsed_url, title))
            # Prefer entries with a valid source ID and URL regardless of metadata ordering.
            rank = (video_id is None, video_url is None, normalized_title, video_url or "")
            if identity in deduped and deduped[identity]["_rank"] <= rank:
                continue

            thumbnail_url = (
                f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if video_id else None
            )

            deduped[identity] = {
                "video_id": video_id,
                "title": normalized_title,
                "course": course_name,
                "thumbnail_url": thumbnail_url,
                "video_url": video_url,
                "file_name": None,  # Do not use local files
                "relative_path": None,
                "file_size_mb": None,
                "_rank": rank,
                "_legacy_key": f"{course_name.lower()}::{_normalize_text(normalized_title)}",
                "_search_key": _normalize_search_text(
                    f"{normalized_title} {course_name} {video_id or ''}"
                ),
            }

        if skipped:
            logger.warning(
                "Skipped %d invalid video records at %s", skipped, metadata_file
            )

    legacy_counts = Counter(item["_legacy_key"] for item in deduped.values())
    for identity, item in deduped.items():
        # Preserve legacy UUID when the title key uniquely identifies one video.
        legacy_key = item["_legacy_key"]
        key = legacy_key if legacy_counts[legacy_key] == 1 else json_lib.dumps(identity)
        item["id"] = _stable_video_uuid(key)

    return sorted(
        deduped.values(),
        key=lambda item: (item["course"].lower(), item["title"].lower(), item["id"]),
    )


def list_videos(query: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    all_videos = _build_video_index()
    safe_page = max(1, page)
    safe_page_size = max(1, min(page_size, 100))

    if not all_videos:
        return {
            "total": 0,
            "page": safe_page,
            "page_size": safe_page_size,
            "total_pages": 0,
            "query": query,
            "videos": [],
        }

    query_text = _normalize_search_text(query)
    if query_text:
        all_videos = [v for v in all_videos if query_text in v.get("_search_key", "")]

    total = len(all_videos)
    total_pages = (total + safe_page_size - 1) // safe_page_size if total > 0 else 0

    if total_pages > 0 and safe_page > total_pages:
        safe_page = total_pages

    start_index = (safe_page - 1) * safe_page_size
    page_items = all_videos[start_index : start_index + safe_page_size]

    return {
        "total": total,
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
        "query": query,
        "videos": [
            {k: v for k, v in item.items() if not k.startswith("_")}
            for item in page_items
        ],
    }
