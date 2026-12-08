"""
File: pipeline.py
Chức năng: Pipeline end-to-end tự động
    1. Transcript Flow: Crawl -> Preprocess -> Chunk
    2. Visual Flow: Download -> Scene -> Keyframe -> OCR
    3. Merge & Index: Combine -> Index Vector DB

Cách dùng:
    python -m src.data_pipeline.data_loader.pipeline 
    python -m src.data_pipeline.data_loader.pipeline --skip-visual
    python -m src.data_pipeline.data_loader.pipeline --playlist "PLb62OySGqC9wDaL2dnF_5J8f49e_YNi2f"
"""

from __future__ import annotations
import argparse
import sys
import os
import json
import shutil
import traceback
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

try:
    from src.data_pipeline.data_loader.coordinator import DataCoordinator, extract_playlist_id
    from src.data_pipeline.data_loader.preprocess import TranscriptPreprocessor
    from src.data_pipeline.data_loader.video_downloader import VideoDownloader
    from src.data_pipeline.data_loader.scene_detector import SceneDetector
    from src.data_pipeline.data_loader.keyframe_extractor import KeyframeExtractor
    from src.data_pipeline.data_loader.ocr_processor import OCRProcessor
    from src.data_pipeline.combine_content import ContentCombiner, ocr_span, read_ocr_frames
    from src.data_pipeline.data_loader.pipeline_state import PipelineState
    from src.data_pipeline.data_loader.utils import load_config, get_playlist_paths
    from src.data_pipeline.data_loader.file_loader import Loader, parse_transcript
    from src.retrieval.text_splitters.chunker import chunk_output_path, load_chunk_config
    from src.storage.vectorstore import VectorDB
    from src.shared.config import get_path
except ImportError as e:
    print(f"[ERROR] Lôi import module: {e}")
    sys.exit(1)

class DataPipeline:
    """Pipeline tự động cho Transcript và Visual."""
    
    def __init__(self, no_backup: bool = False):
        self.gpt_key = os.getenv("myAPIKey")
        self.state = PipelineState()
        self.no_backup = no_backup
        self._vector_db = None

    @property
    def vector_db(self):
        if self._vector_db is None:
            self._vector_db = VectorDB().db
        return self._vector_db

    def step1_crawl(self, playlist_url: str) -> str:
        """Crawl transcript & metadata. Trả về folder_name."""
        print("\n📥 BƯỚC 1: CRAWL TRANSCRIPTS")
        pid = extract_playlist_id(playlist_url)
        folder_name = DataCoordinator().process_playlist(playlist_url)
        if not folder_name:
            raise ValueError(f"Không tìm thấy metadata.json cho playlist {pid}")
        self.state.set_status(pid, "crawl", "done", folder_name=folder_name)
        return folder_name

    def step2_preprocess(self, folder_name: str, force: bool = False):
        """Dọn dẹp transcript."""
        print("\n🔧 BƯỚC 2: PREPROCESS TRANSCRIPTS")
        preprocessor = TranscriptPreprocessor(use_llm=True)
        data_dir = Path(get_path("data_dir")) / folder_name
        preprocessor.process_playlist(data_dir, force_refetch=force)
        self.state.set_status(folder_name, "preprocess", "done")

    @staticmethod
    def _chunk_id(chunk: dict) -> str:
        payload = json.dumps(chunk, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return f"puq:{sha256(payload).hexdigest()}"

    def _verified_index_chunks(self, ids: set[str]) -> dict:
        stored = self.vector_db.get(ids=sorted(ids), include=["documents", "metadatas"])
        return {
            chunk_id: {"page_content": text, "metadata": row}
            for chunk_id, text, row in zip(stored["ids"], stored["documents"], stored["metadatas"], strict=True)
            if row and self._chunk_id({"page_content": text, "metadata": row}) == chunk_id
        }

    @staticmethod
    def _check_transcript_digests(transcript_dir: Path, digests: dict[str, str]):
        current = {path.stem: sha256(path.read_bytes()).hexdigest() for path in transcript_dir.glob("*.txt")}
        if current != digests:
            raise ValueError(f"Transcript thay đổi trong lúc cập nhật: {transcript_dir}")

    def _transcript_only_id(self, chunk: dict) -> str:
        return self._chunk_id({"page_content": chunk["page_content"], "metadata": {
            key: value for key, value in chunk["metadata"].items() if key != "ocr_content"
        }})

    def _recover_ocr_backfill(self, chunks: list[dict], ids: set[str], current_ids: set[str]) -> list[dict]:
        if not ids < current_ids:
            return []
        verified = self._verified_index_chunks(current_ids)
        if current_ids != verified.keys():
            return []
        extra_ids = current_ids - ids
        predecessors = {
            self._transcript_only_id(chunk)
            for chunk in chunks if chunk["metadata"].get("ocr_content")
        }
        if extra_ids <= predecessors:
            return chunks

        pending = {}
        for chunk_id in extra_ids:
            chunk = verified[chunk_id]
            text = chunk["metadata"].get("ocr_content")
            predecessor = self._transcript_only_id(chunk)
            if not isinstance(text, str) or not text.strip() or predecessor not in ids or predecessor in pending:
                return []
            pending[predecessor] = chunk
        return [pending.get(self._chunk_id(chunk), chunk) for chunk in chunks]

    @staticmethod
    def _matches_transcript(chunks: list[dict], digest: str) -> bool:
        return bool(chunks) and all(
            chunk["metadata"].get("transcript_sha256") == digest and chunk["page_content"].strip()
            for chunk in chunks
        )

    @staticmethod
    def _check_shared_video(row: dict, digests: dict[str, str], names_by_url: dict[str, str]):
        filename = row.get("filename")
        url_filename = names_by_url.get(row.get("video_url"))
        if (filename in digests or url_filename in digests) and (
            url_filename != filename or row.get("transcript_sha256") != digests[filename]
        ):
            raise ValueError(
                f"Video {url_filename or filename} có phiên bản chưa xác minh trong playlist {row['playlist']}. "
                "Đối chiếu transcript của các playlist và xây dựng lại chỉ mục từ transcript đã xử lý."
            )

    def _indexed_chunks(self, playlist_id: str, digests: dict[str, str], names_by_url: dict[str, str]) -> dict:
        """Nhóm mọi chunk có ID playlist chính thức và phát hiện xung đột nguồn."""
        result = self.vector_db.get(include=["metadatas"])
        filenames = set(names_by_url.values()) | digests.keys()
        by_filename = defaultdict(dict)
        for chunk_id, metadata in zip(result["ids"], result["metadatas"], strict=True):
            metadata = metadata or {}
            playlist = metadata.get("playlist")
            filename = metadata.get("filename")
            if playlist == playlist_id and filename:
                by_filename[filename][chunk_id] = metadata
            elif playlist and playlist != playlist_id:
                self._check_shared_video(metadata, digests, names_by_url)
            else:
                legacy_name, _, ordinal = chunk_id.rpartition("_")
                if (
                    playlist == playlist_id or filename in filenames or metadata.get("video_url") in names_by_url
                    or (ordinal.isdigit() and legacy_name in filenames)
                ):
                    raise ValueError(
                        f"Không xác minh được nguồn của chunk cũ {chunk_id}. "
                        "Kiểm tra metadata nguồn hoặc xây dựng lại chỉ mục từ transcript đã xử lý."
                    )
        return by_filename

    def step3_chunk(
        self, folder_name: str, playlist_id: str, video_urls: dict[str, str],
        loader: Loader, changed: dict[Path, str], chunks_file: Path,
    ) -> list[dict]:
        """Tạo chunks tạm cho transcript mới hoặc đã thay đổi."""
        print("\n✂️ BƯỚC 3: CHUNKING")
        paths = get_playlist_paths(folder_name)
        if not self.no_backup:
            current_file = Path(paths["chunks_dir"]) / chunks_file.name
            self.state.backup("step3_chunk", folder_name, [str(current_file)])
        docs = loader.load([str(path) for path in changed], paths["metadata_file"], workers=2)
        for path, digest in changed.items():
            if sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Transcript thay đổi trong lúc đọc: {path}")

        chunks = loader.chunker(docs, chunks_file.parent)
        digests = {path.stem: digest for path, digest in changed.items()}
        for chunk in chunks:
            filename = chunk.metadata["filename"]
            if (
                filename not in digests or chunk.metadata["playlist"] != playlist_id
                or chunk.metadata.get("video_url") != video_urls[filename] or not chunk.page_content.strip()
            ):
                raise ValueError(f"Chunk không hợp lệ cho transcript: {filename}")
            chunk.metadata["transcript_sha256"] = digests[filename]
        missing = digests.keys() - {chunk.metadata["filename"] for chunk in chunks}
        if missing:
            raise ValueError(f"Transcript không tạo được chunks hợp lệ: {sorted(missing)}")
        self.state.set_status(folder_name, "chunk", "done")
        return [{"page_content": chunk.page_content, "metadata": chunk.metadata} for chunk in chunks]

    @staticmethod
    def _existing_chunks_file(chunks_dir: Path, indexed: dict) -> Path:
        """Chọn artifact của strategy đã dùng để tạo chỉ mục."""
        strategy, _ = load_chunk_config()
        if strategy == "semantic" and {
            row.get("chunk_strategy") for rows in indexed.values() for row in rows.values()
        } == {"recursive"}:
            strategy = "recursive"
        chunks_file = chunk_output_path(chunks_dir, strategy)
        legacy_file = chunks_file.with_name("semantic_chunks.json")
        if not chunks_file.exists() and legacy_file.is_file():
            return legacy_file
        return chunks_file

    def step4_download(self, video_urls: dict[str, str], folder_name: str):
        """Download video."""
        print("\n🎥 BƯỚC 4: DOWNLOAD VIDEOS")
        downloader = VideoDownloader(output_root=get_path("videos_dir"))
        result = downloader.download_videos(video_urls, folder_name)
        self.state.set_status(folder_name, "download", "done" if result["status"] == "success" else "failed")

    def step5_visual_extract(self, folder_name: str, video_ids: set[str], downloader: VideoDownloader):
        """Scene & Keyframe extraction."""
        print("\n🖼️ BƯỚC 5: SCENE & KEYFRAME EXTRACTION")
        paths = get_playlist_paths(folder_name)
        
        scene_root = str(Path(paths["scene_dir"]).parent)
        detector = SceneDetector(output_root=scene_root)
        detector.process_playlist(paths["videos_dir"], folder_name, video_ids)
        
        extractor = KeyframeExtractor(output_root=str(Path(paths["keyframes_dir"]).parent))
        frame_times = extractor.process_playlist(paths["videos_dir"], scene_root, folder_name, video_ids, downloader)
        self.state.set_status(folder_name, "visual_extract", "done")
        return frame_times

    def step6_ocr(self, folder_name: str, frame_times: dict[str, dict[int, float]]):
        """OCR keyframes."""
        print("\n🔍 BƯỚC 6: OCR KEYFRAMES")
        paths = get_playlist_paths(folder_name)
        
        processor = OCRProcessor(output_root=str(Path(paths["ocr_dir"]).parent))
        processor.process_playlist(Path(paths["keyframes_dir"]).parent, folder_name, frame_times)
        self.state.set_status(folder_name, "ocr", "done")

    def step7_combine(
        self, folder_name: str, chunks_file: Path, frame_times: dict[str, dict[int, float]],
    ):
        """Gộp OCR vào Chunk."""
        print("\n🔗 BƯỚC 7: COMBINE CONTENT")
        paths = get_playlist_paths(folder_name)
        if not self.no_backup:
            self.state.backup("step7_combine", folder_name, [str(chunks_file)])
            
        combiner = ContentCombiner()
        combiner.combine_for_playlist(
            folder_name, paths["ocr_dir"], chunks_file,
            frame_times=frame_times,
        )
        self.state.set_status(folder_name, "combine", "done")

    def step8_index(
        self, folder_name: str, chunks_file: Path, target: Path, indexed: dict,
        transcript_dir: Path, digests: dict[str, str], published_ocr: dict[str, str], affected: set[str],
    ):
        """Đăng chunks mới, sau đó xóa chunk cũ của đúng nguồn."""
        print("\n🗄️ BƯỚC 8: INDEX TO VECTOR DB")
        from langchain_core.documents import Document

        chunks_data = json.loads(chunks_file.read_text(encoding="utf-8"))
        new_docs = {}
        replacement_ids = set()
        for chunk in chunks_data:
            chunk_id = self._chunk_id(chunk)
            replacement_ids.add(chunk_id)
            if chunk_id not in indexed[chunk["metadata"]["filename"]]:
                new_docs[chunk_id] = Document(**chunk)
        stale_ids = {chunk_id for rows in indexed.values() for chunk_id in rows} - replacement_ids
        retiring_ocr = published_ocr.keys() - replacement_ids
        protected = set(retiring_ocr)
        if retiring_ocr:
            def ocr_signature(row):
                return row.get("playlist"), row.get("video_url"), ocr_span(row), row.get("ocr_content")

            retiring_names = {published_ocr[chunk_id] for chunk_id in retiring_ocr}
            retained = defaultdict(set)
            for chunk in chunks_data:
                name = chunk["metadata"]["filename"]
                if name not in affected and name in retiring_names:
                    retained[name].add(self._chunk_id(chunk))
            check_ids = retiring_ocr | set().union(*retained.values())
            verified = self._verified_index_chunks(check_ids)
            eligible = affected | {name for name, ids in retained.items() if ids <= verified.keys()}
            replacements = {
                ocr_signature(row) for chunk in chunks_data if
                (row := chunk["metadata"])["filename"] in eligible and row.get("ocr_content")
            }
            protected -= {
                chunk_id for chunk_id in retiring_ocr & stale_ids & verified.keys()
                if ocr_signature(verified[chunk_id]["metadata"]) in replacements
            }
        if protected:
            names = ", ".join(sorted({published_ocr[chunk_id] for chunk_id in protected}))
            raise ValueError(
                f"Không xác minh được nguồn frame OCR đã xuất bản cho video {names}. "
                "Giữ corpus cũ và tạo lại OCR khi xây dựng lại chỉ mục theo hướng dẫn."
            )

        previous = chunks_file.with_suffix(".previous")
        if target.is_file():
            shutil.copyfile(target, previous)

        published = False
        try:
            if new_docs:
                self.vector_db.add_documents(list(new_docs.values()), ids=list(new_docs))
            self._check_transcript_digests(transcript_dir, digests)
            chunks_file.replace(target)
            published = True
            if stale_ids:
                self.vector_db.delete(ids=sorted(stale_ids))
        except Exception:
            try:
                if published:
                    if previous.is_file():
                        previous.replace(target)
                    else:
                        target.unlink()
            finally:
                if new_docs:
                    self.vector_db.delete(ids=list(new_docs))
            raise

        print(f"✅ Đã thêm {len(new_docs)} chunks và xóa {len(stale_ids)} chunks cũ.")
        self.state.set_status(folder_name, "index", "done")

    def run_playlist(self, url: str, skip_transcript=False, skip_visual=False, force_preprocess=False):
        """Chạy full pipeline cho 1 playlist."""
        folder_name = self.step1_crawl(url)
        paths = get_playlist_paths(folder_name)
        metadata = json.loads(Path(paths["metadata_file"]).read_text(encoding="utf-8"))
        playlist_id = metadata["playlist_id"]
        if not playlist_id or playlist_id != extract_playlist_id(url):
            raise ValueError(f"Metadata không khớp với playlist: {url}")
        video_urls = {video["video_id"]: video["url"] for video in metadata["videos"]}

        if not skip_transcript:
            self.step2_preprocess(folder_name, force=force_preprocess)

        chunks_dir = Path(paths["chunks_dir"])
        transcript_dir = Path(paths["data_dir"]) / "processed_transcripts"
        transcripts = {path.stem: path for path in transcript_dir.glob("*.txt")}
        digests = {name: sha256(path.read_bytes()).hexdigest() for name, path in transcripts.items()}
        names_by_url = {url: name for name, url in video_urls.items() if url}
        indexed = self._indexed_chunks(playlist_id, digests, names_by_url)
        if skip_transcript:
            target = self._existing_chunks_file(chunks_dir, indexed)
            if not target.is_file():
                raise FileNotFoundError(f"Không tìm thấy file chunks: {target}")
        else:
            if not transcripts:
                raise FileNotFoundError(f"Không tìm thấy transcript đã xử lý tại: {transcript_dir}")
            loader = Loader(open_api_key=self.gpt_key, vector_db=self.vector_db)
            target = loader.chunker.output_path(chunks_dir)

        replay_error = (
            f"Không xác minh được chunks của {playlist_id} với transcript và chỉ mục hiện tại. "
            "Chạy lại pipeline không dùng --skip-transcript trước khi mở phục vụ."
        )
        sources = defaultdict(list)
        if target.is_file():
            for chunk in json.loads(target.read_text(encoding="utf-8")):
                row = chunk["metadata"]
                filename = row.get("filename")
                playlist = row.get("playlist")
                if playlist != playlist_id or not filename:
                    raise ValueError(
                        f"Không xác minh được nguồn của chunk trong {target}. "
                        "Khôi phục artifact có ID playlist hoặc xây dựng lại chỉ mục từ transcript đã xử lý. "
                        "Chạy lại pipeline không dùng --skip-transcript trước khi mở phục vụ."
                    )
                sources[filename].append(chunk)

        missing = (indexed.keys() | sources.keys()) - transcripts.keys()
        if missing:
            raise ValueError(
                f"Thiếu transcript đã xử lý cho các nguồn đã xuất bản: {sorted(missing)}. "
                "Khôi phục transcript rồi chạy lại pipeline trước khi mở phục vụ."
            )
        unknown = {name for name in transcripts if not video_urls.get(name)}
        if unknown:
            raise ValueError(f"Thiếu URL video trong metadata của playlist {playlist_id}: {sorted(unknown)}")
        changed = {}
        staged = []
        for filename, path in transcripts.items():
            digest = digests[filename]
            chunks = sources.get(filename, [])
            old = indexed[filename]
            ids = {self._chunk_id(chunk) for chunk in chunks}
            current_ids = {chunk_id for chunk_id, row in old.items() if row.get("transcript_sha256") == digest}
            if (
                self._matches_transcript(chunks, digest)
                and all(chunk["metadata"].get("video_url") == video_urls[filename] for chunk in chunks)
                and (not skip_transcript or ids == old.keys())
            ):
                if ids != current_ids:
                    chunks = [] if skip_transcript else self._recover_ocr_backfill(chunks, ids, current_ids)
                if chunks:
                    text, _, _ = parse_transcript(path)
                    if not text:
                        raise ValueError(f"Transcript không có nội dung hợp lệ: {path}")
                    staged.extend(chunks)
                    continue
            changed[path] = digest

        if skip_transcript and (changed or not transcripts):
            raise ValueError(replay_error)
        if skip_transcript and skip_visual:
            ids = {self._chunk_id(chunk) for chunk in staged}
            if ids != self._verified_index_chunks(ids).keys():
                raise ValueError(replay_error)
            self._check_transcript_digests(transcript_dir, digests)
            return

        affected = {path.stem for path in changed}
        published_ocr = {
            chunk_id: filename for filename, rows in indexed.items() for chunk_id, row in rows.items()
            if row.get("ocr_content")
        }
        published_ocr.update({
            self._chunk_id(chunk): filename for filename, chunks in sources.items() for chunk in chunks
            if chunk["metadata"].get("ocr_content")
        })
        chunks_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=chunks_dir) as temp_dir:
            chunks_file = Path(temp_dir) / target.name
            if changed:
                staged.extend(self.step3_chunk(folder_name, playlist_id, video_urls, loader, changed, chunks_file))
            chunks_file.write_text(json.dumps(staged, ensure_ascii=False, indent=4), encoding="utf-8")
            visual_ids = affected
            if not affected and not skip_visual:
                visual_ids = {
                    name for name in sources if not any(row.get("ocr_content") for row in indexed[name].values())
                }
            requested = {}
            extract_ids = set()
            for name in visual_ids:
                ocr_file = Path(paths["ocr_dir"]) / f"{name}.json"
                if ocr_file.is_file():
                    try:
                        indices = set(read_ocr_frames(ocr_file))
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        print(f"⚠️ Không đọc được frame OCR trong {ocr_file}: {exc}")
                    else:
                        if indices:
                            requested[name] = indices
                        continue
                if not skip_visual:
                    extract_ids.add(name)
            frame_times = {}
            if requested or extract_ids:
                downloader = VideoDownloader(output_root=get_path("videos_dir"))
            if extract_ids or (requested and not skip_visual):
                self.step4_download({name: video_urls[name] for name in sorted(requested.keys() | extract_ids)}, folder_name)
            if requested:
                probed = downloader.get_frame_times(folder_name, requested)
                for name in requested:
                    try:
                        timestamps = probed[name]
                        read_ocr_frames(Path(paths["ocr_dir"]) / f"{name}.json", timestamps)
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        print(f"⚠️ Không xác minh được frame OCR của {name}: {exc}")
                        if not skip_visual:
                            extract_ids.add(name)
                    else:
                        frame_times[name] = timestamps
            if extract_ids:
                fresh_frames = self.step5_visual_extract(folder_name, extract_ids, downloader)
                if fresh_frames:
                    self.step6_ocr(folder_name, fresh_frames)
                    frame_times.update(fresh_frames)
            self.step7_combine(folder_name, chunks_file, frame_times)
            self.step8_index(folder_name, chunks_file, target, indexed, transcript_dir, digests, published_ocr, affected)

    def run_from_config(self, skip_transcript=False, skip_visual=False, force_preprocess=False) -> int:
        """Chạy các playlist đã bật và trả về mã thoát cho CLI."""
        config = load_config()
        playlists = config.get("playlists", [])
        enabled = [p for p in playlists if p.get("enabled", True)]
        
        if not enabled:
            print("⚠️ Không có playlist nào được enable trong config.yaml")
            return 0

        print(f"🚀 Bắt đầu xử lý {len(enabled)} playlists...")
        exit_code = 0
        for p in enabled:
            url = p.get("url")
            try:
                if not url:
                    raise ValueError("Playlist thiếu URL trong config.yaml")
                self.run_playlist(url, skip_transcript, skip_visual, force_preprocess)
            except Exception as e:
                print(f"❌ Lỗi khi xử lý {url}: {e}", file=sys.stderr)
                traceback.print_exc()
                exit_code = 1
        return exit_code

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="End-to-End RAG Data Pipeline")
    parser.add_argument("--playlist", type=str, help="URL playlist YouTube cụ thể")
    parser.add_argument("--skip-transcript", action="store_true", help="Bỏ qua luồng transcript")
    parser.add_argument("--skip-visual", action="store_true", help="Bỏ qua luồng visual")
    parser.add_argument("--force-refetch", action="store_true", help="Force preprocess transcript")
    parser.add_argument("--no-backup", action="store_true", help="Bỏ qua bước backup")
    parser.add_argument("--status", action="store_true", help="Xem trạng thái pipeline")
    
    args = parser.parse_args()
    
    pipeline = DataPipeline(no_backup=args.no_backup)
    
    if args.status:
        pipeline.state.print_status()
    elif args.playlist:
        pipeline.run_playlist(args.playlist, skip_transcript=args.skip_transcript, 
                             skip_visual=args.skip_visual, force_preprocess=args.force_refetch)
    else:
        sys.exit(pipeline.run_from_config(
            skip_transcript=args.skip_transcript,
            skip_visual=args.skip_visual,
            force_preprocess=args.force_refetch,
        ))
