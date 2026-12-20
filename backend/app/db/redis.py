"""Redis client factory for the backend.

This module provides two singleton Redis clients with distinct purposes:
- `get_redis()`: text client (`decode_responses=True`) for auth, blacklisting,
  rate limiting, and general string key/value operations.
- `get_redis_binary()`: bytes client (`decode_responses=False`) for Redis Stack
  semantic caching because vector embeddings are stored as binary bytes.

Separating the two clients prevents UTF-8 decode errors on binary embedding bytes
when using the RediSearch vector index.
"""

from typing import Optional
import redis
from backend.app.core.config import settings

# Upstash uses rediss:// (SSL), natively supported by redis-py
_redis_client: Optional[redis.Redis] = None
_redis_binary_client: Optional[redis.Redis] = None


def get_redis() -> redis.Redis:
    """Return the singleton Redis text client for general key/value operations."""
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_timeout=5,
            socket_connect_timeout=5,
        )
    return _redis_client


def get_redis_binary() -> redis.Redis:
    """Return the singleton Redis bytes client for the Redis Stack vector cache."""
    global _redis_binary_client
    if _redis_binary_client is None:
        _redis_binary_client = redis.from_url(
            settings.REDIS_URL,
            decode_responses=False,
            socket_timeout=5,
            socket_connect_timeout=5,
        )
    return _redis_binary_client


# --- Helpers ---
def blacklist_jti(redis_client: redis.Redis, jti: str, ttl_seconds: int) -> None:
    """Add a JWT ID to the blacklist until the token expires.

    Used on logout or token revocation so unexpired access tokens cannot continue
    to be used. TTL must match the token's remaining lifetime.
    """
    redis_client.setex(f"auth:revoked_jti:{jti}", ttl_seconds, "1")


def is_jti_blacklisted(redis_client: redis.Redis, jti: str) -> bool:
    """Check whether a JTI is blacklisted."""
    return redis_client.exists(f"auth:revoked_jti:{jti}") == 1
