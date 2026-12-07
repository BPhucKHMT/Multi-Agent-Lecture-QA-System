import secrets

import pytest


@pytest.fixture
def jwt_secret(monkeypatch):
    from backend.app.core.config import Settings, settings

    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("JWT_SECRET", secret)
    monkeypatch.setattr(settings, "JWT_SECRET", Settings(_env_file=None).JWT_SECRET)
    return secret
