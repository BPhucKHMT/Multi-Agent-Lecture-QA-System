"""Endpoints xử lý tóm tắt video."""

from fastapi import APIRouter, Depends, HTTPException

# from sqlalchemy.orm import Session
import redis

from backend.app.schemas.api import (
    VideoSummaryRequest,
    VideoSummaryResponse,
    VideoListResponse,
)

# from backend.app.db.session import get_db
from backend.app.db.redis import get_redis
from backend.app.deps import get_current_user
from backend.app.models.user import User
from backend.app.services import summary as summary_service
from backend.app.services import videos as videos_service

router = APIRouter(prefix="/videos", tags=["videos"])


@router.get("", response_model=VideoListResponse)
async def get_videos(
    query: str = "",
    page: int = 1,
    page_size: int = 20,
    current_user: User = Depends(get_current_user),
):
    """
    Lấy danh sách video (Summary Hub).
    """
    return videos_service.list_videos(query=query, page=page, page_size=page_size)


@router.post("/summary", response_model=VideoSummaryResponse)
async def get_video_summary(
    body: VideoSummaryRequest,
    current_user: User = Depends(get_current_user),
    redis_client: redis.Redis = Depends(get_redis),
):
    """
    Lấy tóm tắt bài giảng video (có cache).
    """
    try:
        result = await summary_service.summarize_video(
            video_id=body.video_id, redis_client=redis_client
        )
    except summary_service.TranscriptNotFoundError:
        raise HTTPException(
            status_code=404, detail="Không tìm thấy bản chép lời cho video này."
        ) from None
    except summary_service.SummaryUnavailableError:
        raise HTTPException(
            status_code=503,
            detail="Dịch vụ tóm tắt tạm thời không khả dụng. Vui lòng thử lại.",
        ) from None

    return VideoSummaryResponse(**result)
