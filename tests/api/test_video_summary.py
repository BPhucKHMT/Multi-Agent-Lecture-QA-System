from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from redis.exceptions import ConnectionError

from backend.app.api.v1.endpoints import videos
from backend.app.services import summary


SUMMARY = "Đồ thị gồm các đỉnh và các cạnh."
TRANSCRIPT = "Bài giảng thử nghiệm về đồ thị."


@pytest.fixture
def summary_endpoint(tmp_path, monkeypatch):
    transcript_dir = tmp_path / "CS101" / "processed_transcripts"
    transcript_dir.mkdir(parents=True)
    (transcript_dir / "lecture.txt").write_text(TRANSCRIPT, encoding="utf-8")
    (transcript_dir / "blank.txt").write_text(" \n", encoding="utf-8")
    monkeypatch.setenv("PUQ_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(summary, "_summary_cache_local", {})

    provider = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=SUMMARY)))
    factory = Mock(return_value=provider)
    monkeypatch.setattr(summary, "get_llm", factory)
    cache = Mock(spec=["get", "setex"])
    cache.get.return_value = None

    app = FastAPI()
    app.include_router(videos.router, prefix="/api/v1")
    app.dependency_overrides[videos.get_current_user] = lambda: object()
    app.dependency_overrides[videos.get_redis] = lambda: cache

    with TestClient(app, raise_server_exceptions=False) as client:
        def request(video_id):
            return client.post("/api/v1/videos/summary", json={"video_id": video_id})

        yield request, factory, provider, cache


@pytest.mark.parametrize(("video_id", "status"), [("", 422), (" \t", 422), ("unknown", 404), ("blank", 404)])
def test_invalid_summary_requests_skip_provider(summary_endpoint, video_id, status):
    request, factory, _, cache = summary_endpoint
    response = request(video_id)

    assert response.status_code == status
    assert "summary" not in response.json()
    factory.assert_not_called()
    cache.setex.assert_not_called()
    assert summary._summary_cache_local == {}


@pytest.mark.parametrize("failure", ["factory", "invocation", "empty"])
def test_provider_failure_returns_503_without_caching(summary_endpoint, caplog, failure):
    request, factory, provider, cache = summary_endpoint
    if failure == "factory":
        factory.side_effect = RuntimeError(TRANSCRIPT)
    elif failure == "invocation":
        provider.ainvoke.side_effect = RuntimeError(TRANSCRIPT)
    else:
        provider.ainvoke.return_value = AIMessage(content="  ")

    response = request("lecture")

    assert response.status_code == 503
    assert response.json() == {"detail": "Dịch vụ tóm tắt tạm thời không khả dụng. Vui lòng thử lại."}
    cache.setex.assert_not_called()
    assert summary._summary_cache_local == {}
    assert TRANSCRIPT not in caplog.text


@pytest.mark.parametrize("cached", [SUMMARY, SUMMARY.encode("utf-8")])
def test_redis_hit_skips_provider(summary_endpoint, cached):
    request, factory, _, cache = summary_endpoint
    cache.get.return_value = cached

    response = request(" lecture ")

    assert response.status_code == 200
    assert response.json() == {"video_id": "lecture", "summary": SUMMARY}
    cache.get.assert_called_once_with("summary:lecture")
    cache.setex.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize("operation", ["get", "setex"])
def test_cache_failure_preserves_summary(summary_endpoint, caplog, operation):
    request, _, provider, cache = summary_endpoint
    getattr(cache, operation).side_effect = ConnectionError(SUMMARY)

    response = request("lecture")

    assert response.status_code == 200
    assert response.json() == {"video_id": "lecture", "summary": SUMMARY}
    assert TRANSCRIPT in provider.ainvoke.await_args.args[0][0].content
    cache.setex.assert_called_once_with("summary:lecture", 86400 * 7, SUMMARY)
    assert request("lecture").json() == response.json()
    provider.ainvoke.assert_awaited_once()
    assert caplog.records
    assert SUMMARY not in caplog.text
    assert TRANSCRIPT not in caplog.text
