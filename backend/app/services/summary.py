"""
Video summarization service using GPT-6 Luna via the `get_llm()` factory.
Refactored for the backend structure, with Redis caching support.
"""
import asyncio
import hashlib
import logging
import os
import re
from collections import OrderedDict
from glob import escape
from pathlib import Path

from langchain_core.messages import HumanMessage
from redis.exceptions import RedisError

from src.generation.llm_model import get_llm

logger = logging.getLogger(__name__)

# Fallback cache, capped per process.
_SUMMARY_CACHE_LOCAL_MAX_ENTRIES = 128
_summary_cache_local: OrderedDict[str, str] = OrderedDict()
_HOUR = r"(?:0|[1-9][0-9]*)"
_TIME_PART = r"[0-5][0-9]"
_TIME = rf"{_HOUR}:{_TIME_PART}:{_TIME_PART}"
_TIME_PREFIX = rf"{_HOUR}:(?:{_TIME_PART}:)?(?:[0-5][0-9]?)?"
_TIMESTAMP_ONLY_RANGE = re.compile(
    rf"^[ \t]*{_TIME} -(?: (?:{_HOUR}|{_TIME_PREFIX}|{_TIME},))?[ \t]*$",
    re.MULTILINE,
)


class TranscriptNotFoundError(Exception):
    """No transcript available to summarize."""


class SummaryUnavailableError(Exception):
    """Summary service failed to generate a summary."""


SUMMARY_PROMPT = """\
You are an educational assistant specializing in summarizing video lectures.
Read the following transcript (which may be in Vietnamese) and write a clear summary in English following the exact structure below.
IMPORTANT: Use only information present in the transcript; do not add external information.

Transcript:
{transcript_text}

Return the exact Markdown structure below (use ## for headings, - for bullets, **bold** for key terms, max 600 words):

## 🎯 Lecture Objectives
[1-2 sentences describing what the lecture aims to achieve]

## 📚 Key Concepts
- **[Concept 1]**: [Short 1-sentence explanation]
- **[Concept 2]**: [Short 1-sentence explanation]
- **[Concept 3]**: [Short 1-sentence explanation]

## ✅ Conclusion
[2-3 sentences summarizing the key takeaways learners should remember]

## 💬 Discussion Questions
- [Question 1]
- [Question 2]
- [Question 3]\
"""


def _load_transcript(video_id: str) -> tuple[str, str] | None:
    """Read transcript text and compute its revision hash from the same file bytes."""
    filename = f"{video_id}.txt"
    if Path(filename).name != filename:
        return None
    pattern = f"{escape(video_id)}.[t]xt"

    data_root = Path(os.getenv("PUQ_DATA_DIR", "artifacts/data"))
    if not data_root.is_dir():
        logger.warning(f"Data root does not exist: {data_root}")
        return None

    course_dirs = [path for path in data_root.iterdir() if path.is_dir()]
    for folder, courses, match_index in (
        ("processed_transcripts", reversed(course_dirs), -1),
        ("transcripts", course_dirs, 0),
    ):
        for course_dir in courses:
            matches = [path for path in (course_dir / folder).glob(pattern) if path.stem == video_id]
            if not matches:
                continue
            candidate = matches[match_index]
            try:
                transcript_bytes = candidate.read_bytes()
                transcript_text = transcript_bytes.decode("utf-8")
            except (OSError, UnicodeDecodeError) as error:
                logger.warning(
                    "Unable to read transcript for video_id=%s (%s).", video_id, type(error).__name__
                )
            else:
                transcript_text = transcript_text.replace("\r\n", "\n").replace("\r", "\n")
                if _TIMESTAMP_ONLY_RANGE.sub("", transcript_text).strip():
                    return transcript_text, hashlib.sha256(transcript_bytes).hexdigest()
            break
    return None


async def summarize_video(video_id: str, redis_client=None) -> dict[str, str]:
    """Fetch or generate a summary for a validated video ID."""
    transcript = await asyncio.to_thread(_load_transcript, video_id)
    if transcript is None:
        raise TranscriptNotFoundError
    transcript_text, revision = transcript

    cache_key = f"summary:{video_id}:{revision}"
    if redis_client is not None:
        try:
            cached = await asyncio.to_thread(redis_client.get, cache_key)
            if isinstance(cached, bytes):
                cached = cached.decode("utf-8")
            if isinstance(cached, str) and cached.strip():
                return {"video_id": video_id, "summary": cached}
        except (RedisError, UnicodeError) as error:
            logger.warning("Unable to read Redis summary cache (%s).", type(error).__name__)

    cached = _summary_cache_local.get(cache_key)
    if cached and cached.strip():
        _summary_cache_local.move_to_end(cache_key)
        return {"video_id": video_id, "summary": cached}

    prompt = SUMMARY_PROMPT.format(transcript_text=transcript_text[:24000])
    try:
        response = await get_llm().ainvoke([HumanMessage(content=prompt)])
        summary = response.text().strip()
    except Exception as error:
        logger.error("Failed to generate video summary (%s).", type(error).__name__)
        raise SummaryUnavailableError from None
    if not summary:
        logger.warning("Summary service returned an empty summary.")
        raise SummaryUnavailableError

    _summary_cache_local[cache_key] = summary
    _summary_cache_local.move_to_end(cache_key)
    if len(_summary_cache_local) > _SUMMARY_CACHE_LOCAL_MAX_ENTRIES:
        _summary_cache_local.popitem(last=False)
    if redis_client is not None:
        try:
            await asyncio.to_thread(redis_client.setex, cache_key, 86400 * 7, summary)
        except RedisError as error:
            logger.warning("Unable to write Redis summary cache (%s).", type(error).__name__)

    return {"video_id": video_id, "summary": summary}
