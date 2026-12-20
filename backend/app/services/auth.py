"""Auth service — Register, Login, Refresh Token, Logout."""

from datetime import datetime, timedelta, timezone
import uuid

from psycopg2.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import redis

from backend.app.core.security import (
    verify_password,
    get_password_hash,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_token,
)
from backend.app.db.redis import blacklist_jti, is_jti_blacklisted
from backend.app.models.user import User, UserSession, AuditLog
from backend.app.core.config import settings
from fastapi import HTTPException, status
from jose import JWTError


_EMAIL_TAKEN = "Email is already registered"
_USERNAME_TAKEN = "Username is already taken"
_REGISTRATION_CONFLICTS = {
    "ix_users_email": _EMAIL_TAKEN,
    "ix_users_username": _USERNAME_TAKEN,
}


def register_user(db: Session, email: str, username: str, password: str) -> User:
    """Create a new account. Raises 409 if email/username already exists."""
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_EMAIL_TAKEN
        )
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_USERNAME_TAKEN
        )

    user = User(
        email=email,
        username=username,
        password_hash=get_password_hash(password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        error = exc.orig
        if not isinstance(error, UniqueViolation) or error.diag.table_name != User.__tablename__:
            raise
        detail = _REGISTRATION_CONFLICTS.get(error.diag.constraint_name)
        if detail is None:
            raise
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from exc
    db.refresh(user)
    return user


def login_user(
    db: Session,
    redis_client: redis.Redis,
    email: str,
    password: str,
    device_id: str = "unknown",
    user_agent: str = None,
    ip_address: str = None,
) -> tuple[str, str]:
    """
    Verify login credentials and issue JWT Access + Refresh tokens.
    Returns (access_token, refresh_token).
    """
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Account has been deactivated"
        )

    # Create a new session with a fresh token_family_id
    family_id = uuid.uuid4()
    session_id = uuid.uuid4()
    expire = datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )

    refresh_token, _ = create_refresh_token(
        str(user.email), str(session_id), str(family_id)
    )
    access_token = create_access_token(user.email, sid=str(session_id))

    session = UserSession(
        id=session_id,
        user_id=user.id,
        device_id=device_id,
        user_agent=user_agent,
        ip_address=ip_address,
        refresh_token_hash=hash_token(refresh_token),
        token_family_id=family_id,
        expires_at=expire,
    )
    db.add(session)

    # Update last_login_at
    user.last_login_at = datetime.now(timezone.utc)

    # Audit log
    db.add(AuditLog(user_id=user.id, action="login", metadata_json={"ip": ip_address}))
    db.commit()

    return access_token, refresh_token


def rotate_refresh_token(
    db: Session,
    redis_client: redis.Redis,
    old_refresh_token: str,
) -> tuple[str, str]:
    """
    JWT Rotation with reuse detection.
    Returns (new_access_token, new_refresh_token).
    """
    invalid_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Refresh token is invalid or expired",
    )
    try:
        payload = decode_token(old_refresh_token)
        if payload.get("type") != "refresh":
            raise invalid_exc
        old_jti = payload["jti"]
        sid = payload["sid"]
        email = payload["sub"]
    except (JWTError, KeyError):
        raise invalid_exc

    # Check JTI in Redis blacklist (already used)
    if is_jti_blacklisted(redis_client, old_jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has already been used — possible replay attack",
        )

    # Look up session by ID
    session = db.query(UserSession).filter(UserSession.id == sid).first()

    # Reuse Detection: hash mismatch → old token was reused
    if not session or hash_token(old_refresh_token) != session.refresh_token_hash:
        if session:
            # Revoke all tokens in the same family
            _revoke_family(db, session.token_family_id)
            db.add(
                AuditLog(
                    user_id=session.user_id,
                    action="reuse_detected",
                    metadata_json={"family_id": str(session.token_family_id)},
                )
            )
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected — logged out from all devices",
        )

    # Issue a new token pair
    new_access_token = create_access_token(email, sid=sid)
    new_refresh_token, _ = create_refresh_token(
        email, sid, str(session.token_family_id)
    )

    # Update hash in DB
    session.refresh_token_hash = hash_token(new_refresh_token)
    session.expires_at = datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )
    db.commit()

    # Add old JTI to Redis blacklist (TTL = remaining access token lifetime)
    ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    blacklist_jti(redis_client, old_jti, ttl)

    return new_access_token, new_refresh_token


def logout_user(
    db: Session,
    redis_client: redis.Redis,
    access_jti: str,
    user_id: uuid.UUID,
    session_id: uuid.UUID | None = None,
) -> None:
    """Log out — blacklist access JTI and revoke the session."""
    ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    blacklist_jti(redis_client, access_jti, ttl)
    if session_id is not None:
        session = (
            db.query(UserSession)
            .filter(
                UserSession.id == session_id,
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
            .first()
        )
        if session:
            session.revoked_at = datetime.now(timezone.utc)
    db.add(AuditLog(user_id=user_id, action="logout"))
    db.commit()


def _revoke_family(db: Session, family_id: uuid.UUID) -> None:
    """Revoke all sessions belonging to the same token_family_id."""
    now = datetime.now(timezone.utc)
    sessions = (
        db.query(UserSession)
        .filter(
            UserSession.token_family_id == family_id,
            UserSession.revoked_at.is_(None),
        )
        .all()
    )
    for s in sessions:
        s.revoked_at = now
