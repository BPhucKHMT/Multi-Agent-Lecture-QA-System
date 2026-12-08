import json
from uuid import UUID

import pytest

from backend.app.services import videos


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
    result = videos.list_videos(query="không tồn tại")

    assert result["total"] == 0
    assert result["videos"] == []
