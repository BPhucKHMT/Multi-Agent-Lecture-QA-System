import json
import runpy
import sys
from importlib import import_module
from hashlib import sha256
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_MODULE = "src.data_pipeline.data_loader.pipeline"
FOLDER = "bai-hoc"
PLAYLIST_ID = "PL-fixture"
FRESH_TEXT = "Nội dung transcript mới."
OCR_TEXT = "Nội dung trên slide."


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_chunks(path, text, transcript=None):
    write_json(path, [{
        "page_content": text,
        "metadata": {
            "filename": "video",
            "chunk_id": 0,
            "start_timestamp": "0:00:00",
            "end_timestamp": "0:00:05",
            **({"transcript_sha256": sha256(transcript.read_bytes()).hexdigest()} if transcript else {}),
        },
    }])


@pytest.fixture
def local_pipeline(monkeypatch, tmp_path):
    from src.shared.config import get_path
    from src.storage import vectorstore

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("myAPIKey", "fixture-key")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    for key in ("DATA_DIR", "CHUNKS_DIR", "VIDEOS_DIR", "DATA_EXTRACTION_DIR", "VECTOR_DB_DIR"):
        monkeypatch.delenv(f"PUQ_{key}", raising=False)

    indexed = []
    existing_metadata = {}
    crawled = []

    class Coordinator:
        def process_playlist(self, url):
            crawled.append(url)
            playlist_id = extract_playlist_id(url)
            folder = PlaylistMetadata(playlist_id).playlist_name
            data_root = Path(get_path("data_dir"))
            write_json(data_root / folder / "metadata.json", {
                "playlist_id": playlist_id,
                "videos": [
                    {"video_id": "video", "title": "Bài học", "url": "https://example.test/video"},
                    {"video_id": "neighbor", "title": "Bài khác", "url": "https://example.test/neighbor"},
                ],
            })

    def extract_playlist_id(url):
        return PLAYLIST_ID if url == FOLDER else url

    class PlaylistMetadata:
        def __init__(self, playlist_id):
            self.playlist_name = FOLDER if playlist_id == PLAYLIST_ID else playlist_id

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
        extract_playlist_id=extract_playlist_id,
    )
    fake_module(f"{loader_package}.preprocess", TranscriptPreprocessor=Preprocessor)
    for name, class_name in (
        ("video_downloader", "VideoDownloader"),
        ("scene_detector", "SceneDetector"),
        ("keyframe_extractor", "KeyframeExtractor"),
        ("ocr_processor", "OCRProcessor"),
    ):
        fake_module(f"{loader_package}.{name}", **{class_name: unexpected_visual_stage})
    def get_indexed(include, where=None):
        matching = [(id_, metadata) for id_, metadata in existing_metadata.items()
                    if where is None or metadata.get("playlist") == where["playlist"]]
        return {"ids": [id_ for id_, _ in matching], "metadatas": [metadata for _, metadata in matching]}

    db = SimpleNamespace(
        get=get_indexed,
        add_documents=lambda docs, ids: indexed.extend(zip(ids, docs)),
        delete=lambda ids: [existing_metadata.pop(id_) for id_ in ids],
    )
    vector_db_class = vectorstore.VectorDB
    monkeypatch.setattr(vectorstore, "VectorDB", lambda: SimpleNamespace(db=db))
    # Loader giữ tham chiếu VectorDB từ lúc import.
    loader_namespace = vars(import_module(loader_package))
    monkeypatch.delitem(loader_namespace, "file_loader", raising=False)
    monkeypatch.delitem(sys.modules, f"{loader_package}.file_loader", raising=False)
    yield SimpleNamespace(
        indexed=indexed,
        existing_metadata=existing_metadata,
        crawled=crawled,
        vector_db_class=vector_db_class,
    )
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


def write_transcript(data_root, text=FRESH_TEXT, *, tail=None, filename="video"):
    transcripts = data_root / FOLDER / "processed_transcripts"
    transcripts.mkdir(parents=True, exist_ok=True)
    body = f"0:00:00 - 0:00:05, {text}\n"
    if tail:
        body += f"0:03:00 - 0:03:05, {tail}\n"
    transcript = transcripts / f"{filename}.txt"
    transcript.write_text(body, encoding="utf-8")
    return transcript


def run_cli(monkeypatch, *args, skip_visual=True):
    monkeypatch.setattr(sys, "argv", [PIPELINE_MODULE, *(["--skip-visual"] if skip_visual else []), *args])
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

    [(_, doc)] = local_pipeline.indexed
    assert doc.metadata["filename"] == "video"
    assert doc.metadata["playlist"] == PLAYLIST_ID
    assert doc.metadata["chunk_id"] == 0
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
    text = FRESH_TEXT if has_current_chunks else "Nội dung legacy."
    transcript = write_transcript(tmp_path / "artifacts/data", text)
    write_chunks(chunk_dir / "semantic_chunks.json", "Nội dung legacy.", None if has_current_chunks else transcript)
    if has_current_chunks:
        write_chunks(chunk_dir / "chunks_timestamp_150_50.json", FRESH_TEXT, transcript)

    assert run_cli(monkeypatch, "--skip-transcript") == 0

    [(_, doc)] = local_pipeline.indexed
    assert doc.page_content == text
    assert doc.metadata["playlist"] == PLAYLIST_ID


def test_cli_fails_if_requested_chunks_are_missing_and_continues_other_playlists(
    monkeypatch, tmp_path, local_pipeline, capsys,
):
    write_config(tmp_path, playlists=("missing", FOLDER))
    transcript = write_transcript(tmp_path / "artifacts/data")
    write_chunks(tmp_path / "artifacts/chunks" / FOLDER / "semantic_chunks.json", FRESH_TEXT, transcript)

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


def test_cli_requires_crawler_metadata(monkeypatch, tmp_path, local_pipeline, capsys):
    write_config(tmp_path)
    write_transcript(tmp_path / "artifacts/data")
    coordinator = sys.modules["src.data_pipeline.data_loader.coordinator"].DataCoordinator
    monkeypatch.setattr(coordinator, "process_playlist", lambda self, url: None)

    assert run_cli(monkeypatch) == 1
    assert local_pipeline.indexed == []
    assert "metadata.json" in capsys.readouterr().err


def test_cli_regenerates_missing_artifact_when_transcript_is_already_indexed(monkeypatch, tmp_path, local_pipeline):
    write_config(tmp_path)
    transcript = write_transcript(tmp_path / "artifacts/data")
    local_pipeline.existing_metadata["video_0"] = {
        "filename": "video",
        "playlist": PLAYLIST_ID,
        "transcript_sha256": sha256(transcript.read_bytes()).hexdigest(),
    }

    assert run_cli(monkeypatch) == 0
    [(_, doc)] = local_pipeline.indexed
    output = tmp_path / "artifacts/chunks" / FOLDER / "chunks_timestamp_150_50.json"
    assert json.loads(output.read_text(encoding="utf-8"))[0]["page_content"] == doc.page_content == FRESH_TEXT


def test_cli_succeeds_without_enabled_playlists(monkeypatch, tmp_path, local_pipeline):
    write_config(tmp_path, playlists=())

    assert run_cli(monkeypatch) == 0
    assert local_pipeline.crawled == []


@pytest.fixture
def refresh_corpus(monkeypatch, tmp_path, local_pipeline):
    from langchain_core.documents import Document
    from langchain_core.embeddings import Embeddings

    class FixtureEmbeddings(Embeddings):
        fail = False
        calls = 0

        def embed_query(self, text):
            return [float(term in text) for term in ("goc", "botailieu", "capnhat", "khac", "cungdanhsach")]

        def embed_documents(self, texts):
            self.calls += 1
            if self.fail:
                raise RuntimeError("Lỗi embedding fixture")
            return [self.embed_query(text) for text in texts]

    embeddings = FixtureEmbeddings()
    monkeypatch.setenv("PUQ_VECTOR_DB_DIR", str(tmp_path / "synthetic-chroma"))

    def open_vector_db():
        return local_pipeline.vector_db_class(embedding=embeddings)

    monkeypatch.setattr(sys.modules["src.storage.vectorstore"], "VectorDB", open_vector_db)
    db = open_vector_db().db
    write_config(tmp_path)
    data_root = tmp_path / "artifacts/data"
    write_transcript(data_root, "goc", tail="botailieu")
    write_transcript(data_root, "cungdanhsach", filename="neighbor")
    assert run_cli(monkeypatch) == 0
    db.add_documents(
        [Document(page_content="khac", metadata={"playlist": "khac", "filename": "video", "chunk_id": 1})],
        ids=["unrelated"],
    )
    artifact = tmp_path / "artifacts/chunks" / FOLDER / "chunks_timestamp_150_50.json"
    return SimpleNamespace(db=db, data_root=data_root, embeddings=embeddings, artifact=artifact, open_db=open_vector_db)


def test_cli_refreshes_shortened_transcript_and_rebuilds_bm25(monkeypatch, refresh_corpus):
    from src.rag_core import resource_manager

    db = refresh_corpus.db
    embeddings = refresh_corpus.embeddings
    monkeypatch.setattr(resource_manager, "_vector_db", refresh_corpus.open_db())
    monkeypatch.setattr(resource_manager, "_documents", None)
    monkeypatch.setattr(resource_manager, "_bm25_retriever", None)
    original_bm25 = resource_manager.get_bm25_retriever()
    assert original_bm25.invoke("botailieu")[0].page_content == "botailieu"
    assert db.similarity_search("botailieu", k=1)[0].page_content == "botailieu"
    original_calls = embeddings.calls
    write_transcript(refresh_corpus.data_root, "capnhat")

    assert run_cli(monkeypatch) == 0

    fresh_db = refresh_corpus.open_db()
    assert fresh_db.db.similarity_search("capnhat", k=1)[0].page_content == "capnhat"
    assert set(db.get(include=["documents"])["documents"]) == {"capnhat", "khac", "cungdanhsach"}
    assert db.get(ids=["unrelated"], include=["documents"])["documents"] == ["khac"]
    assert {
        row["page_content"] for row in json.loads(refresh_corpus.artifact.read_text(encoding="utf-8"))
    } == {"capnhat", "cungdanhsach"}
    assert resource_manager.get_bm25_retriever() is original_bm25
    assert original_bm25.invoke("botailieu")[0].page_content == "botailieu"
    monkeypatch.setattr(resource_manager, "_vector_db", fresh_db)
    monkeypatch.setattr(resource_manager, "_documents", None)
    monkeypatch.setattr(resource_manager, "_bm25_retriever", None)
    rebuilt_bm25 = resource_manager.get_bm25_retriever()
    assert rebuilt_bm25.invoke("capnhat")[0].page_content == "capnhat"
    assert all("botailieu" not in doc.page_content for doc in rebuilt_bm25.docs)
    assert embeddings.calls == original_calls + 1

    assert run_cli(monkeypatch) == 0
    assert embeddings.calls == original_calls + 1
    assert run_cli(monkeypatch, "--skip-transcript") == 0
    assert embeddings.calls == original_calls + 1


@pytest.mark.parametrize("failure", ["embedding", "delete", "empty"])
def test_cli_keeps_previous_index_and_artifact_if_refresh_fails(monkeypatch, refresh_corpus, failure):
    db = refresh_corpus.db
    embeddings = refresh_corpus.embeddings
    previous = refresh_corpus.artifact.read_bytes()
    old_rows = db.get(include=["documents", "metadatas"])
    transcript = write_transcript(refresh_corpus.data_root, "capnhat")

    with monkeypatch.context() as faults:
        if failure == "embedding":
            faults.setattr(embeddings, "fail", True)
        elif failure == "delete":
            delete = db.delete
            db_class = type(db)
            old_ids = set(old_rows["ids"])

            def fail_stale_delete(self, ids):
                if old_ids.intersection(ids):
                    raise RuntimeError("Lỗi xóa fixture")
                return delete(ids=ids)

            # Mọi instance của pipeline mở cùng bộ dữ liệu fixture.
            faults.setattr(db_class, "delete", fail_stale_delete)
        else:
            transcript.write_text("", encoding="utf-8")
        assert run_cli(monkeypatch) == 1

    assert refresh_corpus.artifact.read_bytes() == previous
    assert db.similarity_search("botailieu", k=1)[0].page_content == "botailieu"
    assert db.get(include=["documents", "metadatas"]) == old_rows

    write_transcript(refresh_corpus.data_root, "capnhat")
    assert run_cli(monkeypatch) == 0
    assert set(db.get(include=["documents"])["documents"]) == {"capnhat", "khac", "cungdanhsach"}


@pytest.mark.parametrize("empty_index", [False, True])
def test_cli_does_not_replay_older_chunks_after_refresh(monkeypatch, tmp_path, refresh_corpus, empty_index):
    artifact = refresh_corpus.artifact
    legacy = artifact.with_name("semantic_chunks.json")
    legacy.write_bytes(artifact.read_bytes())
    write_transcript(refresh_corpus.data_root, "capnhat")
    assert run_cli(monkeypatch) == 0
    artifact.unlink()

    if empty_index:
        monkeypatch.setenv("PUQ_VECTOR_DB_DIR", str(tmp_path / "empty-chroma"))
    db = refresh_corpus.open_db().db
    before = db.get(include=["documents"])
    assert run_cli(monkeypatch, "--skip-transcript") == 1
    assert db.get(include=["documents"]) == before
    assert not artifact.exists()


def test_cli_rejects_artifact_without_transcript_provenance(monkeypatch, tmp_path, local_pipeline, capsys):
    write_config(tmp_path)
    write_transcript(tmp_path / "artifacts/data")
    artifact = tmp_path / "artifacts/chunks" / FOLDER / "semantic_chunks.json"
    write_chunks(artifact, "Nội dung đã cũ.")
    before = artifact.read_bytes()

    assert run_cli(monkeypatch, "--skip-transcript") == 1

    assert "Chạy lại pipeline không dùng --skip-transcript" in capsys.readouterr().err
    assert local_pipeline.indexed == []
    assert artifact.read_bytes() == before


@pytest.mark.parametrize("verify_owner", [False, True])
def test_cli_refreshes_only_legacy_rows_with_verified_ownership(monkeypatch, refresh_corpus, capsys, verify_owner):
    from langchain_core.documents import Document

    db = refresh_corpus.db
    metadata = {"filename": "video", "chunk_id": 0}
    if verify_owner:
        metadata["video_url"] = "https://example.test/video"
    db.add_documents([
        Document(page_content="bản cũ", metadata=metadata),
        Document(page_content="nguồn khác", metadata={"filename": "different", "chunk_id": 0}),
    ], ids=["video_0", "different_0"])
    write_transcript(refresh_corpus.data_root, "capnhat")

    assert run_cli(monkeypatch) == (0 if verify_owner else 1)

    texts = set(db.get(include=["documents"])["documents"])
    expected = {"capnhat"} if verify_owner else {"bản cũ", "goc", "botailieu"}
    assert texts == expected | {"khac", "cungdanhsach", "nguồn khác"}
    if not verify_owner:
        assert "xây dựng lại chỉ mục" in capsys.readouterr().err


def test_cli_requires_full_refresh_after_interrupted_retirement(monkeypatch, refresh_corpus, capsys):
    from langchain_core.documents import Document

    db = refresh_corpus.db
    old = db.get(where={"$and": [{"filename": "video"}, {"playlist": PLAYLIST_ID}]},
                 include=["documents", "metadatas"])
    write_transcript(refresh_corpus.data_root, "capnhat")
    assert run_cli(monkeypatch) == 0
    db.add_documents([
        Document(page_content=text, metadata=metadata)
        for text, metadata in zip(old["documents"], old["metadatas"], strict=True)
    ], ids=old["ids"])

    before = db.get(include=["documents", "metadatas"])
    published = refresh_corpus.artifact.read_bytes()
    assert run_cli(monkeypatch, "--skip-transcript") == 1
    assert "Chạy lại pipeline không dùng --skip-transcript" in capsys.readouterr().err
    assert db.get(include=["documents", "metadatas"]) == before
    assert refresh_corpus.artifact.read_bytes() == published
    assert run_cli(monkeypatch) == 0
    assert set(db.get(include=["documents"])["documents"]) == {"capnhat", "khac", "cungdanhsach"}


@pytest.mark.parametrize("switch_strategy", [False, True])
def test_cli_restores_unedited_chunks_in_selected_artifact(monkeypatch, tmp_path, refresh_corpus, switch_strategy):
    artifact = refresh_corpus.artifact
    if switch_strategy:
        write_config(tmp_path, strategy="timestamp_90_30")
        artifact = artifact.with_name("chunks_timestamp_90_30.json")
        write_transcript(refresh_corpus.data_root, "capnhat")
    else:
        chunks = json.loads(artifact.read_text(encoding="utf-8"))
        write_json(artifact, [chunk for chunk in chunks if chunk["page_content"] != "botailieu"])
        assert run_cli(monkeypatch, "--skip-transcript") == 1
        assert "botailieu" in refresh_corpus.db.get(include=["documents"])["documents"]

    assert run_cli(monkeypatch) == 0

    expected = {"capnhat", "cungdanhsach"} if switch_strategy else {"goc", "botailieu", "cungdanhsach"}
    assert {chunk["page_content"] for chunk in json.loads(artifact.read_text(encoding="utf-8"))} == expected
    assert set(refresh_corpus.db.get(include=["documents"])["documents"]) == expected | {"khac"}


def test_cli_enriches_unedited_neighbors_during_refresh(monkeypatch, tmp_path, refresh_corpus):
    package = "src.data_pipeline.data_loader"
    for module, cls, methods in (
        ("video_downloader", "VideoDownloader", ("download_playlist", "get_technical_data")),
        ("scene_detector", "SceneDetector", ("process_playlist",)),
        ("keyframe_extractor", "KeyframeExtractor", ("process_playlist",)),
    ):
        stub = SimpleNamespace(**{name: lambda *args: None for name in methods})
        monkeypatch.setattr(sys.modules[f"{package}.{module}"], cls, lambda _stub=stub, **kwargs: _stub)

    def run_ocr(*args):
        write_json(tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER / "neighbor.json",
                   [{"timestamp_s": 2, "text": OCR_TEXT}])

    monkeypatch.setattr(sys.modules[f"{package}.ocr_processor"], "OCRProcessor",
                        lambda **kwargs: SimpleNamespace(process_playlist=run_ocr))
    write_transcript(refresh_corpus.data_root, "capnhat")

    assert run_cli(monkeypatch, skip_visual=False) == 0

    [neighbor] = refresh_corpus.db.get(where={"filename": "neighbor"}, include=["metadatas"])["metadatas"]
    assert neighbor["ocr_content"] == OCR_TEXT
    chunks = json.loads(refresh_corpus.artifact.read_text(encoding="utf-8"))
    assert [chunk["metadata"] for chunk in chunks if chunk["page_content"] == "cungdanhsach"] == [neighbor]
