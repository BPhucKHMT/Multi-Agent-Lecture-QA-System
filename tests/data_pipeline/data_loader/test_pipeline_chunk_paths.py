import json
import os
import runpy
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_MODULE = "src.data_pipeline.data_loader.pipeline"
FOLDER = "bai-hoc"
PLAYLIST_ID = "PLb62OySGqC9wDaL2dnF_5J8f49e_YNi2f"
OTHER_PLAYLIST_ID = "PLb62OySGqC9xHEhxcX1BIX2H8oyvwOzCP"
VIDEO_URL = "https://www.youtube.com/watch?v=video"
NEIGHBOR_URL = "https://www.youtube.com/watch?v=neighbor"
FRESH_TEXT = "New transcript content."
OCR_TEXT = "Slide content."


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def ocr_frame(seconds, text=OCR_TEXT):
    return {"frame_idx": seconds * 24, "timestamp_s": seconds, "text": text}


def write_chunks(path, text):
    write_json(path, [{
        "page_content": text,
        "metadata": {
            "filename": "video",
            "playlist": PLAYLIST_ID,
            "video_url": VIDEO_URL,
            "chunk_id": 0,
            "start_timestamp": "0:00:00",
            "end_timestamp": "0:00:05",
        },
    }])


@pytest.fixture
def local_pipeline(monkeypatch, tmp_path):
    from src.data_pipeline.data_loader.utils import playlist_folder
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
    folder_names = {PLAYLIST_ID: FOLDER}
    videos = [
        {"video_id": "video", "title": "Lesson", "url": VIDEO_URL},
        {"video_id": "neighbor", "title": "Other Lesson", "url": NEIGHBOR_URL},
    ]

    class Coordinator:
        def process_playlist(self, url):
            crawled.append(url)
            playlist_id = url
            data_root = Path(get_path("data_dir"))
            folder = playlist_folder(data_root, playlist_id, folder_names.get(playlist_id, playlist_id))
            write_json(folder / "metadata.json", {
                "playlist_id": playlist_id,
                "videos": videos,
            })
            return folder.name

    class Preprocessor:
        def __init__(self, use_llm):
            pass

        def process_playlist(self, data_dir, force_refetch):
            assert data_dir.is_dir()

    def unexpected_visual_stage(*args, **kwargs):
        pytest.fail("Must not run visual steps when --skip-visual is set")

    def fake_module(name, **members):
        module = ModuleType(name)
        vars(module).update(members)
        monkeypatch.setitem(sys.modules, name, module)

    loader_package = "src.data_pipeline.data_loader"
    fake_module(
        f"{loader_package}.coordinator",
        DataCoordinator=Coordinator,
        extract_playlist_id=lambda playlist_id: playlist_id,
    )
    fake_module(f"{loader_package}.preprocess", TranscriptPreprocessor=Preprocessor)

    class VideoDownloader:
        def __init__(self, output_root):
            self.output_root = Path(output_root)

        download_videos = staticmethod(unexpected_visual_stage)

        def get_frame_times(self, folder_name, requested, *, require_constant_spacing=False):
            if self.output_root != Path("artifacts/videos"):
                return {}
            return {video_id: {index: index / 24 for index in indices} for video_id, indices in requested.items()}

    fake_module(f"{loader_package}.video_downloader", VideoDownloader=VideoDownloader)
    for name, class_name in (
        ("scene_detector", "SceneDetector"),
        ("keyframe_extractor", "KeyframeExtractor"),
        ("ocr_processor", "OCRProcessor"),
    ):
        fake_module(f"{loader_package}.{name}", **{class_name: unexpected_visual_stage})
    def get_indexed(include, where=None, ids=None):
        matching = [(id_, metadata) for id_, metadata in existing_metadata.items()
                    if (where is None or metadata.get("playlist") == where["playlist"])
                    and (ids is None or id_ in ids)]
        result = {"ids": [id_ for id_, _ in matching], "metadatas": [metadata for _, metadata in matching]}
        if "documents" in include:
            docs = dict(indexed)
            result["documents"] = [docs[id_].page_content for id_ in result["ids"]]
        return result

    db = SimpleNamespace(
        get=get_indexed,
        add_documents=lambda docs, ids: indexed.extend(zip(ids, docs)),
        delete=lambda ids: [existing_metadata.pop(id_) for id_ in ids],
    )
    vector_db_class = vectorstore.VectorDB
    monkeypatch.setattr(vectorstore, "VectorDB", lambda: SimpleNamespace(db=db))
    # Loader retains its VectorDB reference from import time.
    loader_namespace = vars(import_module(loader_package))
    monkeypatch.delitem(loader_namespace, "file_loader", raising=False)
    monkeypatch.delitem(sys.modules, f"{loader_package}.file_loader", raising=False)
    yield SimpleNamespace(
        indexed=indexed,
        existing_metadata=existing_metadata,
        crawled=crawled,
        folder_names=folder_names,
        videos=videos,
        vector_db_class=vector_db_class,
    )
    sys.modules.pop(f"{loader_package}.file_loader", None)
    loader_namespace.pop("file_loader", None)


def write_config(root, *, strategy=None, playlists=(PLAYLIST_ID,)):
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
    metadata = transcripts.parent / "metadata.json"
    if not metadata.exists():
        write_json(metadata, {"playlist_id": PLAYLIST_ID})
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
                raise RuntimeError("Failed to load fixture model")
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
    transcript = write_transcript(data_root)
    transcript.write_text(f"0:00:00 - 0:00:10, {FRESH_TEXT}\n0:00:02 - 0:00:02, Note.\n", encoding="utf-8")
    chunk_dir = chunks_root / FOLDER
    output = chunk_dir / f"chunks_{output_strategy}.json"
    legacy_file = chunk_dir / "semantic_chunks.json"
    if legacy:
        write_chunks(legacy_file, "Legacy content.")
        write_chunks(output, "Content before rerun.")
        write_json(
            extraction_root / "OCR/ocr_output_final" / FOLDER / "video.json",
            [ocr_frame(8)],
        )

    assert run_cli(monkeypatch, "--playlist", PLAYLIST_ID) == 0

    [(_, doc)] = local_pipeline.indexed
    assert doc.metadata["filename"] == "video"
    assert doc.metadata["playlist"] == PLAYLIST_ID
    assert doc.metadata["chunk_id"] == 0
    assert doc.metadata["chunk_strategy"] == output_strategy
    assert doc.page_content == f"{FRESH_TEXT} Note."
    assert doc.metadata["start_timestamp"].split(":")[-1] == "00"
    assert doc.metadata["end_timestamp"].split(":")[-1] == "10"
    assert doc.metadata.get("ocr_content") == (OCR_TEXT if legacy else None)
    assert json.loads(output.read_text(encoding="utf-8"))[0]["metadata"] == doc.metadata
    if legacy:
        assert json.loads(legacy_file.read_text(encoding="utf-8"))[0]["page_content"] == "Legacy content."
        backup_root = tmp_path / "artifacts/backups"
        [chunk_backup] = backup_root.glob(f"step3_chunk_*/{output.name}")
        assert json.loads(chunk_backup.read_text(encoding="utf-8"))[0]["page_content"] == "Content before rerun."
        [combine_backup] = backup_root.glob(f"step7_combine_*/{output.name}")
        assert "ocr_content" not in json.loads(combine_backup.read_text(encoding="utf-8"))[0]["metadata"]

    if strategy == "semantic" and output_strategy == "recursive":
        local_pipeline.existing_metadata.update({id_: doc.metadata for id_, doc in local_pipeline.indexed})
        write_chunks(chunk_dir / "chunks_semantic.json", "Old semantic content.")
        before = output.read_bytes()
        assert run_cli(monkeypatch, "--skip-transcript") == 0
        assert output.read_bytes() == before
        assert len(local_pipeline.indexed) == 1


@pytest.mark.parametrize("has_current_chunks", [True, False])
def test_cli_reuses_existing_chunks_when_transcript_is_skipped(monkeypatch, refresh_corpus, has_current_chunks):
    import tempfile

    artifact = refresh_corpus.artifact
    legacy = artifact.with_name("semantic_chunks.json")
    if has_current_chunks:
        write_chunks(legacy, "Legacy content.")
    else:
        artifact.rename(legacy)
        artifact = legacy
    before = artifact.read_bytes()
    embeddings = refresh_corpus.embeddings
    calls = embeddings.calls

    def read_only(*args, **kwargs):
        raise PermissionError("read-only artifact mount")

    with monkeypatch.context() as mount:
        mount.setattr(tempfile, "TemporaryDirectory", read_only)
        mount.setattr(Path, "replace", read_only)
        assert run_cli(monkeypatch, "--skip-transcript") == 0

    assert artifact.read_bytes() == before
    assert embeddings.calls == calls


def test_cli_fails_if_requested_chunks_are_missing_and_continues_other_playlists(
    monkeypatch, tmp_path, refresh_corpus, local_pipeline, capsys,
):
    write_config(tmp_path, playlists=(OTHER_PLAYLIST_ID, PLAYLIST_ID))
    local_pipeline.crawled.clear()

    assert run_cli(monkeypatch, "--skip-transcript") == 1
    assert local_pipeline.crawled == [OTHER_PLAYLIST_ID, PLAYLIST_ID]
    err = capsys.readouterr().err
    assert f"Error processing {OTHER_PLAYLIST_ID}: Chunks file not found" in err
    assert f"Error processing {PLAYLIST_ID}" not in err


def test_cli_rejects_missing_transcripts_when_fresh_chunks_are_requested(monkeypatch, tmp_path, local_pipeline, capsys):
    write_config(tmp_path)
    (tmp_path / "artifacts/data" / FOLDER).mkdir(parents=True)
    write_chunks(tmp_path / "artifacts/chunks" / FOLDER / "semantic_chunks.json", "Legacy content.")

    assert run_cli(monkeypatch) == 1
    assert local_pipeline.indexed == []
    assert "No processed transcripts found" in capsys.readouterr().err


def test_cli_requires_crawler_metadata(monkeypatch, tmp_path, local_pipeline, capsys):
    write_config(tmp_path)
    write_transcript(tmp_path / "artifacts/data")
    coordinator = sys.modules["src.data_pipeline.data_loader.coordinator"].DataCoordinator
    monkeypatch.setattr(coordinator, "process_playlist", lambda self, url: None)

    assert run_cli(monkeypatch) == 1
    assert local_pipeline.indexed == []
    assert "metadata.json" in capsys.readouterr().err


@pytest.mark.parametrize("ambiguous", [False, True])
def test_refresh_resolves_renamed_playlist_by_id(monkeypatch, refresh_corpus, local_pipeline, capsys, ambiguous):
    root = refresh_corpus.data_root
    old = write_transcript(root, "capnhat")
    local_pipeline.folder_names[PLAYLIST_ID] = "ten-moi"
    new = root / "ten-moi" / "processed_transcripts" / old.name
    if ambiguous:
        write_json(new.parent.parent / "metadata.json", {"playlist_id": PLAYLIST_ID})
        new.parent.mkdir()
        new.write_text("0:00:00 - 0:00:05, captions moi\n", encoding="utf-8")
    db = refresh_corpus.db
    artifact = refresh_corpus.artifact.read_bytes()
    rows = db.get(include=["documents", "metadatas"])
    edited = old.read_bytes()

    assert run_cli(monkeypatch) == int(ambiguous)
    assert old.read_bytes() == edited
    if ambiguous:
        error = capsys.readouterr().err
        assert str(old.parent.parent.relative_to(Path.cwd())) in error
        assert str(new.parent.parent.relative_to(Path.cwd())) in error
        assert db.get(include=["documents", "metadatas"]) == rows
        assert refresh_corpus.artifact.read_bytes() == artifact
        assert new.read_text(encoding="utf-8") == "0:00:00 - 0:00:05, captions moi\n"
    else:
        assert not new.parent.parent.exists()
        assert set(db.get(include=["documents"])["documents"]) == {"capnhat", "khac", "cungdanhsach"}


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
                raise RuntimeError("Fixture embedding error")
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
        [Document(page_content="khac", metadata={
            "playlist": OTHER_PLAYLIST_ID, "filename": "different",
            "video_url": "https://www.youtube.com/watch?v=different", "chunk_id": 1,
        })],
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


@pytest.mark.parametrize("failure", ["embedding", "delete", "empty", "malformed"])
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
                    raise RuntimeError("Fixture delete error")
                return delete(ids=ids)

            # Every pipeline instance opens the same fixture dataset.
            faults.setattr(db_class, "delete", fail_stale_delete)
        elif failure == "empty":
            transcript.write_text("", encoding="utf-8")
        else:
            with transcript.open("a", encoding="utf-8") as file:
                file.write("Following line has content without a timestamp.\n")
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
    write_chunks(artifact, "Stale content.")
    before = artifact.read_bytes()

    assert run_cli(monkeypatch, "--skip-transcript") == 1

    assert "Re-run the pipeline without --skip-transcript" in capsys.readouterr().err
    assert local_pipeline.indexed == []
    assert artifact.read_bytes() == before


@pytest.mark.parametrize("legacy", [False, True])
def test_cli_refuses_incomplete_artifact_on_empty_index(monkeypatch, tmp_path, refresh_corpus, legacy):
    artifact = refresh_corpus.artifact
    chunks = json.loads(artifact.read_text(encoding="utf-8"))
    if legacy:
        target = artifact.with_name("semantic_chunks.json")
        artifact.rename(target)
        artifact = target
    write_json(artifact, [row for row in chunks if row["page_content"] != "botailieu"])
    before = artifact.read_bytes()
    monkeypatch.setenv("PUQ_VECTOR_DB_DIR", str(tmp_path / "empty-chroma"))

    assert run_cli(monkeypatch, "--skip-transcript") == 1

    assert artifact.read_bytes() == before
    assert refresh_corpus.open_db().db.get(include=["documents"])["documents"] == []
    assert run_cli(monkeypatch) == 0
    assert "botailieu" in refresh_corpus.open_db().db.get(include=["documents"])["documents"]


def test_cli_rejects_artifact_without_canonical_owner(monkeypatch, refresh_corpus):
    artifact = refresh_corpus.artifact
    chunks = json.loads(artifact.read_text(encoding="utf-8"))
    for chunk in chunks:
        if chunk["metadata"]["filename"] == "video":
            del chunk["metadata"]["playlist"]
            del chunk["metadata"]["video_url"]
    write_json(artifact, chunks)
    before = artifact.read_bytes()

    assert run_cli(monkeypatch, "--skip-transcript") == 1
    assert run_cli(monkeypatch) == 1
    assert artifact.read_bytes() == before


@pytest.mark.parametrize("filename", ["video", "different"])
def test_cli_refuses_foreign_playlist_rows_in_artifact(monkeypatch, refresh_corpus, filename):
    artifact = refresh_corpus.artifact
    chunks = json.loads(artifact.read_text(encoding="utf-8"))
    shared = next(chunk for chunk in chunks if chunk["page_content"] == "goc")
    chunks.append({**shared, "metadata": {
        **shared["metadata"], "playlist": OTHER_PLAYLIST_ID, "filename": filename,
        "video_url": VIDEO_URL if filename == "video" else "https://www.youtube.com/watch?v=different",
    }})
    write_json(artifact, chunks)
    before = artifact.read_bytes()
    db = refresh_corpus.db
    old_rows = db.get(include=["documents", "metadatas"])

    assert run_cli(monkeypatch) == 1
    assert run_cli(monkeypatch, "--skip-transcript") == 1
    assert artifact.read_bytes() == before
    assert db.get(include=["documents", "metadatas"]) == old_rows


@pytest.mark.parametrize("owner", [None, OTHER_PLAYLIST_ID])
def test_cli_refuses_ambiguous_or_stale_shared_video(monkeypatch, refresh_corpus, capsys, owner):
    from langchain_core.documents import Document

    db = refresh_corpus.db
    metadata = {"filename": "video", "chunk_id": 0, "video_url": VIDEO_URL}
    if owner:
        metadata["playlist"] = owner
    db.add_documents([
        Document(page_content="old version", metadata=metadata),
        Document(page_content="other source", metadata={"filename": "different", "chunk_id": 0}),
    ], ids=["video_0", "different_0"])
    write_transcript(refresh_corpus.data_root, "capnhat")
    before = db.get(include=["documents", "metadatas"])
    artifact = refresh_corpus.artifact.read_bytes()

    assert run_cli(monkeypatch) == 1

    assert db.get(include=["documents", "metadatas"]) == before
    assert refresh_corpus.artifact.read_bytes() == artifact
    assert "rebuild the index" in capsys.readouterr().err


def test_cli_keeps_current_shared_video_owned_by_another_playlist(monkeypatch, refresh_corpus):
    from langchain_core.documents import Document

    db = refresh_corpus.db
    transcript = write_transcript(refresh_corpus.data_root, "capnhat")
    db.add_documents([Document(page_content="capnhat", metadata={
        "filename": "video", "playlist": OTHER_PLAYLIST_ID, "video_url": VIDEO_URL,
        "transcript_sha256": sha256(transcript.read_bytes()).hexdigest(),
    })], ids=["shared"])
    before = db.get(ids=["shared"], include=["documents", "metadatas"])

    assert run_cli(monkeypatch) == 0

    assert db.get(ids=["shared"], include=["documents", "metadatas"]) == before
    assert "botailieu" not in db.get(include=["documents"])["documents"]


def test_synchronized_shared_video_edits_preserve_both_snapshots(monkeypatch, tmp_path, refresh_corpus, capsys):
    db = refresh_corpus.db
    db.delete(ids=["unrelated"])
    original = refresh_corpus.data_root / FOLDER / "processed_transcripts" / "video.txt"
    shared = refresh_corpus.data_root / OTHER_PLAYLIST_ID / "processed_transcripts" / original.name
    write_json(shared.parents[1] / "metadata.json", {"playlist_id": OTHER_PLAYLIST_ID})
    shared.parent.mkdir()
    shared.write_bytes(original.read_bytes())
    assert run_cli(monkeypatch, "--playlist", OTHER_PLAYLIST_ID) == 0

    artifact = refresh_corpus.artifact
    second_artifact = artifact.parents[1] / OTHER_PLAYLIST_ID / artifact.name
    before = [path.read_bytes() for path in (artifact, second_artifact)]
    indexed = db.get(include=["documents", "metadatas"])
    edited = write_transcript(refresh_corpus.data_root, "capnhat").read_bytes()
    shared.write_bytes(edited)
    write_config(tmp_path, playlists=(PLAYLIST_ID, OTHER_PLAYLIST_ID))

    assert run_cli(monkeypatch) == 1

    error = capsys.readouterr().err
    for selected, other in ((PLAYLIST_ID, OTHER_PLAYLIST_ID), (OTHER_PLAYLIST_ID, PLAYLIST_ID)):
        assert f"Error processing {selected}: Video video has an unverified version in playlist {other}" in error
    assert "rebuild the index" in error
    assert [path.read_bytes() for path in (artifact, second_artifact)] == before
    assert db.get(include=["documents", "metadatas"]) == indexed
    assert original.read_bytes() == shared.read_bytes() == edited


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
    assert "Re-run the pipeline without --skip-transcript" in capsys.readouterr().err
    assert db.get(include=["documents", "metadatas"]) == before
    assert refresh_corpus.artifact.read_bytes() == published
    assert run_cli(monkeypatch) == 0
    assert set(db.get(include=["documents"])["documents"]) == {"capnhat", "khac", "cungdanhsach"}


@pytest.mark.parametrize("published", [False, True])
@pytest.mark.parametrize("previously_enriched", [False, True])
def test_cli_recovers_interrupted_ocr_refresh(monkeypatch, tmp_path, refresh_corpus, published, previously_enriched):
    db = refresh_corpus.db
    artifact = refresh_corpus.artifact
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    write_json(extraction / "video.json", [ocr_frame(2)])
    if previously_enriched:
        write_transcript(refresh_corpus.data_root, "goc")
        assert run_cli(monkeypatch) == 0
    write_transcript(refresh_corpus.data_root, "capnhat")

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as faults:
        if published:
            faults.setattr(type(db), "delete", interrupt)
        else:
            replace = Path.replace

            def interrupt_publication(path, target):
                if target.name == artifact.name and path.parent != target.parent:
                    interrupt()
                return replace(path, target)

            faults.setattr(Path, "replace", interrupt_publication)
        with pytest.raises(KeyboardInterrupt):
            run_cli(monkeypatch)

    mixed = db.get(where={"filename": "video"}, include=["documents", "metadatas"])
    assert "goc" in mixed["documents"] and "capnhat" in mixed["documents"]
    if previously_enriched:
        assert mixed["metadatas"][mixed["documents"].index("goc")]["ocr_content"] == OCR_TEXT
    if published:
        (extraction / "video.json").unlink()
    current_id = mixed["ids"][mixed["documents"].index("capnhat")]
    assert run_cli(monkeypatch) == 0
    current = db.get(where={"filename": "video"}, include=["documents", "metadatas"])
    assert current["ids"] == [current_id]
    assert current["documents"] == ["capnhat"]
    assert current["metadatas"][0]["ocr_content"] == OCR_TEXT
    assert {chunk["page_content"] for chunk in json.loads(artifact.read_text())} == {"capnhat", "cungdanhsach"}


@pytest.mark.parametrize("published", [False, True])
def test_full_retry_retires_same_hash_ocr_free_predecessor(monkeypatch, tmp_path, refresh_corpus, published):
    db = refresh_corpus.db
    artifact = refresh_corpus.artifact
    path = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER / "video.json"
    write_json(path, [ocr_frame(2)])
    neighbor = path.with_name("neighbor.json")
    write_json(neighbor, [])
    downloader = sys.modules["src.data_pipeline.data_loader.video_downloader"].VideoDownloader
    monkeypatch.setattr(downloader, "download_videos", lambda *args: {"status": "success"})

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as faults:
        if published:
            faults.setattr(type(db), "delete", interrupt)
        else:
            replace = Path.replace

            def interrupt_publication(source, target):
                if target.absolute() == artifact:
                    interrupt()
                return replace(source, target)

            faults.setattr(Path, "replace", interrupt_publication)
        with pytest.raises(KeyboardInterrupt):
            run_cli(monkeypatch, skip_visual=False)

    mixed = db.get(where={"filename": "video"}, include=["documents", "metadatas"])
    [enriched_id] = [id_ for id_, row in zip(mixed["ids"], mixed["metadatas"], strict=True) if row.get("ocr_content")]
    assert mixed["documents"].count("goc") == 2
    assert run_cli(monkeypatch, "--skip-transcript") == 1
    path.unlink()
    assert run_cli(monkeypatch, skip_visual=False) == 0
    current = db.get(where={"filename": "video"}, include=["documents", "metadatas"])
    assert enriched_id in current["ids"]
    assert sorted(current["documents"]) == ["botailieu", "goc"]
    assert next(
        chunk["metadata"]["ocr_content"]
        for chunk in json.loads(artifact.read_text(encoding="utf-8"))
        if chunk["page_content"] == "goc"
    ) == OCR_TEXT


def test_standalone_chunking_preserves_managed_artifact(monkeypatch, tmp_path, refresh_corpus, capsys):
    artifact = refresh_corpus.artifact
    before = artifact.read_bytes()
    transcript = write_transcript(refresh_corpus.data_root, "bai moi", filename="new")
    metadata_path = transcript.parents[1] / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["videos"].append({
        "video_id": "new", "title": "New Lesson", "url": "https://www.youtube.com/watch?v=new",
    })
    write_json(metadata_path, metadata)
    second = refresh_corpus.data_root / OTHER_PLAYLIST_ID
    write_json(second / "metadata.json", {
        "playlist_id": OTHER_PLAYLIST_ID,
        "videos": [{"video_id": "standalone", "title": "Standalone Lesson", "url": "https://www.youtube.com/watch?v=standalone"}],
    })
    unmanaged = second / "processed_transcripts" / "standalone.txt"
    unmanaged.parent.mkdir()
    unmanaged.write_text("0:00:00 - 0:00:05, bai rieng\n", encoding="utf-8")
    module = "src.data_pipeline.data_loader.file_loader"
    monkeypatch.delitem(sys.modules, module)

    listdir = os.listdir

    def managed_first(path):
        entries = listdir(path)
        if isinstance(path, (str, os.PathLike)) and Path(path) == Path("artifacts/data"):
            return sorted(entries, key=lambda name: name != FOLDER)
        return entries

    with monkeypatch.context() as batch:
        batch.setattr(os, "listdir", managed_first)
        runpy.run_module(module, run_name="__main__")

    report = capsys.readouterr().out
    assert f"Error processing playlist {FOLDER}:" in report
    assert "PUQ_CHUNKS_DIR" in report
    assert f"Error processing playlist {OTHER_PLAYLIST_ID}:" not in report
    assert artifact.read_bytes() == before
    exported_unmanaged = artifact.parents[1] / OTHER_PLAYLIST_ID / artifact.name
    exported = json.loads(exported_unmanaged.read_text(encoding="utf-8"))
    assert [chunk["page_content"] for chunk in exported] == ["bai rieng"]

    export = tmp_path / "export"
    monkeypatch.setenv("PUQ_CHUNKS_DIR", str(export))
    runpy.run_module(module, run_name="__main__")
    assert artifact.read_bytes() == before
    exported = json.loads((export / FOLDER / artifact.name).read_text(encoding="utf-8"))
    assert [chunk["page_content"] for chunk in exported] == ["bai moi"]


def test_interrupted_crawl_preserves_metadata_for_renamed_playlist(monkeypatch, tmp_path):
    root = tmp_path / "data"
    monkeypatch.setenv("PUQ_DATA_DIR", str(root))
    transcript = write_transcript(root, "capnhat")
    metadata = transcript.parents[1] / "metadata.json"
    previous = {"playlist_id": PLAYLIST_ID, "title": FOLDER}
    write_json(metadata, previous)
    fetched = {"playlist_id": PLAYLIST_ID, "title": "ten-moi", "videos": []}
    fetchers = ModuleType("src.data_pipeline.data_loader.youtube_fetchers")
    fetchers.PlaylistMetadataFetch = lambda pid: SimpleNamespace(
        playlist_name="ten-moi", convert_to_json_data=lambda: fetched.copy(),
    )
    fetchers.TranscriptAPIFetcher = object
    fetchers.TranscriptWhisperFetcher = lambda **kwargs: None
    fetchers.extract_playlist_id = lambda pid: pid
    for name in ("normalize_api_segments", "normalize_whisper_segments", "segments_to_txt_with_timestamp"):
        setattr(fetchers, name, None)
    monkeypatch.setitem(sys.modules, fetchers.__name__, fetchers)
    mod = runpy.run_module("src.data_pipeline.data_loader.coordinator")
    coordinator = mod["DataCoordinator"]()

    def interrupt(source, target):
        assert target == metadata
        assert json.loads(source.read_text(encoding="utf-8")) == fetched
        assert json.loads(metadata.read_text(encoding="utf-8")) == previous
        raise KeyboardInterrupt

    with monkeypatch.context() as faults:
        faults.setattr(Path, "replace", interrupt)
        with pytest.raises(KeyboardInterrupt):
            coordinator.process_playlist(PLAYLIST_ID)

    assert json.loads(metadata.read_text(encoding="utf-8")) == previous
    assert coordinator.process_playlist(PLAYLIST_ID) == FOLDER
    assert json.loads(metadata.read_text(encoding="utf-8")) == fetched
    assert not (root / "ten-moi").exists()
    assert "capnhat" in transcript.read_text(encoding="utf-8")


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


@pytest.mark.parametrize("record_location", ["artifact", "index"])
def test_cli_requires_missing_transcript_for_published_source(
    monkeypatch, tmp_path, refresh_corpus, local_pipeline, capsys, record_location,
):
    artifact = refresh_corpus.artifact
    if record_location == "artifact":
        monkeypatch.setenv("PUQ_VECTOR_DB_DIR", str(tmp_path / "empty-chroma"))
    else:
        artifact.unlink()
    before = artifact.read_bytes() if artifact.exists() else None
    db = refresh_corpus.open_db().db
    old_rows = db.get(include=["documents", "metadatas"])
    (refresh_corpus.data_root / FOLDER / "processed_transcripts/neighbor.txt").unlink()
    local_pipeline.videos.pop()

    assert run_cli(monkeypatch) == 1

    assert "Missing processed transcripts" in capsys.readouterr().err
    assert db.get(include=["documents", "metadatas"]) == old_rows
    assert (artifact.read_bytes() if artifact.exists() else None) == before


@pytest.mark.parametrize("mode", ["regenerated", "retained", "replay"])
def test_cli_rolls_back_if_any_transcript_changes_before_publication(monkeypatch, refresh_corpus, capsys, mode):
    db = refresh_corpus.db
    old_rows = db.get(include=["documents", "metadatas"])
    previous = refresh_corpus.artifact.read_bytes()
    args = ()
    if mode == "replay":
        args = ("--skip-transcript",)
        get_rows = type(db).get

        def edit_during_verification(self, *args, **kwargs):
            result = get_rows(self, *args, **kwargs)
            if kwargs.get("ids"):
                write_transcript(refresh_corpus.data_root, "capnhat")
            return result

        monkeypatch.setattr(type(db), "get", edit_during_verification)
    else:
        write_transcript(refresh_corpus.data_root, "capnhat")
        embeddings = refresh_corpus.embeddings
        embed = embeddings.embed_documents

        def edit_during_embedding(texts):
            write_transcript(refresh_corpus.data_root, "thaydoi", filename="video" if mode == "regenerated" else "neighbor")
            return embed(texts)

        monkeypatch.setattr(embeddings, "embed_documents", edit_during_embedding)

    assert run_cli(monkeypatch, *args) == 1
    assert "Transcript changed" in capsys.readouterr().err
    assert refresh_corpus.artifact.read_bytes() == previous
    assert db.get(include=["documents", "metadatas"]) == old_rows


@pytest.mark.parametrize("switch_strategy", [False, True])
def test_cli_refuses_ocr_replacement_without_published_frame_proof(monkeypatch, tmp_path, refresh_corpus, switch_strategy):
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    write_json(extraction / "neighbor.json", [ocr_frame(2)])
    write_transcript(refresh_corpus.data_root, "tamthoi", filename="neighbor")
    assert run_cli(monkeypatch) == 0
    db = refresh_corpus.db
    old_rows = db.get(include=["documents", "metadatas"])
    assert OCR_TEXT in [row.get("ocr_content") for row in old_rows["metadatas"]]
    artifact = refresh_corpus.artifact
    if switch_strategy:
        write_config(tmp_path, strategy="timestamp_90_30")
        artifact = artifact.with_name("chunks_timestamp_90_30.json")
    else:
        artifact.unlink()
    monkeypatch.setenv("PUQ_DATA_EXTRACTION_DIR", str(tmp_path / "no-ocr"))

    assert run_cli(monkeypatch) == 1
    assert not artifact.exists()
    assert db.get(include=["documents", "metadatas"]) == old_rows


@pytest.mark.parametrize("replacement_file", ["video", "01 - Bài học"])
@pytest.mark.parametrize("replay", [False, True])
def test_cli_keeps_exact_ocr_when_replacement_is_partial_or_misattributed(
    monkeypatch, tmp_path, refresh_corpus, replacement_file, replay,
):
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    complete = [ocr_frame(1), ocr_frame(3, "Derivative formula.")]
    write_json(extraction / "video.json", complete)
    write_transcript(refresh_corpus.data_root, "tamthoi")
    assert run_cli(monkeypatch) == 0
    artifact = refresh_corpus.artifact
    before = artifact.read_bytes()
    db = refresh_corpus.db
    old_rows = db.get(include=["documents", "metadatas"])
    assert f"{OCR_TEXT}\n---\nDerivative formula." in [row.get("ocr_content") for row in old_rows["metadatas"]]
    (extraction / "video.json").unlink()
    write_json(extraction / f"{replacement_file}.json", complete[:1] if replacement_file == "video" else complete)
    if not replay:
        write_transcript(refresh_corpus.data_root, "capnhat")

    status = run_cli(monkeypatch, *(("--skip-transcript",) if replay else ()))
    assert status == (0 if replay else 1)
    assert artifact.read_bytes() == before
    assert db.get(include=["documents", "metadatas"]) == old_rows

    write_json(extraction / "video.json", complete)
    assert run_cli(monkeypatch, *(("--skip-transcript",) if replay else ())) == 0
    current = db.get(where={"filename": "video"}, include=["documents", "metadatas"])
    assert ("tamthoi" if replay else "capnhat") in current["documents"]
    assert ("capnhat" if replay else "tamthoi") not in current["documents"]
    assert f"{OCR_TEXT}\n---\nDerivative formula." in [row.get("ocr_content") for row in current["metadatas"]]


@pytest.mark.parametrize(("start", "end"), [
    ("0:02:10", "0:02:20"),
    ("0:01:35", "0:01:50"),
    ("0:00:00", "0:02:00"),
])
def test_cli_refuses_moving_published_ocr_without_frame_proof(monkeypatch, tmp_path, refresh_corpus, start, end):
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    write_json(extraction / "video.json", [ocr_frame(10), ocr_frame(109)])
    transcript = write_transcript(refresh_corpus.data_root)
    transcript.write_text("0:00:00 - 0:01:40, goc\n", encoding="utf-8")
    assert run_cli(monkeypatch) == 0
    artifact = refresh_corpus.artifact
    before = artifact.read_bytes()
    db = refresh_corpus.db
    old_rows = db.get(include=["documents", "metadatas"])
    transcript.write_text(f"{start} - {end}, capnhat\n", encoding="utf-8")

    assert run_cli(monkeypatch) == 1
    assert artifact.read_bytes() == before
    assert db.get(include=["documents", "metadatas"]) == old_rows


def test_cli_refuses_to_copy_legacy_ocr_on_exact_span_edit(monkeypatch, tmp_path, refresh_corpus):
    from langchain_core.documents import Document

    db = refresh_corpus.db
    db.add_documents([Document(page_content="goc", metadata={
        "playlist": PLAYLIST_ID, "filename": "video", "video_url": VIDEO_URL,
        "start_timestamp": "0:00:00", "end_timestamp": "0:00:05", "ocr_content": OCR_TEXT,
    })], ids=["video_0"])
    previous = db.get(include=["documents", "metadatas"])
    artifact = refresh_corpus.artifact.read_bytes()
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    write_json(extraction / "video.json", [ocr_frame(2)])
    write_transcript(refresh_corpus.data_root, "capnhat")

    assert run_cli(monkeypatch) == 1
    assert db.get(include=["documents", "metadatas"]) == previous
    assert refresh_corpus.artifact.read_bytes() == artifact


@pytest.mark.parametrize(("timed", "frame_name", "expect_ocr"), [
    (False, "000120.webp", False),
    (True, "000120.webp", True),
    (True, "000121.webp", False),
    (True, "invalid.webp", False),
    (True, "120.jpg", False),
    (True, "unreadable", False),
    (True, "partial", False),
    (True, None, False),
])
def test_ocr_processor_uses_only_verified_frame_times(monkeypatch, tmp_path, timed, frame_name, expect_ocr):
    from src.data_pipeline.data_loader.ocr_processor import OCRProcessor

    fake_keyframe_decoder(monkeypatch)
    root = tmp_path / "keyframes"
    video = root / FOLDER / "video"
    video.mkdir(parents=True)
    if frame_name not in (None, "partial", "unreadable"):
        (video / frame_name).write_bytes(b"webp")
    if frame_name == "000120.webp":
        (video / "120.jpg").write_bytes(b"other")
    if frame_name == "unreadable":
        (video / "000120.webp").write_bytes(b"truncated")
    if frame_name == "partial":
        (video / "000120.webp").write_bytes(b"webp")
    unscoped = video.with_name("01 - Bài học")
    unscoped.mkdir()
    (unscoped / "000120.webp").touch()
    frame_times = {"video": {120: 5.0}} if timed else {}
    if frame_name == "partial":
        frame_times["video"][240] = 10.0
    output = tmp_path / "ocr"
    processor = OCRProcessor(output_root=str(output), use_llm=False)
    def recognize(image):
        assert image == b"webp"
        return OCR_TEXT

    monkeypatch.setattr(processor, "process_image", recognize)

    processor.process_playlist(root, FOLDER, frame_times)
    if expect_ocr:
        [frame] = json.loads((output / FOLDER / "video.json").read_text(encoding="utf-8"))
        assert frame["timestamp_s"] == 5
        assert not (output / FOLDER / "01 - Bài học.json").exists()
    else:
        assert not list((output / FOLDER).glob("*.json"))


def fake_keyframe_decoder(monkeypatch):
    cv2 = ModuleType("cv2")
    cv2.error = RuntimeError
    cv2.IMREAD_COLOR = 1
    cv2.imdecode = lambda data, mode: b"webp" if data.tobytes() == b"webp" else None
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    return cv2


@pytest.mark.parametrize(("kind", "bad_cache"), [
    ("scene", "["), ("scene", '{"scenes": []}'),
    ("ocr", "["), ("ocr", '[{"frame_idx": 24, "timestamp_s": 2, "text": "slide"}]'),
])
def test_visual_cache_replaces_unusable_json_atomically(monkeypatch, tmp_path, kind, bad_cache):
    fake_keyframe_decoder(monkeypatch)
    output = tmp_path / "cache"
    target = output / FOLDER / "video.json"
    target.parent.mkdir(parents=True)
    target.write_text(bad_cache, encoding="utf-8")
    if kind == "scene":
        module = runpy.run_module("src.data_pipeline.data_loader.scene_detector")
        processor = module["SceneDetector"](output_root=str(output))
        video_dir = tmp_path / "videos"
        video_dir.mkdir()
        (video_dir / "video.mp4").touch()
        monkeypatch.setattr(processor, "detect_scenes", lambda path: [[0, 48]])
        args = (video_dir, FOLDER, {"video"})
    else:
        from src.data_pipeline.data_loader.ocr_processor import OCRProcessor

        processor = OCRProcessor(output_root=str(output), use_llm=False)
        keyframes = tmp_path / "keyframes" / FOLDER / "video"
        keyframes.mkdir(parents=True)
        (keyframes / "000024.webp").write_bytes(b"webp")
        monkeypatch.setattr(processor, "process_image", lambda image: OCR_TEXT)
        args = (tmp_path / "keyframes", FOLDER, {"video": {24: 1.0}})

    def interrupt(source, destination):
        assert destination == target
        assert json.loads(source.read_text(encoding="utf-8"))
        assert target.read_text(encoding="utf-8") == bad_cache
        raise KeyboardInterrupt

    with monkeypatch.context() as fault:
        fault.setattr(Path, "replace", interrupt)
        with pytest.raises(KeyboardInterrupt):
            processor.process_playlist(*args)
    assert target.read_text(encoding="utf-8") == bad_cache
    assert set(target.parent.iterdir()) == {target}
    processor.process_playlist(*args)
    result = json.loads(target.read_text(encoding="utf-8"))
    if kind == "scene":
        assert result["scenes"] == [[0, 48]]
    else:
        assert result[0]["text"] == OCR_TEXT


def test_keyframe_extraction_retries_only_missing_scene_samples(monkeypatch, tmp_path):
    cv2 = fake_keyframe_decoder(monkeypatch)
    extractor_module = runpy.run_module("src.data_pipeline.data_loader.keyframe_extractor")

    videos = tmp_path / "videos"
    videos.mkdir()
    (videos / "video.mp4").touch()
    scenes = tmp_path / "scenes"
    write_json(scenes / FOLDER / "video.json", {"scenes": [[0, 40], [40, 80]]})
    extractor = extractor_module["KeyframeExtractor"](output_root=str(tmp_path / "keyframes"))
    timestamps = {"video": {20: 1.0, 60: 3.0}}
    calls = []
    output_dir = tmp_path / "keyframes" / FOLDER / "video"
    output_dir.mkdir(parents=True)
    (output_dir / "000020.webp").write_bytes(b"truncated")
    (output_dir / "60.jpg").write_bytes(b"webp")

    def probe(folder, requested, *, require_constant_spacing):
        assert requested == {"video": {20, 60}}
        assert require_constant_spacing
        return timestamps

    def seek(prop, index):
        calls.append(index)
        return index == 20 or calls.count(60) == 2

    cv2.CAP_PROP_POS_FRAMES = 1
    cv2.IMWRITE_WEBP_QUALITY = 1
    cv2.VideoCapture = lambda path: SimpleNamespace(
        set=seek, read=lambda: (True, object()), get=lambda prop: calls[-1] + 1, release=lambda: None,
    )
    cv2.imencode = lambda *args: (True, b"webp")
    original_replace = Path.replace

    def publish(source, target):
        if target.parent == output_dir:
            assert source.read_bytes() == b"webp"
            assert not target.exists() or target.read_bytes() == b"truncated"
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", publish)
    args = (videos, scenes, FOLDER, {"video"}, SimpleNamespace(get_frame_times=probe))
    assert extractor.process_playlist(*args) == {}
    assert extractor.process_playlist(*args) == timestamps
    assert extractor.process_playlist(*args) == timestamps
    assert calls == [20, 60, 60]
    assert {path.name for path in output_dir.iterdir()} == {"000020.webp", "000060.webp", "60.jpg"}


@pytest.mark.parametrize("damage", ["omitted", "reordered", "malformed", "music"])
def test_spellcheck_keeps_original_batch_when_caption_timing_changes(monkeypatch, damage):
    from src.data_pipeline.data_loader import llm_utils

    lines = [f"0:00:{second:02d} - 0:00:{second + 1:02d}, cach viet" for second in range(22)]

    def correct(batch):
        corrected = batch.replace("cach viet", "cách viết").splitlines()
        if len(corrected) == 20:
            if damage == "omitted":
                corrected.pop()
            elif damage == "reordered":
                corrected.reverse()
            elif damage == "music":
                corrected[-1] += " [Âm nhạc]"
            else:
                corrected[-1] = "cách viết"
        return "\n".join(corrected)

    fetchers = ModuleType("src.data_pipeline.data_loader.youtube_fetchers")
    for name in ("TranscriptWhisperFetcher", "normalize_whisper_segments", "segments_to_txt_with_timestamp", "save_json"):
        setattr(fetchers, name, None)
    monkeypatch.setitem(sys.modules, fetchers.__name__, fetchers)
    monkeypatch.setattr(llm_utils, "correct_transcript_spelling", correct)
    preprocess = runpy.run_module("src.data_pipeline.data_loader.preprocess")
    result, all_batches_corrected = preprocess["LLMSpellChecker"]().correct_text("\n".join(lines))
    assert result.splitlines() == lines[:20] + [line.replace("cach viet", "cách viết") for line in lines[20:]]
    assert not all_batches_corrected


@pytest.mark.parametrize("timestamp_field", ["pts", "pkt_pts"])
@pytest.mark.parametrize(("ticks", "expected"), [([0, 40, 80], 0.08), ([0, 40, 95], 0.095)])
def test_frame_probe_reads_canonical_media_without_writing_sidecar(
    monkeypatch, tmp_path, ticks, expected, timestamp_field,
):
    from src.data_pipeline.data_loader import video_downloader

    video = tmp_path / FOLDER / "video.mp4"
    video.parent.mkdir()
    video.touch()
    sidecar = video.with_name("video_info.json")
    sidecar.write_text('{"video.mp4": {"fps": 30}}', encoding="utf-8")
    before = sidecar.read_bytes()

    def probe(command, **kwargs):
        assert Path(command[-1]) == video
        return SimpleNamespace(stderr="", stdout=json.dumps({
            "streams": [{"time_base": "1/1000"}], "frames": [{timestamp_field: tick} for tick in ticks],
        }))

    monkeypatch.setattr(video_downloader.subprocess, "run", probe)
    downloader = video_downloader.VideoDownloader(str(tmp_path))
    assert downloader.get_frame_times(FOLDER, {"video": {2}}) == {"video": {2: expected}}
    assert downloader.get_frame_times(FOLDER, {"video": {2}}, require_constant_spacing=True) == (
        {} if expected == 0.095 else {"video": {2: expected}}
    )
    assert sidecar.read_bytes() == before
    assert set(video.parent.iterdir()) == {video, sidecar}


def test_download_recovers_missing_canonical_video_despite_archive(monkeypatch, tmp_path):
    from src.data_pipeline.data_loader import video_downloader

    video_dir = tmp_path / FOLDER
    video_dir.mkdir()
    archive = video_dir / "download_archive.txt"
    archive.write_text("youtube video\n", encoding="utf-8")
    (video_dir / "neighbor.mp4").touch()
    calls = []

    def download(command, **kwargs):
        calls.append(command)
        urls = command[command.index("--") + 1:]
        assert urls == [VIDEO_URL]
        if "--download-archive" not in command:
            (video_dir / "video.mp4").touch()

    monkeypatch.setattr(video_downloader.subprocess, "run", download)
    downloader = video_downloader.VideoDownloader(str(tmp_path))
    assert downloader.download_videos({"video": VIDEO_URL, "neighbor": NEIGHBOR_URL}, FOLDER)["status"] == "success"
    assert (video_dir / "video.mp4").is_file()
    assert downloader.download_videos({"video": VIDEO_URL}, FOLDER)["status"] == "success"
    assert len(calls) == 1
    assert archive.read_text(encoding="utf-8") == "youtube video\n"


def test_cli_rejects_ocr_from_artifact_with_wrong_video_url(monkeypatch, tmp_path, refresh_corpus):
    artifact = refresh_corpus.artifact
    chunks = json.loads(artifact.read_text(encoding="utf-8"))
    row = next(chunk["metadata"] for chunk in chunks if chunk["page_content"] == "goc")
    row.update(video_url=NEIGHBOR_URL, ocr_content=OCR_TEXT)
    write_json(artifact, chunks)
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    write_json(extraction / "video.json", [ocr_frame(2)])
    before = artifact.read_bytes()
    old_rows = refresh_corpus.db.get(include=["documents", "metadatas"])

    assert run_cli(monkeypatch) == 1
    assert artifact.read_bytes() == before
    assert refresh_corpus.db.get(include=["documents", "metadatas"]) == old_rows


def test_cli_retains_transcript_blank_and_music_exclusions(monkeypatch, refresh_corpus):
    transcript = write_transcript(refresh_corpus.data_root, "capnhat")
    with transcript.open("a", encoding="utf-8") as file:
        file.write("\n[Âm nhạc]\n")

    assert run_cli(monkeypatch) == 0
    assert set(refresh_corpus.db.get(include=["documents"])["documents"]) == {"capnhat", "khac", "cungdanhsach"}


@pytest.mark.parametrize("body", [
    "0:00:02 - 0:00:02, capnhat\n",
    "0:00:00 - 0:00:05, goc\n0:00:02 - 0:00:02, capnhat\n",
    "0:00:00 - 0:02:30, goc\n0:02:30 - 0:02:30, capnhat\n",
])
def test_cli_preserves_point_captions(monkeypatch, refresh_corpus, body):
    transcript = write_transcript(refresh_corpus.data_root)
    transcript.write_text(body, encoding="utf-8")

    assert run_cli(monkeypatch) == 0
    assert run_cli(monkeypatch, "--skip-transcript") == 0
    rows = refresh_corpus.db.get(where={"filename": "video"}, include=["documents"])
    assert any("capnhat" in text.split() for text in rows["documents"])


def test_cli_publishes_unenriched_transcript_after_download_failure(monkeypatch, tmp_path, local_pipeline):
    package = "src.data_pipeline.data_loader"
    write_config(tmp_path)
    write_transcript(tmp_path / "artifacts/data")
    downloader = SimpleNamespace(
        download_videos=lambda *args: {"status": "failed", "error": "Fixture download error"},
        get_frame_times=lambda *args: {},
    )
    monkeypatch.setattr(sys.modules[f"{package}.video_downloader"], "VideoDownloader", lambda **kwargs: downloader)
    for module, cls in (("scene_detector", "SceneDetector"), ("keyframe_extractor", "KeyframeExtractor"),
                        ("ocr_processor", "OCRProcessor")):
        monkeypatch.setattr(sys.modules[f"{package}.{module}"], cls,
                            lambda **kwargs: SimpleNamespace(process_playlist=lambda *args: None))

    assert run_cli(monkeypatch, skip_visual=False) == 0
    [(_, doc)] = local_pipeline.indexed
    assert doc.page_content == FRESH_TEXT
    assert not doc.metadata.get("ocr_content")


@pytest.mark.parametrize("recovery", ["wrong_fps", "no_fps", "repeat_missing", "split"])
def test_cli_validates_ocr_timing_and_coverage(monkeypatch, tmp_path, refresh_corpus, recovery):
    ocr = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER / "video.json"
    slides = [
        {"frame_idx": 120, "timestamp_s": 5, "text": OCR_TEXT},
        {"frame_idx": 1680, "timestamp_s": 70, "text": "Derivative formula."},
        {"frame_idx": 3120, "timestamp_s": 130, "text": OCR_TEXT},
    ]
    write_json(ocr, slides)
    transcript = write_transcript(refresh_corpus.data_root)
    transcript.write_text("0:00:00 - 0:02:30, goc\n", encoding="utf-8")
    assert run_cli(monkeypatch) == 0
    db = refresh_corpus.db
    previous = db.get(include=["documents", "metadatas"])
    artifact = refresh_corpus.artifact
    before = artifact.read_bytes()
    if recovery == "repeat_missing":
        write_json(ocr, slides[:2])
    elif recovery == "wrong_fps":
        write_json(ocr, [{**slide, "timestamp_s": slide["frame_idx"] / 30} for slide in slides])
    elif recovery == "no_fps":
        monkeypatch.setenv("PUQ_VIDEOS_DIR", str(tmp_path / "missing-media"))

    if recovery == "split":
        write_config(tmp_path, strategy="timestamp_90_30")
        transcript.write_text(
            "0:00:00 - 0:00:40, capnhat\n0:00:40 - 0:01:30, goc\n0:01:30 - 0:02:30, botailieu\n",
            encoding="utf-8",
        )
        write_json(ocr, [slides[-1]])
        assert run_cli(monkeypatch) == 1
        assert db.get(include=["documents", "metadatas"]) == previous
        assert artifact.read_bytes() == before
    else:
        transcript.write_text("0:00:00 - 0:02:31, capnhat\n", encoding="utf-8")
        assert run_cli(monkeypatch) == 1
        assert db.get(include=["documents", "metadatas"]) == previous
        assert artifact.read_bytes() == before


@pytest.mark.parametrize("invalid_cache", [None, "truncated", "wrong_time", "missing_time", "missing_text", "unknown_frame"])
def test_full_visual_run_scopes_ocr_to_affected_sources(monkeypatch, tmp_path, refresh_corpus, invalid_cache):
    edited = invalid_cache is not None
    package = "src.data_pipeline.data_loader"
    extraction = tmp_path / "artifacts/data_extraction/OCR/ocr_output_final" / FOLDER
    if not edited:
        write_json(extraction / "neighbor.json", [ocr_frame(2)])
        write_transcript(refresh_corpus.data_root, "cungdanhsachmoi", filename="neighbor")
        assert run_cli(monkeypatch) == 0
    neighbor_before = refresh_corpus.db.get(where={"filename": "neighbor"}, include=["metadatas"])
    monkeypatch.setattr(sys.modules[f"{package}.scene_detector"], "SceneDetector",
                        lambda **kwargs: SimpleNamespace(process_playlist=lambda *args: None))

    def extract_keyframes(*args):
        assert args[-2] == {"video"}
        keyframes = tmp_path / "artifacts/data_extraction/Keyframes" / FOLDER / "video"
        keyframes.mkdir(parents=True)
        (keyframes / "000048.webp").touch()
        return args[-1].get_frame_times(FOLDER, {"video": {48}}, require_constant_spacing=True)

    monkeypatch.setattr(sys.modules[f"{package}.keyframe_extractor"], "KeyframeExtractor",
                        lambda **kwargs: SimpleNamespace(process_playlist=extract_keyframes))

    def download_videos(self, urls, folder):
        assert urls == {"video": VIDEO_URL}
        assert folder == FOLDER
        return {"status": "success"}

    downloader = sys.modules[f"{package}.video_downloader"].VideoDownloader
    monkeypatch.setattr(downloader, "download_videos", download_videos)
    slide = f"{OCR_TEXT}\n---\nLimits"

    def run_ocr(keyframe_root, folder, frame_times):
        assert folder == FOLDER
        assert frame_times == {"video": {48: 2.0}}
        write_json(extraction / "video.json", [ocr_frame(2, slide)])

    monkeypatch.setattr(sys.modules[f"{package}.ocr_processor"], "OCRProcessor",
                        lambda **kwargs: SimpleNamespace(process_playlist=run_ocr))
    if edited:
        extraction.mkdir(parents=True, exist_ok=True)
        bad_ocr = extraction / "video.json"
        if invalid_cache == "truncated":
            bad_ocr.write_text("[", encoding="utf-8")
        elif invalid_cache == "missing_time":
            write_json(bad_ocr, [{"frame_idx": 48, "text": OCR_TEXT}])
        elif invalid_cache == "missing_text":
            write_json(bad_ocr, [{"frame_idx": 48, "timestamp_s": 2}])
        elif invalid_cache == "wrong_time":
            write_json(bad_ocr, [{**ocr_frame(2), "timestamp_s": 4}])
        else:
            write_json(bad_ocr, [ocr_frame(200)])
            get_frame_times = downloader.get_frame_times

            def probe(self, folder, requested, **kwargs):
                if requested == {"video": {4800}}:
                    return {}
                return get_frame_times(self, folder, requested, **kwargs)

            monkeypatch.setattr(downloader, "get_frame_times", probe)
        write_transcript(refresh_corpus.data_root, "capnhat")

    assert run_cli(monkeypatch, skip_visual=False) == 0

    assert refresh_corpus.db.get(where={"filename": "neighbor"}, include=["metadatas"]) == neighbor_before
    chunks = json.loads(refresh_corpus.artifact.read_text(encoding="utf-8"))
    [updated] = [chunk for chunk in chunks if chunk["page_content"] == ("capnhat" if edited else "goc")]
    assert updated["metadata"]["ocr_content"] == slide
    monkeypatch.setattr(downloader, "get_frame_times", lambda *args: pytest.fail("Unexpected media probe"))
    assert run_cli(monkeypatch, "--skip-transcript") == 0


@pytest.mark.parametrize("kind", ["recursive", "semantic"])
def test_text_chunks_verify_repeated_source_offsets(tmp_path, kind):
    from langchain_core.documents import Document
    from src.retrieval.text_splitters.chunker import RecursiveChunker, SemanticChunker

    if kind == "semantic":
        chunker = SemanticChunker.__new__(SemanticChunker)
        chunker.text_splitter = SimpleNamespace(split_documents=lambda docs: [
            Document(page_content="x", metadata={**docs[0].metadata, "start_index": offset})
            for offset in (0, 1, 2)
        ])
    else:
        chunker = RecursiveChunker(chunk_size=2, chunk_overlap=1)

    contents = "x x x"
    chunks = chunker.chunk([{
        "full_text": contents, "playlist": PLAYLIST_ID, "filename": "video", "title": "Example", "url": VIDEO_URL,
        "position_map": [
            {"pos_start": offset, "pos_end": offset + 2, "start": f"0:00:{second}", "end": f"0:00:{second + 5}"}
            for offset, second in ((0, 10), (2, 20), (4, 30))
        ],
    }], tmp_path)
    assert [(row.metadata["start_timestamp"], row.metadata["end_timestamp"]) for row in chunks] == [
        ("0:00:10", "0:00:15"), ("0:00:20", "0:00:25"), ("0:00:30", "0:00:35"),
    ]


@pytest.mark.parametrize("fallback", [False, True])
def test_recursive_overlap_keeps_offsets_with_repeated_text(tmp_path, fallback):
    from src.retrieval.text_splitters.chunker import (
        RecursiveChunker, SemanticChunker, seconds_to_timestamp, timestamp_to_seconds,
    )

    chunker = RecursiveChunker()
    if fallback:
        def unavailable(docs):
            raise RuntimeError("Semantic splitter unavailable")

        chunker = SemanticChunker.__new__(SemanticChunker)
        chunker.text_splitter = SimpleNamespace(split_documents=unavailable)

    term = "abcdefghi"
    chunks = chunker.chunk([{
        "full_text": " ".join([term] * 160), "playlist": PLAYLIST_ID, "filename": "video",
        "title": "Example", "url": VIDEO_URL,
        "position_map": [
            {"pos_start": i * 10, "pos_end": (i + 1) * 10,
             "start": seconds_to_timestamp(i), "end": seconds_to_timestamp(i + 1)}
            for i in range(160)
        ],
    }], tmp_path)
    assert [
        (len(chunk.page_content), timestamp_to_seconds(chunk.metadata["start_timestamp"]),
         timestamp_to_seconds(chunk.metadata["end_timestamp"]))
        for chunk in chunks
    ] == [(699, 0, 70), (699, 60, 130), (399, 120, 160)]
