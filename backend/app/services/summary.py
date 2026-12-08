"""
Service tóm tắt video bằng GPT-6 Luna qua factory `get_llm()`.
Refactored cho backend structure mới, sẵn sàng cho Redis cache.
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

# Cache dự phòng, giới hạn số phiên bản tóm tắt trong mỗi tiến trình.
_SUMMARY_CACHE_LOCAL_MAX_ENTRIES = 128
_summary_cache_local: OrderedDict[str, str] = OrderedDict()
_HOUR = r"(?:0|[1-9][0-9]*)"
_TIME_PART = r"[0-5][0-9]"
_TIME = rf"{_HOUR}:{_TIME_PART}:{_TIME_PART}"
_TIME_PREFIX = rf"{_HOUR}:(?:{_TIME_PART}:)?(?:[0-5][0-9]?)?"
_TIMESTAMP_ONLY_LINE = re.compile(
    rf"^[ \t]*(?![1-9][0-9]*:[1-9][0-9]*[ \t]*$)"
    rf"(?:{_TIME_PREFIX}|{_TIME}[ \t]*-(?:[ \t]*(?:{_HOUR}|{_TIME_PREFIX}|{_TIME}[ \t]*,))?)[ \t]*$",
    re.MULTILINE,
)


class TranscriptNotFoundError(Exception):
    """Không có bản chép lời để tóm tắt."""


class SummaryUnavailableError(Exception):
    """Dịch vụ không tạo được tóm tắt."""


SUMMARY_PROMPT = """\
Bạn là trợ lý giáo dục chuyên tóm tắt bài giảng video.
Hãy đọc transcript sau và tạo tóm tắt theo đúng cấu trúc bên dưới.
QUAN TRỌNG: Chỉ dùng thông tin có trong transcript, không tự thêm thông tin bên ngoài.

Transcript:
{transcript_text}

Trả về đúng cấu trúc Markdown sau (dùng ## cho heading, - cho bullet, **bold** cho term chính, tối đa 600 từ):

## 🎯 Mục tiêu bài giảng
[1-2 câu mô tả bài học muốn đạt được gì]

## 📚 Các khái niệm chính
- **[Khái niệm 1]**: [Giải thích ngắn, 1 câu]
- **[Khái niệm 2]**: [Giải thích ngắn, 1 câu]
- **[Khái niệm 3]**: [Giải thích ngắn, 1 câu]

## ✅ Kết luận
[2-3 câu tóm tắt điểm mấu chốt học viên cần nhớ]

## 💬 Gợi ý câu hỏi thảo luận
- [Câu hỏi 1]
- [Câu hỏi 2]
- [Câu hỏi 3]\
"""


def _load_transcript(video_id: str) -> tuple[str, str] | None:
    """Đọc văn bản và tính mã phiên bản từ cùng nội dung tệp."""
    filename = f"{video_id}.txt"
    if Path(filename).name != filename:
        return None
    pattern = f"{escape(video_id)}.[t]xt"

    data_root = Path(os.getenv("PUQ_DATA_DIR", "artifacts/data"))
    if not data_root.is_dir():
        logger.warning(f"Data root không tồn tại: {data_root}")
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
                    "Không đọc được transcript cho video_id=%s (%s).", video_id, type(error).__name__
                )
            else:
                transcript_text = transcript_text.replace("\r\n", "\n").replace("\r", "\n")
                if _TIMESTAMP_ONLY_LINE.sub("", transcript_text).strip():
                    return transcript_text, hashlib.sha256(transcript_bytes).hexdigest()
            break
    return None


async def summarize_video(video_id: str, redis_client=None) -> dict[str, str]:
    """Lấy hoặc tạo bản tóm tắt cho video đã được xác thực mã."""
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
            logger.warning("Không đọc được cache tóm tắt Redis (%s).", type(error).__name__)

    cached = _summary_cache_local.get(cache_key)
    if cached and cached.strip():
        _summary_cache_local.move_to_end(cache_key)
        return {"video_id": video_id, "summary": cached}

    prompt = SUMMARY_PROMPT.format(transcript_text=transcript_text[:24000])
    try:
        response = await get_llm().ainvoke([HumanMessage(content=prompt)])
        summary = response.text().strip()
    except Exception as error:
        logger.error("Không tạo được tóm tắt video (%s).", type(error).__name__)
        raise SummaryUnavailableError from None
    if not summary:
        logger.warning("Dịch vụ trả về tóm tắt rỗng.")
        raise SummaryUnavailableError

    _summary_cache_local[cache_key] = summary
    _summary_cache_local.move_to_end(cache_key)
    if len(_summary_cache_local) > _SUMMARY_CACHE_LOCAL_MAX_ENTRIES:
        _summary_cache_local.popitem(last=False)
    if redis_client is not None:
        try:
            await asyncio.to_thread(redis_client.setex, cache_key, 86400 * 7, summary)
        except RedisError as error:
            logger.warning("Không ghi được cache tóm tắt Redis (%s).", type(error).__name__)

    return {"video_id": video_id, "summary": summary}
