import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.data_pipeline.data_loader import utils

LOADER = "src.data_pipeline.data_loader"
OLD = "Bản chép lời đầy đủ đã được xuất bản trước đó."
NEW = "Nội dung bài giảng giải thích cách biểu diễn một đồ thị."


@pytest.fixture
def youtube(monkeypatch):
    payload = {
        "playlist_id": "course",
        "videos": [{"video_id": "lecture", "title": "Bài giảng"}],
    }
    fetchers = SimpleNamespace(
        PlaylistMetadataFetch=lambda _: SimpleNamespace(
            playlist_name="course", convert_to_json_data=lambda: payload,
        ),
        TranscriptAPIFetcher=Mock(),
        TranscriptWhisperFetcher=Mock(),
        normalize_api_segments=lambda segments: [segment for segment in segments if segment.strip()],
        normalize_whisper_segments=lambda segments: [segment for segment in segments if segment.strip()],
        segments_to_txt_with_timestamp="\n".join,
        extract_playlist_id=lambda value: value,
        save_json=Mock(),
    )
    monkeypatch.setitem(sys.modules, f"{LOADER}.youtube_fetchers", fetchers)
    return fetchers


@pytest.mark.parametrize("replies", [[NEW, None], [NEW, " "], ["ngắn", "ngắn"]])
def test_failed_correction_keeps_processed_transcript_and_allows_first_publish(
    tmp_path, youtube, replies
):
    module = runpy.run_module(f"{LOADER}.preprocess")
    correct = Mock(side_effect=replies * 2 + [NEW, NEW])
    module["correct_transcript_spelling"] = correct
    preprocessor = module["TranscriptPreprocessor"]()
    raw_folder = tmp_path / "transcripts"
    raw_folder.mkdir()
    raw = "\n".join(f"{index} {NEW}" for index in range(21))
    (raw_folder / "lecture.txt").write_text(raw, encoding="utf-8")
    output = tmp_path / "processed_transcripts" / "lecture.txt"

    preprocessor.process_playlist(tmp_path, force_refetch=True)
    expected = f"{NEW}\n20 {NEW}" if replies[0] == NEW else raw
    assert output.read_text(encoding="utf-8") == expected

    output.write_text(OLD, encoding="utf-8")
    preprocessor.process_playlist(tmp_path, force_refetch=True)
    assert output.read_text(encoding="utf-8") == OLD

    preprocessor.process_playlist(tmp_path, force_refetch=True)
    assert output.read_text(encoding="utf-8") == f"{NEW}\n{NEW}"


@pytest.mark.parametrize("whisper_segments", [[" "], [NEW]])
def test_empty_raw_generation_does_not_publish(tmp_path, youtube, whisper_segments):
    module = runpy.run_module(f"{LOADER}.coordinator")
    module.update(DATA_ROOT=tmp_path, LOGS_DIR=tmp_path / "logs", INDEX_FILE=tmp_path / "index.json")
    output = tmp_path / "course" / "transcripts" / "lecture.txt"

    def fetch_api(_):
        if whisper_segments != [NEW]:
            output.write_text(OLD, encoding="utf-8")
        return [" "]

    youtube.TranscriptAPIFetcher.return_value.fetch_transcript_from.side_effect = fetch_api
    whisper = youtube.TranscriptWhisperFetcher.return_value
    whisper.fetch_transcript_from.return_value = {"segments": whisper_segments}
    coordinator = module["DataCoordinator"](sleep_between_videos=0)

    coordinator.process_playlist("course")

    assert output.read_text(encoding="utf-8") == (NEW if whisper_segments == [NEW] else OLD)
    whisper.fetch_transcript_from.assert_called_once()
    assert coordinator.index["playlists"][0]["failed_videos"] == (whisper_segments != [NEW])


@pytest.mark.parametrize(("winerror", "failures", "attempts"), [(32, 1, 2), (32, 3, 3), (5, 1, 1)])
def test_publication_retries_only_windows_sharing_violations(
    tmp_path, monkeypatch, winerror, failures, attempts
):
    output = tmp_path / "lecture.txt"
    output.write_text(OLD, encoding="utf-8")
    replace = Path.replace
    staged = []
    pause = Mock()

    def replace_after_conflict(temporary, destination):
        staged.append(temporary)
        assert temporary.read_text(encoding="utf-8") == NEW
        assert destination.read_text(encoding="utf-8") == OLD
        if len(staged) <= failures:
            error = PermissionError("replace")
            error.winerror = winerror
            raise error
        return replace(temporary, destination)

    monkeypatch.setattr(Path, "replace", replace_after_conflict)
    monkeypatch.setattr(utils, "sleep", pause)

    if failures < attempts:
        utils.write_transcript(output, NEW)
    else:
        with pytest.raises(PermissionError):
            utils.write_transcript(output, NEW)

    assert len(staged) == attempts
    assert len(set(staged)) == 1
    assert pause.call_count == attempts - 1
    assert output.read_text(encoding="utf-8") == (NEW if failures < attempts else OLD)
    assert list(tmp_path.iterdir()) == [output]
