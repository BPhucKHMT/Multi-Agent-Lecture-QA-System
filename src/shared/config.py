"""Shared runtime path configuration for src."""

from __future__ import annotations

import os


def get_path(name: str) -> str:
    """Return a runtime path by key, allowing environment variable overrides."""
    defaults = {
        "data_dir": "artifacts/data",
        "chunks_dir": "artifacts/chunks",
        "vector_db_dir": "artifacts/database_semantic",
        "videos_dir": "artifacts/videos",
        "saved_conversations_dir": "artifacts/saved_conversations",
        "data_extraction_dir": "artifacts/data_extraction",
    }
    env_map = {
        "data_dir": "PUQ_DATA_DIR",
        "chunks_dir": "PUQ_CHUNKS_DIR",
        "vector_db_dir": "PUQ_VECTOR_DB_DIR",
        "videos_dir": "PUQ_VIDEOS_DIR",
        "saved_conversations_dir": "PUQ_SAVED_CONVERSATIONS_DIR",
        "data_extraction_dir": "PUQ_DATA_EXTRACTION_DIR",
    }
    if name not in defaults:
        raise KeyError(f"Unknown runtime path key: {name}")
    return os.getenv(env_map[name], defaults[name])

