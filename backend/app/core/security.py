"""Security utilities — sign/verify JWT, hash passwords."""

from datetime import datetime, timedelta, timezone
from typing import Any, Union
import hashlib
import uuid

from jose import jwt
from passlib.context import CryptContext

from backend.app.core.config import settings

pwd_context = CryptContext(
    schemes=["argon2"],
    argon2__time_cost=1,
    argon2__memory_cost=16384,
    argon2__parallelism=1,
    deprecated="auto"
)


# --- Password ---


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


# --- Token ---


def create_access_token(
    subject: Union[str, Any], jti: str = None, sid: str = None
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {
        "sub": str(subject),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "jti": jti or str(uuid.uuid4()),
        "type": "access",
    }
    if sid:
        payload["sid"] = str(sid)
    return jwt.encode(
        payload, settings.require_jwt_secret(), algorithm=settings.JWT_ALGORITHM
    )


def create_refresh_token(
    subject: Union[str, Any], sid: str, family_id: str
) -> tuple[str, str]:
    """Return (token, jti) so jti can be blacklisted after rotation."""
    jti = str(uuid.uuid4())
    expire = datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )
    payload = {
        "sub": str(subject),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "jti": jti,
        "sid": str(sid),
        "fid": str(family_id),
        "type": "refresh",
    }
    token = jwt.encode(
        payload, settings.require_jwt_secret(), algorithm=settings.JWT_ALGORITHM
    )
    return token, jti


def decode_token(token: str) -> dict:
    """Decode a token. Raises JWTError if invalid."""
    return jwt.decode(
        token, settings.require_jwt_secret(), algorithms=[settings.JWT_ALGORITHM]
    )


def hash_token(token: str) -> str:
    """Compute SHA-256 hash of a token for DB storage (never store raw tokens)."""
    return hashlib.sha256(token.encode()).hexdigest()
