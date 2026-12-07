"""FastAPI dependencies — get_current_user, get_admin_user, get_db, get_redis."""

from datetime import datetime, timezone
import logging
from math import ceil
import time
from typing import Optional
import uuid
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy.orm import Session
import redis as redis_lib

from backend.app.core.security import decode_token
from backend.app.db.session import get_db
from backend.app.db.redis import get_redis, is_jti_blacklisted
from backend.app.models.user import User, UserSession

logger = logging.getLogger(__name__)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def get_redis_dep() -> redis_lib.Redis:
    """FastAPI dependency cho Redis client."""
    return get_redis()


async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    redis: redis_lib.Redis = Depends(get_redis_dep),
) -> User:
    """
    Xác thực Access Token và trả về user hiện tại.
    Bắt buộc có Access Token hợp lệ.
    """

    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing access token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise credentials_exc
        email: str = payload.get("sub")
        jti: str = payload.get("jti")
        sid: str = payload.get("sid")
        if not email or not jti or not sid:
            raise credentials_exc
    except JWTError:
        raise credentials_exc

    # Kiểm tra JTI có trong blacklist không (đã logout / bị revoke)
    if is_jti_blacklisted(redis, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked",
        )

    session = db.query(UserSession).filter(UserSession.id == sid).first()
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= datetime.now(timezone.utc)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is no longer active",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.email == email).first()
    if user is None or not user.is_active or user.id != session.user_id:
        raise credentials_exc
    return user


async def get_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Chỉ cho phép admin truy cập."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user


def limit_chat_rate(
    current_user: User = Depends(get_current_user),
    redis_client: redis_lib.Redis = Depends(get_redis_dep),
) -> None:
    """Giới hạn chat theo tài khoản đã xác thực bằng cửa sổ trượt Redis."""
    key = f"rate_limit:chat:user:{current_user.id}"
    limit = 10
    window_seconds = 600

    now = time.time()
    cutoff = now - window_seconds
    member = f"{now}:{uuid.uuid4()}"

    try:
        with redis_client.pipeline() as pipe:
            pipe.zremrangebyscore(key, 0, cutoff)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.expire(key, window_seconds)
            pipe.zrange(key, 0, 0, withscores=True)
            _, _, current_count, _, oldest = pipe.execute()
    except redis_lib.RedisError as e:
        # Duy trì chat cho tài khoản đã xác thực khi Redis không kiểm tra được hạn mức.
        logger.error("Lỗi Redis khi kiểm tra hạn mức chat: %s", e)
        return

    if current_count <= limit:
        return

    try:
        redis_client.zrem(key, member)
    except redis_lib.RedisError as e:
        logger.error("Lỗi Redis khi dọn yêu cầu chat vượt hạn mức: %s", e)

    retry_after = max(1, ceil(oldest[0][1] - cutoff))
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Bạn đã vượt quá giới hạn gửi 10 tin nhắn trong 10 phút. Vui lòng thử lại sau.",
        headers={"Retry-After": str(retry_after)},
    )
