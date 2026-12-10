import secrets

import pytest


@pytest.fixture
def chat_body_without_quota():
    from backend.app.schemas.api import ChatRequest

    def validated_body(body: ChatRequest) -> ChatRequest:
        return body

    return validated_body


@pytest.fixture
def jwt_secret(monkeypatch):
    from backend.app.core.config import Settings, settings

    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("JWT_SECRET", secret)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    configured = Settings(_env_file=None)
    monkeypatch.setattr(settings, "JWT_SECRET", configured.JWT_SECRET)
    monkeypatch.setattr(settings, "JWT_ALGORITHM", configured.JWT_ALGORITHM)
    return secret
