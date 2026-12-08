"""
Service tóm tắt video bằng GPT-6 Luna qua factory `get_llm()`.
Refactored cho backend structure mới, sẵn sàng cho Redis cache.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Dict

from langchain_core.messages import HumanMessage
from redis.exceptions import RedisError

from src.generation.llm_model import get_llm

logger = logging.getLogger(__name__)

# Cache in-memory (Dự phòng cho Redis)
_summary_cache_local: Dict[str, str] = {}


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


def _build_transcript_index() -> Dict[str, str]:
    """Map video_id -> đường dẫn transcript từ artifacts/data."""
    # Lấy path từ ENV hoặc default
    data_dir = os.getenv("PUQ_DATA_DIR", "artifacts/data")
    data_root = Path(data_dir)
    index: Dict[str, str] = {}
    
    if not data_root.exists() or not data_root.is_dir():
        logger.warning(f"Data root không tồn tại: {data_root}")
        return index

    for course_dir in data_root.iterdir():
        if not course_dir.is_dir():
            continue
        for sub_dir_name in ("processed_transcripts", "transcripts"):
            transcript_dir = course_dir / sub_dir_name
            if not transcript_dir.exists() or not transcript_dir.is_dir():
                continue
            for transcript_file in transcript_dir.glob("*.txt"):
                video_id = transcript_file.stem
                if video_id not in index or sub_dir_name == "processed_transcripts":
                    index[video_id] = str(transcript_file)
    return index


def _load_transcript(video_id: str) -> str:
    """Đọc transcript text từ artifacts/data theo video_id."""
    transcript_map = _build_transcript_index()
    transcript_path = transcript_map.get(video_id)
    if not transcript_path:
        return ""
    try:
        return Path(transcript_path).read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        logger.warning(f"Không đọc được transcript cho video_id={video_id}: {e}")
        return ""


async def summarize_video(video_id: str, redis_client=None) -> Dict[str, str]:
    """Lấy hoặc tạo bản tóm tắt cho video đã được xác thực mã."""
    cache_key = f"summary:{video_id}"
    if redis_client is not None:
        try:
            cached = await asyncio.to_thread(redis_client.get, cache_key)
            if isinstance(cached, bytes):
                cached = cached.decode("utf-8")
            if isinstance(cached, str) and cached.strip():
                return {"video_id": video_id, "summary": cached}
        except (RedisError, UnicodeError) as error:
            logger.warning("Không đọc được cache tóm tắt Redis (%s).", type(error).__name__)

    cached = _summary_cache_local.get(video_id)
    if cached and cached.strip():
        return {"video_id": video_id, "summary": cached}

    transcript_text = await asyncio.to_thread(_load_transcript, video_id)
    if not transcript_text.strip():
        raise TranscriptNotFoundError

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

    _summary_cache_local[video_id] = summary
    if redis_client is not None:
        try:
            await asyncio.to_thread(redis_client.setex, cache_key, 86400 * 7, summary)
        except RedisError as error:
            logger.warning("Không ghi được cache tóm tắt Redis (%s).", type(error).__name__)

    return {"video_id": video_id, "summary": summary}
