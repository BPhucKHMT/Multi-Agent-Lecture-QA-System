import json
import uuid
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.v1.endpoints import videos as videos_endpoint
from backend.app.services import videos
from backend.app.services.videos import _build_video_index


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    monkeypatch.setenv("PUQ_VIDEOS_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(videos_endpoint.router, prefix="/api/v1")
    app.dependency_overrides[videos_endpoint.get_current_user] = lambda: object()
    _build_video_index.cache_clear()

    def write(course, payload):
        directory = tmp_path / course
        directory.mkdir(exist_ok=True)
        (directory / "metadata.json").write_text(json.dumps(payload), encoding="utf-8")
        _build_video_index.cache_clear()

    with TestClient(app) as client:
        yield client, write
    _build_video_index.cache_clear()


def test_catalog_preserves_sources_courses_and_legacy_ids(catalog):
    client, write = catalog
    ordinary_url = "https://www.youtube.com/watch?v=v1&list=playlist"
    first_course = [
        {"title": "01 - Opening", "video_id": "v1", "url": ordinary_url},
        {"title": "02 - Introduction", "video_id": "v2"},
        {"title": "03 - Introduction", "video_id": "v3"},
        {"title": "Introduction", "video_id": "v2"},
        {"title": "Alternate Title", "url": "https://youtu.be/v3?t=30"},
        {"title": "Legacy Lecture"},
        {"title": "Legacy Lecture"},
    ]
    write("CS101", {"videos": first_course})
    write("CS102", {"videos": [{"title": "Introduction", "video_id": "v3"}]})

    response = client.get("/api/v1/videos")
    assert response.status_code == 200
    result = response.json()
    assert result["total"] == 5
    items = result["videos"]
    assert len({item["id"] for item in items}) == 5
    assert {
        (item["course"], item["title"], item["video_id"]) for item in items
    } == {
        ("CS101", "Opening", "v1"),
        ("CS101", "Introduction", "v2"),
        ("CS101", "Introduction", "v3"),
        ("CS101", "Legacy Lecture", None),
        ("CS102", "Introduction", "v3"),
    }
    namespace = uuid.UUID("f3f5771b-ec86-4f13-9ef2-8f8ca7617d58")
    ordinary = next(item for item in items if item["video_id"] == "v1")
    legacy = next(item for item in items if item["title"] == "Legacy Lecture")
    assert ordinary["id"] == str(uuid.uuid5(namespace, "cs101::opening"))
    assert ordinary["video_url"] == ordinary_url
    assert ordinary["thumbnail_url"] == "https://i.ytimg.com/vi/v1/hqdefault.jpg"
    assert legacy["id"] == str(uuid.uuid5(namespace, "cs101::legacy lecture"))
    assert legacy["video_url"] is None

    write("CS101", {"videos": list(reversed(first_course))})
    assert client.get("/api/v1/videos").json() == result
    page = client.get("/api/v1/videos", params={
        "query": "Introduction", "page_size": 2, "page": 2,
    }).json()
    assert (page["total"], page["total_pages"], len(page["videos"])) == (3, 2, 1)


def test_catalog_skips_malformed_records_and_keeps_valid_siblings(catalog, caplog):
    client, write = catalog
    write("root-list", [])
    write("bad-videos", {"videos": {"title": "Bad Entry"}})
    write("no-videos", {})
    write("CS101", {"videos": [
        None,
        "Bad Entry",
        {"video_id": "missing-title"},
        {"title": None},
        {"title": 9},
        {"title": "01 - "},
        {"title": "Valid Lecture", "video_id": "healthy"},
        {"title": "Legacy Lecture", "video_id": None, "url": None},
        {"title": "Broken Optional Fields", "video_id": ["bad"], "url": {}},
    ]})
    write("CS102", {"videos": [{"title": "Other Course", "video_id": "other"}]})

    response = client.get("/api/v1/videos")
    assert response.status_code == 200
    items = {item["title"]: item for item in response.json()["videos"]}
    assert set(items) == {"Valid Lecture", "Legacy Lecture", "Broken Optional Fields", "Other Course"}
    assert items["Valid Lecture"]["video_id"] == "healthy"
    assert items["Other Course"]["video_id"] == "other"
    for title in ("Legacy Lecture", "Broken Optional Fields"):
        assert all(items[title][key] is None for key in ("video_id", "video_url", "thumbnail_url"))
    assert "Skipped 6 invalid video records" in caplog.text


@pytest.mark.parametrize("bad_url", [
    "javascript:alert(1)", "//example.test/video", "https://", "https:example.test",
    "https://example.test:bad/video", "https://user:password@example.test/video",
])
def test_catalog_omits_malformed_urls_without_dropping_lecture(catalog, bad_url):
    client, write = catalog
    write("CS101", {"videos": [{"title": "Lecture", "video_id": "v1", "url": bad_url}]})

    response = client.get("/api/v1/videos")
    assert response.status_code == 200
    item, = response.json()["videos"]
    assert item["video_id"] == "v1"
    assert item["video_url"] is None
    assert item["thumbnail_url"] == "https://i.ytimg.com/vi/v1/hqdefault.jpg"


def test_catalog_distinguishes_url_only_sources_with_the_same_title(catalog):
    client, write = catalog
    urls = [
        "https://example.test/lecture/1",
        "https://example.test/lecture/2",
    ]
    write("CS101", {"videos": [{"title": "Introduction", "url": url} for url in [*urls, urls[0]]]})

    response = client.get("/api/v1/videos")
    assert response.status_code == 200
    items = response.json()["videos"]
    assert sorted(item["video_url"] for item in items) == urls
    assert len({item["id"] for item in items}) == 2


@pytest.fixture
def video_catalog(tmp_path, monkeypatch):
    course = tmp_path / "CS101"
    course.mkdir()
    (course / "metadata.json").write_text(
        json.dumps(
            {
                "videos": [
                    {"title": "01 - Đồ thị và cây", "video_id": "graph01"},
                    {"title": "02 - Nhập môn", "video_id": "intro01"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PUQ_VIDEOS_DIR", str(tmp_path))
    videos._build_video_index.cache_clear()
    yield
    videos._build_video_index.cache_clear()


@pytest.mark.parametrize(
    "query",
    ["Đồ thị", "đồ thị", "do thi", "DO THỊ", "ĐỒ thi", "do thi va cay CS101 graph01"],
)
def test_catalog_matches_vietnamese_search_with_or_without_accents(video_catalog, query):
    result = videos.list_videos(query=query, page=2, page_size=1)

    assert result["query"] == query
    assert (result["total"], result["page"], result["page_size"], result["total_pages"]) == (
        1, 1, 1, 1,
    )
    lecture, = result["videos"]
    assert lecture["title"] == "Đồ thị và cây"
    assert lecture["video_id"] == "graph01"
    assert lecture["id"] == UUID("9822c721-c148-5f88-a5ea-1d5a4fe88818")


def test_catalog_search_without_matches(video_catalog):
    result = videos.list_videos(query="does not exist")

    assert result["total"] == 0
    assert result["videos"] == []
