import json
import runpy
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_MODULE = "src.data_pipeline.data_loader.pipeline"
FOLDER = "bai-hoc"
FRESH_TEXT = "Nội dung transcript mới."
OCR_TEXT = "Nội dung trên slide."


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_chunks(path, text):
    write_json(path, [{
        "page_content": text,
        "metadata": {
            "filename": "video",
            "chunk_id": 0,
            "start_timestamp": "0:00:00",
            "end_timestamp": "0:00:05",
        },
    }])


@pytest.fixture
def local_pipeline(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("myAPIKey", "fixture-key")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    for key in ("DATA_DIR", "CHUNKS_DIR", "VIDEOS_DIR", "DATA_EXTRACTION_DIR", "VECTOR_DB_DIR"):
        monkeypatch.delenv(f"PUQ_{key}", raising=False)

    indexed = []
    existing_metadata = []
    crawled = []

    class Coordinator:
        def process_playlist(self, url):
            crawled.append(url)

    class PlaylistMetadata:
        def __init__(self, playlist_id):
            self.playlist_name = playlist_id

        def convert_to_json_data(self):
            pass

    class Preprocessor:
        def __init__(self, use_llm):
            pass

        def process_playlist(self, data_dir, force_refetch):
            assert data_dir.is_dir()

    def unexpected_visual_stage(*args, **kwargs):
        pytest.fail("Không chạy bước visual khi có --skip-visual")

    def fake_module(name, **members):
        module = ModuleType(name)
        vars(module).update(members)
        monkeypatch.setitem(sys.modules, name, module)

    loader_package = "src.data_pipeline.data_loader"
    fake_module(
        f"{loader_package}.coordinator",
        DataCoordinator=Coordinator,
        PlaylistMetadataFetch=PlaylistMetadata,
        extract_playlist_id=lambda url: url,
    )
    fake_module(f"{loader_package}.preprocess", TranscriptPreprocessor=Preprocessor)
    for name, class_name in (
        ("video_downloader", "VideoDownloader"),
        ("scene_detector", "SceneDetector"),
        ("keyframe_extractor", "KeyframeExtractor"),
        ("ocr_processor", "OCRProcessor"),
    ):
        fake_module(f"{loader_package}.{name}", **{class_name: unexpected_visual_stage})
    db = SimpleNamespace(
        _collection=SimpleNamespace(get=lambda **kwargs: {"metadatas": existing_metadata}),
        add_documents=lambda docs, ids: indexed.extend(zip(ids, docs)),
    )
    fake_module("src.storage.vectorstore", VectorDB=lambda: SimpleNamespace(db=db))
    # Loader giữ tham chiếu VectorDB từ lúc import.
    loader_namespace = vars(import_module(loader_package))
    monkeypatch.delitem(loader_namespace, "file_loader", raising=False)
    monkeypatch.delitem(sys.modules, f"{loader_package}.file_loader", raising=False)
    yield SimpleNamespace(indexed=indexed, existing_metadata=existing_metadata, crawled=crawled)
    sys.modules.pop(f"{loader_package}.file_loader", None)
    loader_namespace.pop("file_loader", None)


def write_config(root, *, strategy=None, playlists=(FOLDER,)):
    config = yaml.safe_load((PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    config = {
        "pipeline": config["pipeline"],
        "playlists": [{"url": playlist} for playlist in playlists],
    }
    if strategy is not None:
        config["pipeline"]["chunk_strategy"] = strategy
    (root / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def write_transcript(data_root):
    playlist_dir = data_root / FOLDER
    write_json(playlist_dir / "metadata.json", {
        "playlist_id": FOLDER,
        "videos": [{"video_id": "video", "title": "Bài học", "url": "https://example.test/video"}],
    })
    transcripts = playlist_dir / "processed_transcripts"
    transcripts.mkdir()
    (transcripts / "video.txt").write_text(f"0:00:00 - 0:00:05, {FRESH_TEXT}\n", encoding="utf-8")


def run_cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", [PIPELINE_MODULE, "--skip-visual", *args])
    try:
        runpy.run_module(PIPELINE_MODULE, run_name="__main__")
    except SystemExit as exc:
        return exc.code
    return 0


@pytest.mark.parametrize(
    ("strategy", "output_strategy", "legacy", "overrides"),
    [
        (None, "timestamp_150_50", False, False),
        (None, "timestamp_150_50", True, False),
        ("timestamp_90_30", "timestamp_90_30", True, True),
        ("recursive", "recursive", True, False),
        ("semantic", "semantic", True, False),
        ("semantic", "recursive", True, False),
    ],
)
def test_cli_indexes_fresh_chunks(monkeypatch, tmp_path, local_pipeline, strategy, output_strategy, legacy, overrides):
    write_config(tmp_path, strategy=strategy)
    if strategy == "semantic":
        def fake_embeddings(**kwargs):
            if output_strategy == "recursive":
                raise RuntimeError("Không tải được mô hình fixture")
            return object()

        fake_model = yaml.safe_load((tmp_path / "config.yaml").read_text())["pipeline"]["bge_model_path"]
        (tmp_path / fake_model).mkdir(parents=True)
        huggingface = ModuleType("langchain_huggingface")
        huggingface.HuggingFaceEmbeddings = fake_embeddings
        experimental = ModuleType("langchain_experimental.text_splitter")
        experimental.SemanticChunker = lambda **kwargs: SimpleNamespace(split_documents=lambda docs: docs)
        monkeypatch.setitem(sys.modules, huggingface.__name__, huggingface)
        monkeypatch.setitem(sys.modules, experimental.__name__, experimental)

    data_root = tmp_path / "artifacts/data"
    chunks_root = tmp_path / "artifacts/chunks"
    extraction_root = tmp_path / "artifacts/data_extraction"
    if overrides:
        data_root = tmp_path / "runtime/transcripts"
        chunks_root = tmp_path / "runtime/chunks"
        extraction_root = tmp_path / "runtime/visual"
        monkeypatch.setenv("PUQ_DATA_DIR", str(data_root))
        monkeypatch.setenv("PUQ_CHUNKS_DIR", str(chunks_root))
        monkeypatch.setenv("PUQ_DATA_EXTRACTION_DIR", str(extraction_root))
    write_transcript(data_root)
    chunk_dir = chunks_root / FOLDER
    output = chunk_dir / f"chunks_{output_strategy}.json"
    legacy_file = chunk_dir / "semantic_chunks.json"
    if legacy:
        write_chunks(legacy_file, "Nội dung legacy.")
        write_chunks(output, "Nội dung trước khi chạy lại.")
        write_json(
            extraction_root / "OCR/ocr_output_final" / FOLDER / "bai-hoc.json",
            [{"timestamp_s": 2, "text": OCR_TEXT}],
        )

    assert run_cli(monkeypatch, "--playlist", FOLDER) == 0

    [(chunk_id, doc)] = local_pipeline.indexed
    assert chunk_id == "video_0"
    assert doc.metadata["chunk_strategy"] == output_strategy
    assert doc.page_content == FRESH_TEXT
    assert doc.metadata.get("ocr_content") == (OCR_TEXT if legacy else None)
    assert json.loads(output.read_text(encoding="utf-8"))[0]["metadata"] == doc.metadata
    if legacy:
        assert json.loads(legacy_file.read_text(encoding="utf-8"))[0]["page_content"] == "Nội dung legacy."
        backup_root = tmp_path / "artifacts/backups"
        [chunk_backup] = backup_root.glob(f"step3_chunk_*/{output.name}")
        assert json.loads(chunk_backup.read_text(encoding="utf-8"))[0]["page_content"] == "Nội dung trước khi chạy lại."
        [combine_backup] = backup_root.glob(f"step7_combine_*/{output.name}")
        assert "ocr_content" not in json.loads(combine_backup.read_text(encoding="utf-8"))[0]["metadata"]


@pytest.mark.parametrize("has_current_chunks", [True, False])
def test_cli_reuses_existing_chunks_when_transcript_is_skipped(monkeypatch, tmp_path, local_pipeline, has_current_chunks):
    write_config(tmp_path)
    chunk_dir = tmp_path / "artifacts/chunks" / FOLDER
    write_chunks(chunk_dir / "semantic_chunks.json", "Nội dung legacy.")
    if has_current_chunks:
        write_chunks(chunk_dir / "chunks_timestamp_150_50.json", FRESH_TEXT)

    assert run_cli(monkeypatch, "--skip-transcript") == 0

    [(_, doc)] = local_pipeline.indexed
    assert doc.page_content == (FRESH_TEXT if has_current_chunks else "Nội dung legacy.")


def test_cli_fails_if_requested_chunks_are_missing_and_continues_other_playlists(
    monkeypatch, tmp_path, local_pipeline, capsys,
):
    write_config(tmp_path, playlists=("missing", FOLDER))
    write_chunks(tmp_path / "artifacts/chunks" / FOLDER / "semantic_chunks.json", FRESH_TEXT)

    assert run_cli(monkeypatch, "--skip-transcript") == 1
    assert local_pipeline.crawled == ["missing", FOLDER]
    assert [doc.page_content for _, doc in local_pipeline.indexed] == [FRESH_TEXT]
    assert "Không tìm thấy file chunks" in capsys.readouterr().err


def test_cli_rejects_missing_transcripts_when_fresh_chunks_are_requested(monkeypatch, tmp_path, local_pipeline, capsys):
    write_config(tmp_path)
    (tmp_path / "artifacts/data" / FOLDER).mkdir(parents=True)
    write_chunks(tmp_path / "artifacts/chunks" / FOLDER / "semantic_chunks.json", "Nội dung legacy.")

    assert run_cli(monkeypatch) == 1
    assert local_pipeline.indexed == []
    assert "Không tìm thấy transcript đã xử lý" in capsys.readouterr().err


def test_cli_succeeds_when_all_transcripts_are_already_indexed(monkeypatch, tmp_path, local_pipeline, capsys):
    write_config(tmp_path)
    write_transcript(tmp_path / "artifacts/data")
    local_pipeline.existing_metadata.append({"filename": "video"})

    assert run_cli(monkeypatch) == 0
    assert local_pipeline.indexed == []
    assert capsys.readouterr().err == ""
    state = json.loads((tmp_path / "artifacts/pipeline_state.json").read_text(encoding="utf-8"))
    assert "index" not in state["playlists"][FOLDER]


def test_cli_succeeds_without_enabled_playlists(monkeypatch, tmp_path, local_pipeline):
    write_config(tmp_path, playlists=())

    assert run_cli(monkeypatch) == 0
    assert local_pipeline.crawled == []
