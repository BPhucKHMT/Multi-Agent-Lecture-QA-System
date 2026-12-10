"""Cache Redis dùng chung cho câu trả lời từ cùng phiên bản bài giảng."""

import hashlib
import json
import os
from typing import Any

from redis import Redis

from backend.app.core.cache.semantic import is_cache_lookup_allowed, normalize_query
from src.shared.config import get_path

_TTL_SECONDS = 86400
_ANSWER_FIELDS = (
    "type", "text", "video_url", "title", "filename", "start_timestamp",
    "end_timestamp", "confidence",
)


def get_shared_answer(client: Redis, prompt: str) -> tuple[str | None, Any]:
    if not is_cache_lookup_allowed(prompt).allowed:
        return None, None

    # Pipeline thay tệp chunks đã xuất bản bằng thao tác nguyên tử.
    revision = []
    try:
        with os.scandir(get_path("chunks_dir")) as entries:
            for entry in entries:
                name = entry.name
                if name != "semantic_chunks.json" and not (
                    name.startswith("chunks_") and name.endswith(".json")
                ):
                    continue
                if entry.is_file():
                    stat = entry.stat()
                    revision.append((name, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    except FileNotFoundError:
        return None, None

    if not revision:
        return None, None

    data = json.dumps([sorted(revision), normalize_query(prompt)])
    key = f"shared_answer:v1:{hashlib.sha256(data.encode()).hexdigest()}"
    payload = client.get(key)
    if payload is None:
        return key, None
    try:
        return key, json.loads(payload)
    except (ValueError, RecursionError):
        return key, None


def set_shared_answer(client: Redis, key: str, response: dict[str, Any]) -> None:
    answer = {field: response[field] for field in _ANSWER_FIELDS}
    client.set(key, json.dumps(answer, ensure_ascii=False), ex=_TTL_SECONDS)
