"""Backend application configuration — loaded from .env."""
import os
import re
from base64 import b64decode
from hashlib import sha256
from pathlib import Path

from cryptography.x509 import load_der_x509_certificate
from dotenv import load_dotenv
from jose import jwt
from jose.constants import ALGORITHMS
from pydantic import Field
from pydantic_settings import BaseSettings


env_path = Path(__file__).parent.parent.parent.parent / ".env"
load_dotenv(dotenv_path=env_path, override=True)

_JWT_PUBLIC_SAMPLE_SHA256 = {
    "5756b8ddadae1b86b934e5c1bc6c483ff0c723ddf746ee94afc155a9b99ea855",
    "570dad43de1af4c925f92c16a68a50936da42b7dd6fdeb24850507a1199aac89",
}
_JWT_PUBLIC_KEY_FORMAT = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*(?:PUBLIC KEY(?: BLOCK)?|CERTIFICATE)-----"
    rb"|---- BEGIN SSH2 PUBLIC KEY ----"
    rb"|(?:^|\s)(?:ssh-|ecdsa-sha2-|sk-)[\w@.-]+\s+AAAA[A-Za-z0-9+/]+={0,2}(?=\s|$)"
)


def _is_base64_certificate(value: bytes) -> bool:
    try:
        der = b64decode(b"".join(value.split()), validate=True)
        load_der_x509_certificate(der)
    except ValueError:
        return False
    return True


class Settings(BaseSettings):
    # --- App ---
    APP_NAME: str = "PUQ Q&A Backend"
    APP_VERSION: str = "2.0.0"
    DEBUG: bool = False

    # --- Database ---
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")

    # --- Redis ---
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    SHARED_ANSWER_CACHE_ENABLED: bool = False
    SEMANTIC_CACHE_ENABLED: bool = os.getenv("SEMANTIC_CACHE_ENABLED", "True").lower() == "true"
    SEMANTIC_CACHE_BACKEND: str = os.getenv("SEMANTIC_CACHE_BACKEND", "redis_stack")
    SEMANTIC_CACHE_EMBEDDING_MODEL: str = os.getenv(
        "SEMANTIC_CACHE_EMBEDDING_MODEL", "text-embedding-3-small"
    )
    SEMANTIC_CACHE_VECTOR_DIM: int = int(os.getenv("SEMANTIC_CACHE_VECTOR_DIM", "1536"))
    SEMANTIC_CACHE_TOP_K: int = int(os.getenv("SEMANTIC_CACHE_TOP_K", "5"))
    SEMANTIC_CACHE_STRONG_THRESHOLD: float = float(
        os.getenv("SEMANTIC_CACHE_STRONG_THRESHOLD", "0.95")
    )
    SEMANTIC_CACHE_HYBRID_THRESHOLD: float = float(
        os.getenv("SEMANTIC_CACHE_HYBRID_THRESHOLD", "0.90")
    )
    SEMANTIC_CACHE_KEYWORD_OVERLAP: float = float(
        os.getenv("SEMANTIC_CACHE_KEYWORD_OVERLAP", "0.55")
    )
    SEMANTIC_CACHE_TTL_SECONDS: int = int(os.getenv("SEMANTIC_CACHE_TTL_SECONDS", "86400"))

    # --- OpenAI ---
    OPENAI_API_KEY: str = os.getenv("myAPIKey", "")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-6-luna")

    # --- JWT ---
    JWT_SECRET: str | None = Field(default=None, repr=False)
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

    # --- CORS ---
    # Development: allow all origins
    # Production: list explicit domains
    ALLOWED_ORIGINS: list[str] = ["*"]

    def require_jwt_secret(self) -> str:
        secret = self.JWT_SECRET
        if secret is None or secret.strip().casefold() in {
            "",
            "changeme",
            "replace-with-a-unique-random-secret",
        }:
            raise RuntimeError(
                "JWT_SECRET must be configured with a private, randomly generated signing key."
            )
        return secret

    def validate_jwt_signing_key(self) -> None:
        secret = self.require_jwt_secret()
        algorithm = self.JWT_ALGORITHM
        try:
            secret_bytes = secret.encode("utf-8")
        except UnicodeError:
            raise RuntimeError("JWT_SECRET must be a valid UTF-8 string.") from None

        if sha256(secret_bytes).hexdigest() in _JWT_PUBLIC_SAMPLE_SHA256:
            raise RuntimeError("JWT_SECRET must differ from publicly known sample keys.")

        if algorithm in ALGORITHMS.HMAC:
            minimum_bytes = ALGORITHMS.HASHES[algorithm]().digest_size
            if len(secret_bytes) < minimum_bytes:
                raise RuntimeError(
                    f"JWT_SECRET must be at least {minimum_bytes} bytes for {algorithm}."
                )
            if _JWT_PUBLIC_KEY_FORMAT.search(secret_bytes) or _is_base64_certificate(secret_bytes):
                raise RuntimeError("JWT_SECRET for HMAC must be a private secret.")

        try:
            token = jwt.encode({}, secret, algorithm=algorithm)
            jwt.decode(token, secret, algorithms=[algorithm])
        except Exception:
            raise RuntimeError(
                "JWT_SECRET must be able to sign and verify JWTs with the configured JWT_ALGORITHM."
            ) from None

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
