import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.data_pipeline.data_loader import utils
from src.shared.config import get_path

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


@pytest.mark.parametrize("failure", [None, " ", "truncated", "reordered", "empty-segment"])
def test_failed_correction_keeps_processed_transcript_and_allows_first_publish(
    tmp_path, youtube, failure
):
    module = runpy.run_module(f"{LOADER}.preprocess")
    preprocessor = module["TranscriptPreprocessor"]()
    raw_folder = tmp_path / "transcripts"
    raw_folder.mkdir()
    lines = [f"0:00:{index:02d} - 0:00:{index + 1:02d}, {NEW} Ví dụ {index}." for index in range(21)]
    raw = "\n".join(lines)
    (raw_folder / "lecture.txt").write_text(raw, encoding="utf-8")
    output = tmp_path / "processed_transcripts" / "lecture.txt"
    corrected = raw.replace("biểu diễn", "mô tả")
    corrected_lines = corrected.splitlines()
    first_batch = "\n".join(corrected_lines[:20])
    if failure == "truncated":
        replies = (corrected_lines[0], corrected_lines[20])
    elif failure == "reordered":
        replies = ("\n".join(reversed(corrected_lines[:20])), corrected_lines[20])
    elif failure == "empty-segment":
        replies = (first_batch.rsplit(",", 1)[0] + ",", corrected_lines[20])
    else:
        replies = (first_batch, failure)
    correct = Mock(side_effect=replies)
    module["correct_transcript_spelling"] = correct

    preprocessor.process_playlist(tmp_path, force_refetch=True)
    expected_first = first_batch if failure in (None, " ") else "\n".join(lines[:20])
    expected_last = lines[20] if failure in (None, " ") else corrected_lines[20]
    assert output.read_text(encoding="utf-8") == f"{expected_first}\n{expected_last}"

    output.unlink()

    def publish_peer(batch):
        if batch == lines[20]:
            utils.write_transcript(output, OLD)
            return replies[1]
        return replies[0]

    correct.side_effect = publish_peer
    preprocessor.process_playlist(tmp_path, force_refetch=True)
    assert output.read_text(encoding="utf-8") == OLD

    correct.side_effect = [first_batch, corrected_lines[20]]
    preprocessor.process_playlist(tmp_path, force_refetch=True)
    assert output.read_text(encoding="utf-8") == corrected


@pytest.mark.parametrize(
    ("metadata", "can_publish"),
    [
        ({"finish_reason": "length"}, False),
        ({"status": "incomplete"}, False),
        ({"incomplete_details": {"reason": "max_output_tokens"}}, False),
        ({"finish_reason": "stop"}, True),
        ({"status": "completed"}, True),
        ({}, True),
    ],
)
def test_correction_checks_provider_completion_before_replacing_transcript(
    tmp_path, monkeypatch, youtube, metadata, can_publish
):
    prefix = f"0:00:00 - 0:00:08, {NEW}\n0:00:08 - 0:00:12, "
    raw = tmp_path / "transcripts" / "lecture.txt"
    raw.parent.mkdir()
    raw.write_text(prefix + "Ví dụ áp dụng vào đồ thị có hướng.", encoding="utf-8")
    output = tmp_path / "processed_transcripts" / "lecture.txt"
    output.parent.mkdir()
    output.write_text(OLD, encoding="utf-8")

    content = prefix + ("Ví dụ cụ thể về đồ thị có hướng." if can_publish else "Ví dụ cụ thể")
    response = SimpleNamespace(content=content, response_metadata=metadata)
    chat = Mock(invoke=Mock(return_value=response))
    monkeypatch.setitem(sys.modules, "langchain_openai", SimpleNamespace(ChatOpenAI=Mock(return_value=chat)))
    monkeypatch.setenv("myAPIKey", "fixture-key")
    module = runpy.run_module(f"{LOADER}.preprocess")

    module["TranscriptPreprocessor"]().process_playlist(tmp_path, force_refetch=True)

    chat.invoke.assert_called_once()
    assert output.read_text(encoding="utf-8") == (content if can_publish else OLD)


def test_force_refetch_publishes_from_configured_artifact_root(tmp_path, monkeypatch, youtube):
    monkeypatch.setenv("PUQ_DATA_DIR", str(tmp_path / "custom-data"))
    playlist = Path(get_path("data_dir")) / "course"
    raw = playlist / "transcripts" / "lecture.txt"
    raw.parent.mkdir(parents=True)
    raw.write_text("", encoding="utf-8")
    output = playlist / "processed_transcripts" / "lecture.txt"
    output.parent.mkdir()
    output.write_text(OLD, encoding="utf-8")
    whisper = youtube.TranscriptWhisperFetcher.return_value
    whisper.fetch_transcript_from.return_value = {"segments": [NEW]}
    module = runpy.run_module(f"{LOADER}.preprocess")
    preprocessor = module["TranscriptPreprocessor"]()

    preprocessor.process_playlist(playlist, force_refetch=True)

    whisper.fetch_transcript_from.assert_called_once_with("lecture", cleanup=False, show_segments=False)
    assert output.read_text(encoding="utf-8") == NEW
    assert raw.read_bytes() == b""
    error_log, destination = youtube.save_json.call_args.args
    assert destination == playlist / "corrupted_transcripts.json"
    assert Path(error_log["corrupted_files"][0]["source_path"]) == Path("course/transcripts/lecture.txt")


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
