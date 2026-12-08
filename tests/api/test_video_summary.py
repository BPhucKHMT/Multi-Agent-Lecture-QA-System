import os
from collections import OrderedDict
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from redis.exceptions import ConnectionError

from backend.app.api.v1.endpoints import videos
from backend.app.services import summary
from src.data_pipeline.data_loader.utils import write_transcript

SUMMARY = "Đồ thị gồm các đỉnh và các cạnh."
TRANSCRIPT = "Bài giảng thử nghiệm về đồ thị."
TIMESTAMP_HEADER = "0:00:00 - 0:00:08, "


@pytest.fixture
def summary_endpoint(tmp_path, monkeypatch):
    transcript_dir = tmp_path / "CS101" / "processed_transcripts"
    transcript_dir.mkdir(parents=True)
    (transcript_dir / "lecture.txt").write_text(TRANSCRIPT, encoding="utf-8")
    (transcript_dir / "blank.txt").write_text(" \n", encoding="utf-8")
    monkeypatch.setenv("PUQ_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(summary, "_summary_cache_local", OrderedDict())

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
    cache.get.assert_called_once()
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
    cache.setex.assert_called_once_with(cache.get.call_args.args[0], 86400 * 7, SUMMARY)
    assert request("lecture").json() == response.json()
    provider.ainvoke.assert_awaited_once()
    assert caplog.records
    assert SUMMARY not in caplog.text
    assert TRANSCRIPT not in caplog.text


@pytest.mark.parametrize("redis_available", [True, False])
def test_summary_refreshes_after_same_size_transcript_replacement(
    summary_endpoint, tmp_path, redis_available
):
    request, _, provider, cache = summary_endpoint
    transcript = tmp_path / "CS101" / "processed_transcripts" / "lecture.txt"
    replaced = TRANSCRIPT.replace("đồ thị", "đồ mộc")
    assert len(TRANSCRIPT.encode()) == len(replaced.encode())
    stored = {"summary:lecture": "Bản tóm tắt cũ"}

    cache.get.side_effect = stored.get
    cache.setex.side_effect = lambda key, ttl, value: stored.update({key: value})

    def fetch(expected):
        if redis_available:
            summary._summary_cache_local.clear()
        response = request("lecture")
        assert response.status_code == 200
        assert response.json()["summary"] == expected

    fetch(SUMMARY)
    if not redis_available:
        cache.get.side_effect = ConnectionError()
        cache.setex.side_effect = ConnectionError()
    fetch(SUMMARY)
    assert provider.ainvoke.await_count == 1

    stat = transcript.stat()
    transcript.write_text(replaced, encoding="utf-8")
    os.utime(transcript, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    provider.ainvoke.return_value = AIMessage(content="Bản tóm tắt mới")

    fetch("Bản tóm tắt mới")
    fetch("Bản tóm tắt mới")
    assert provider.ainvoke.await_count == 2
    assert replaced in provider.ainvoke.await_args.args[0][0].content

    # Khôi phục Redis sau khi bản mới được tạo trong bộ nhớ cục bộ.
    cache.get.side_effect = stored.get
    assert request("lecture").json()["summary"] == "Bản tóm tắt mới"
    assert provider.ainvoke.await_count == 2

    if not redis_available:
        cache.get.side_effect = ConnectionError()
    transcript.write_text(TRANSCRIPT, encoding="utf-8")
    fetch(SUMMARY)
    assert provider.ainvoke.await_count == 2


@pytest.mark.parametrize(
    "invalid_processed",
    [
        None, b"", b" \n", b"legacy \xff", b"0:00:00 - 0:00:08,",
        b"0:00:00 - 0:00:08,\r\n0:00:08 - 0:00:12",
        b"0:00:00 -", b"0:00:00 - 0:00:",
    ],
)
def test_summary_selects_processed_then_raw_and_reports_missing(
    summary_endpoint, tmp_path, invalid_processed
):
    request, _, provider, cache = summary_endpoint
    course = tmp_path / "CS101"
    processed = course / "processed_transcripts" / "lecture.txt"
    raw_dir = course / "transcripts"
    raw_dir.mkdir()
    raw = raw_dir / "lecture.txt"
    raw.write_text("Bản chép lời gốc", encoding="utf-8")
    stored = {}
    cache.get.side_effect = stored.get
    cache.setex.side_effect = lambda key, ttl, value: stored.update({key: value})

    assert request("lecture").json()["summary"] == SUMMARY
    assert TRANSCRIPT in provider.ainvoke.await_args.args[0][0].content
    raw.write_text("0:00:00 - 0:00:08, Bản chép lời gốc đã sửa", encoding="utf-8")
    assert request("lecture").json()["summary"] == SUMMARY
    if invalid_processed is None:
        processed.unlink()
    else:
        processed.write_bytes(invalid_processed)
    provider.ainvoke.return_value = AIMessage(content="Tóm tắt bản gốc")
    assert request("lecture").json()["summary"] == "Tóm tắt bản gốc"
    assert "Bản chép lời gốc đã sửa" in provider.ainvoke.await_args.args[0][0].content
    assert request("lecture").json()["summary"] == "Tóm tắt bản gốc"

    raw.unlink()
    assert request("lecture").status_code == 404
    assert provider.ainvoke.await_count == 2
    processed.write_text(TRANSCRIPT, encoding="utf-8")
    assert request("lecture").json()["summary"] == SUMMARY
    assert provider.ainvoke.await_count == 2


@pytest.mark.parametrize(
    ("content", "usable"),
    [
        (TIMESTAMP_HEADER[:end], end <= TIMESTAMP_HEADER.index("-"))
        for end in range(2, len(TIMESTAMP_HEADER) + 1)
    ]
    + [
        ("0:49:5", True),
        ("0:49:57 - 12:59:5", False),
        (TIMESTAMP_HEADER + TRANSCRIPT, True),
        (TRANSCRIPT, True),
        ("0", True),
        ("6:00", True),
        ("12:34:56", True),
        ("12:34:56-13:45:00", True),
        ("12:34:56 -13:45:00", True),
        ("12:34:56- 13:45:00", True),
        ("12:34:56  - 13:45:00", True),
        ("12:34:56 -\t13:45:00", True),
        (TIMESTAMP_HEADER + "\n6:00\n16:9", True),
        ("16:9\n4:3", True),
        ("4:3", True),
        ("16:10", True),
    ],
)
def test_summary_preserves_untimed_content_and_rejects_empty_ranges(
    summary_endpoint, tmp_path, content, usable
):
    request, _, provider, cache = summary_endpoint
    course = tmp_path / "CS101"
    processed = course / "processed_transcripts" / "lecture.txt"
    raw = course / "transcripts" / "lecture.txt"
    original = "Bản chép lời gốc."
    processed.write_text(content, encoding="utf-8")
    raw.parent.mkdir()
    raw.write_text(original, encoding="utf-8")

    assert request("lecture").status_code == 200
    expected = content if usable else original
    assert f"Transcript:\n{expected}\n\n" in provider.ainvoke.await_args.args[0][0].content

    processed.unlink()
    raw.write_text(content, encoding="utf-8")
    summary._summary_cache_local.clear()
    assert request("lecture").status_code == (200 if usable else 404)
    assert cache.get.call_count == (2 if usable else 1)
    assert provider.ainvoke.await_count == (2 if usable else 1)
    if usable:
        assert f"Transcript:\n{content}\n\n" in provider.ainvoke.await_args.args[0][0].content


@pytest.mark.parametrize("invalid_raw", [b"", b"0:00:00 - 0:00:", b"\xff"])
def test_summary_preserves_duplicate_match_order(summary_endpoint, tmp_path, invalid_raw):
    request, _, provider, _ = summary_endpoint
    (tmp_path / "CS102").mkdir()
    first, last = list(tmp_path.iterdir())
    for course, marker in ((first, "đầu tiên"), (last, "cuối cùng")):
        for kind in ("processed_transcripts", "transcripts"):
            folder = course / kind
            folder.mkdir(exist_ok=True)
            (folder / "duplicate.txt").write_text(f"{kind} {marker}", encoding="utf-8")

    assert request("duplicate").status_code == 200
    assert "processed_transcripts cuối cùng" in provider.ainvoke.await_args.args[0][0].content
    (last / "processed_transcripts" / "duplicate.txt").write_bytes(b"")
    assert request("duplicate").status_code == 200
    assert "transcripts đầu tiên" in provider.ainvoke.await_args.args[0][0].content
    first_raw = first / "transcripts" / "duplicate.txt"
    first_raw.write_bytes(invalid_raw)
    assert request("duplicate").status_code == 404
    first_raw.unlink()
    assert request("duplicate").status_code == 200
    assert "transcripts cuối cùng" in provider.ainvoke.await_args.args[0][0].content
    (last / "processed_transcripts" / "duplicate.txt").unlink()
    assert request("duplicate").status_code == 200
    assert "processed_transcripts đầu tiên" in provider.ainvoke.await_args.args[0][0].content


def test_summary_rejects_paths_outside_transcript_directory(summary_endpoint, tmp_path):
    request, factory, _, _ = summary_endpoint
    (tmp_path / "CS101" / "private.txt").write_text(TRANSCRIPT, encoding="utf-8")

    assert request("../private").status_code == 404
    factory.assert_not_called()


@pytest.mark.parametrize("case_sensitive", [True, False])
def test_summary_checks_stored_case_before_precedence(
    summary_endpoint, tmp_path, monkeypatch, case_sensitive
):
    request, _, provider, _ = summary_endpoint
    course = tmp_path / "CS101"
    processed = course / "processed_transcripts" / "LeCtUrE.TXT"
    processed.with_name("lecture.txt").unlink()
    processed.write_text(TRANSCRIPT, encoding="utf-8")
    raw = course / "transcripts" / "lecture.txt"
    raw.parent.mkdir()
    raw.write_text("Nội dung bản gốc", encoding="utf-8")

    def platform_glob(folder, pattern):
        if not case_sensitive:
            pattern = pattern.casefold()
        if folder.is_dir():
            for path in folder.iterdir():
                name = path.name if case_sensitive else path.name.casefold()
                if fnmatchcase(name, pattern):
                    yield path

    monkeypatch.setattr(Path, "glob", platform_glob)

    assert request("lecture").status_code == 200
    assert "Nội dung bản gốc" in provider.ainvoke.await_args.args[0][0].content
    assert request("LECTURE").status_code == 404
    assert request("LeCtUrE").status_code == (404 if case_sensitive else 200)
    if not case_sensitive:
        assert TRANSCRIPT in provider.ainvoke.await_args.args[0][0].content

    processed.unlink()
    processed.with_name("lecture.TXT").write_text(TRANSCRIPT, encoding="utf-8")
    assert request("lecture").status_code == 200
    expected = "Nội dung bản gốc" if case_sensitive else TRANSCRIPT
    assert expected in provider.ainvoke.await_args.args[0][0].content

    processed.with_name("lecture.TXT").unlink()
    raw.unlink()
    raw.with_name("lecture.TXT").write_text("Nội dung bản gốc", encoding="utf-8")
    assert request("lecture").status_code == (404 if case_sensitive else 200)
    assert request("LECTURE").status_code == 404


@pytest.mark.parametrize("kind", ["processed_transcripts", "transcripts"])
def test_summary_reads_complete_transcript_during_publication(
    summary_endpoint, tmp_path, monkeypatch, kind
):
    request, _, provider, _ = summary_endpoint
    folder = tmp_path / "CS101" / kind
    folder.mkdir(exist_ok=True)
    transcript = folder / "replacement.txt"
    transcript.write_text(TRANSCRIPT, encoding="utf-8")
    replacement = "Nội dung thay thế hoàn chỉnh"
    replace = Path.replace
    observed = []

    def observe_then_replace(source, destination):
        assert source.parent == transcript.parent
        assert destination == transcript
        assert transcript.read_bytes() == TRANSCRIPT.encode("utf-8")
        response = request("replacement")
        assert response.status_code == 200
        observed.append(response.json()["summary"])
        assert TRANSCRIPT in provider.ainvoke.await_args.args[0][0].content
        return replace(source, destination)

    with monkeypatch.context() as publication:
        publication.setattr(Path, "replace", observe_then_replace)
        write_transcript(transcript, replacement)

    assert observed == [SUMMARY]
    assert transcript.read_bytes() == replacement.encode("utf-8")
    provider.ainvoke.return_value = AIMessage(content="Tóm tắt thay thế")
    assert request("replacement").json()["summary"] == "Tóm tắt thay thế"
    assert replacement in provider.ainvoke.await_args.args[0][0].content

    files = set(folder.iterdir())
    with pytest.raises(UnicodeEncodeError):
        write_transcript(transcript, "\ud800")
    assert transcript.read_bytes() == replacement.encode("utf-8")
    assert set(folder.iterdir()) == files


def test_summary_keeps_lecture_ids_isolated_for_identical_bytes(summary_endpoint, tmp_path):
    request, _, provider, cache = summary_endpoint
    (tmp_path / "CS101" / "processed_transcripts" / "other.txt").write_text(
        TRANSCRIPT, encoding="utf-8"
    )
    stored = {}
    cache.get.side_effect = stored.get
    cache.setex.side_effect = lambda key, ttl, value: stored.update({key: value})

    assert request("lecture").json()["summary"] == SUMMARY
    provider.ainvoke.return_value = AIMessage(content="Tóm tắt khác")
    assert request("other").json()["summary"] == "Tóm tắt khác"
    assert request("lecture").json()["summary"] == SUMMARY
    assert provider.ainvoke.await_count == 2


def test_summary_uses_same_transcript_for_cache_and_prompt(summary_endpoint, tmp_path):
    request, _, provider, cache = summary_endpoint
    transcript = tmp_path / "CS101" / "processed_transcripts" / "lecture.txt"
    replaced = "Nội dung thay thế"

    def replace_transcript_during_cache_read(key):
        transcript.write_text(replaced, encoding="utf-8")

    cache.get.side_effect = replace_transcript_during_cache_read
    assert request("lecture").json()["summary"] == SUMMARY
    assert TRANSCRIPT in provider.ainvoke.await_args.args[0][0].content

    cache.get.side_effect = None
    provider.ainvoke.return_value = AIMessage(content="Tóm tắt thay thế")
    assert request("lecture").json()["summary"] == "Tóm tắt thay thế"
    assert replaced in provider.ainvoke.await_args.args[0][0].content
    assert provider.ainvoke.await_count == 2


def test_summary_bounds_local_cache_across_revisions(summary_endpoint, tmp_path, monkeypatch):
    request, _, provider, _ = summary_endpoint
    transcript = tmp_path / "CS101" / "processed_transcripts" / "lecture.txt"
    monkeypatch.setattr(summary, "_SUMMARY_CACHE_LOCAL_MAX_ENTRIES", 1)

    assert request("lecture").status_code == 200
    transcript.write_text("Nội dung thay thế", encoding="utf-8")
    assert request("lecture").status_code == 200
    assert request("lecture").status_code == 200
    assert provider.ainvoke.await_count == 2

    transcript.write_text(TRANSCRIPT, encoding="utf-8")
    assert request("lecture").status_code == 200
    assert provider.ainvoke.await_count == 3
