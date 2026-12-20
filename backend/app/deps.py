"""FastAPI dependencies — get_current_user, get_admin_user, get_db, get_redis."""

from datetime import datetime, timezone
import hmac
import logging
import time
from typing import Optional
import uuid
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy.orm import Session
import redis as redis_lib

from backend.app.core.config import settings
from backend.app.core.security import decode_token
from backend.app.db.session import get_db
from backend.app.db.redis import get_redis, is_jti_blacklisted
from backend.app.models.user import User, UserSession
from backend.app.schemas.api import ChatRequest
from backend.app.services.chat import _ChatTurnError, _saved_turn_response

logger = logging.getLogger(__name__)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

_ADMIT_CHAT_REQUEST = """
local key = KEYS[1]
local cutoff, limit, now, member, window_seconds = unpack(ARGV)
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
if redis.call('ZSCORE', key, member) then
    return 1
end
if redis.call('ZCARD', key) >= tonumber(limit) then
    return 0
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, window_seconds)
return 1
"""


def get_redis_dep() -> redis_lib.Redis:
    """FastAPI dependency for the Redis client."""
    return get_redis()


def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    redis: redis_lib.Redis = Depends(get_redis_dep),
) -> User:
    """
    Validate the Access Token and return the current user.
    Requires a valid Access Token.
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

    # Check whether the JTI is blacklisted (logged out / revoked)
    if is_jti_blacklisted(redis, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked",
        )

    try:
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
        db.expunge(user)
        return user
    finally:
        # Return connection to the pool before downstream dependencies need a worker.
        db.rollback()


async def get_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Allow admin users only."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user


def limit_chat_rate(
    body: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_client: redis_lib.Redis = Depends(get_redis_dep),
) -> ChatRequest:
    """Rate-limit chat per authenticated account using a Redis sliding window."""
    if body.turn_id is not None:
        try:
            saved = _saved_turn_response(
                db, current_user.id, body.conversation_id, body.turn_id, body.user_message
            )
        except _ChatTurnError:
            saved = None
        finally:
            db.rollback()
        if saved is not None:
            return body

    secret = settings.JWT_SECRET.encode("utf-8")
    account_digest = hmac.new(
        secret,
        f"chat-quota:{current_user.id}".encode("utf-8"),
        "sha256",
    ).hexdigest()
    key = f"rate_limit:chat:user:{account_digest}"
    limit = 10
    window_seconds = 600

    now = time.time()
    cutoff = now - window_seconds
    member = str(uuid.uuid4())

    try:
        admitted = redis_client.eval(
            _ADMIT_CHAT_REQUEST, 1, key, cutoff, limit, now, member, window_seconds
        )
    except redis_lib.RedisError:
        # Still allow chat when Redis cannot verify the quota.
        logger.error("Redis error while checking chat rate limit")
        return body

    if admitted:
        return body

    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="You have exceeded the limit of 10 messages per 10 minutes. Please try again later.",
    )
