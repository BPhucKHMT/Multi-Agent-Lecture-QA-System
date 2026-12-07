"""
File: pipeline.py
Chức năng: Pipeline end-to-end tự động
    1. Transcript Flow: Crawl -> Preprocess -> Chunk
    2. Visual Flow: Download -> Scene -> Keyframe -> OCR
    3. Merge & Index: Combine -> Index Vector DB

Cách dùng:
    python -m src.data_pipeline.data_loader.pipeline 
    python -m src.data_pipeline.data_loader.pipeline --skip-visual
    python -m src.data_pipeline.data_loader.pipeline --playlist "cs315-may-hoc-nang-cao"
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
    from src.data_pipeline.data_loader.coordinator import DataCoordinator, extract_playlist_id, PlaylistMetadataFetch
    from src.data_pipeline.data_loader.preprocess import TranscriptPreprocessor
    from src.data_pipeline.data_loader.video_downloader import VideoDownloader
    from src.data_pipeline.data_loader.scene_detector import SceneDetector
    from src.data_pipeline.data_loader.keyframe_extractor import KeyframeExtractor
    from src.data_pipeline.data_loader.ocr_processor import OCRProcessor
    from src.data_pipeline.combine_content import ContentCombiner
    from src.data_pipeline.data_loader.pipeline_state import PipelineState
    from src.data_pipeline.data_loader.utils import load_config, get_playlist_paths, slugify
    from src.data_pipeline.data_loader.file_loader import Loader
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
        coord = DataCoordinator()
        # Trích xuất folder name trước khi crawl để map
        pid = extract_playlist_id(playlist_url)
        meta = PlaylistMetadataFetch(pid)
        meta.convert_to_json_data() # Kích hoạt việc fetch metadata
        folder_name = meta.playlist_name
        
        if not folder_name:
            # Fallback if playlist_name is still None
            folder_name = slugify(meta.title) if hasattr(meta, 'title') and meta.title else pid

        coord.process_playlist(playlist_url)
        self.state.set_status(pid, "crawl", "done", folder_name=folder_name)
        return folder_name

    def step2_preprocess(self, folder_name: str, force: bool = False):
        """Dọn dẹp transcript."""
        print("\n🔧 BƯỚC 2: PREPROCESS TRANSCRIPTS")
        preprocessor = TranscriptPreprocessor(use_llm=True)
        data_dir = Path(get_path("data_dir")) / folder_name
        preprocessor.process_playlist(data_dir, force_refetch=force)
        self.state.set_status(folder_name, "preprocess", "done")

    def _indexed_chunks(self, playlist_id: str) -> dict:
        """Nhóm chunk đang index của playlist theo filename."""
        result = self.vector_db.get(where={"playlist": playlist_id}, include=["metadatas"])
        by_filename = defaultdict(dict)
        for chunk_id, metadata in zip(result["ids"], result["metadatas"], strict=True):
            by_filename[metadata.get("filename")][chunk_id] = metadata
        return by_filename

    def step3_chunk(self, folder_name: str, playlist_id: str, staging_dir: Path) -> Path | None:
        """Tạo chunks tạm cho transcript mới hoặc đã thay đổi."""
        print("\n✂️ BƯỚC 3: CHUNKING")
        paths = get_playlist_paths(folder_name)
        transcript_path = Path(paths["data_dir"]) / "processed_transcripts"
        txt_files = list(transcript_path.glob("*.txt"))
        if not txt_files:
            raise FileNotFoundError(f"Không tìm thấy transcript đã xử lý tại: {transcript_path}")

        indexed = self._indexed_chunks(playlist_id)
        changed = {}
        for path in txt_files:
            digest = sha256(path.read_bytes()).hexdigest()
            indexed_digests = {
                row.get("transcript_sha256") for row in indexed[path.stem].values()
            }
            if indexed_digests != {digest}:
                changed[path] = digest

        if not changed:
            print(f"✅ Transcript của playlist '{folder_name}' không thay đổi. Bỏ qua bước Chunking.")
            return None

        print(f"[{folder_name}] Cần xử lý: {len(changed)}/{len(txt_files)} file")
        loader = Loader(open_api_key=self.gpt_key, vector_db=self.vector_db)
        chunks_file = loader.chunker.output_path(staging_dir)
        if not self.no_backup:
            current_file = Path(paths["chunks_dir"]) / chunks_file.name
            self.state.backup("step3_chunk", folder_name, [str(current_file)])
        docs = loader.load([str(path) for path in changed], paths["metadata_file"], workers=2)
        for path, digest in changed.items():
            if sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Transcript thay đổi trong lúc đọc: {path}")

        chunks = loader.chunker(docs, staging_dir)
        digests = {path.stem: digest for path, digest in changed.items()}
        for chunk in chunks:
            filename = chunk.metadata["filename"]
            if filename not in digests or chunk.metadata["playlist"] != playlist_id or not chunk.page_content.strip():
                raise ValueError(f"Chunk không hợp lệ cho transcript: {filename}")
            chunk.metadata["transcript_sha256"] = digests[filename]
        missing = digests.keys() - {chunk.metadata["filename"] for chunk in chunks}
        if missing:
            raise ValueError(f"Transcript không tạo được chunks hợp lệ: {sorted(missing)}")
        chunks_file.write_text(json.dumps([
            {"page_content": chunk.page_content, "metadata": chunk.metadata} for chunk in chunks
        ], ensure_ascii=False, indent=4), encoding="utf-8")

        self.state.set_status(folder_name, "chunk", "done")
        return chunks_file

    @staticmethod
    def _existing_chunks_file(chunks_dir: str) -> Path:
        """Ưu tiên file của strategy đã cấu hình khi tái sử dụng chunks."""
        strategy, _ = load_chunk_config()
        chunks_file = chunk_output_path(chunks_dir, strategy)
        legacy_file = chunks_file.with_name("semantic_chunks.json")
        if not chunks_file.exists() and legacy_file.is_file():
            return legacy_file
        return chunks_file

    def step4_download(self, playlist_url: str, folder_name: str):
        """Download video."""
        print("\n🎥 BƯỚC 4: DOWNLOAD VIDEOS")
        downloader = VideoDownloader(output_root=get_path("videos_dir"))
        downloader.download_playlist(playlist_url, folder_name)
        downloader.get_technical_data(folder_name)
        self.state.set_status(folder_name, "download", "done")

    def step5_visual_extract(self, folder_name: str):
        """Scene & Keyframe extraction."""
        print("\n🖼️ BƯỚC 5: SCENE & KEYFRAME EXTRACTION")
        paths = get_playlist_paths(folder_name)
        
        scene_root = str(Path(paths["scene_dir"]).parent)
        detector = SceneDetector(output_root=scene_root)
        detector.process_playlist(paths["videos_dir"], folder_name)
        
        extractor = KeyframeExtractor(output_root=str(Path(paths["keyframes_dir"]).parent))
        extractor.process_playlist(paths["videos_dir"], scene_root, folder_name)
        self.state.set_status(folder_name, "visual_extract", "done")

    def step6_ocr(self, folder_name: str):
        """OCR keyframes."""
        print("\n🔍 BƯỚC 6: OCR KEYFRAMES")
        paths = get_playlist_paths(folder_name)
        
        # Load video info for FPS
        info_path = Path(paths["videos_dir"]) / "video_info.json"
        video_info = {}
        if info_path.exists():
            with open(info_path, "r") as f:
                video_info = json.load(f)
                
        processor = OCRProcessor(output_root=str(Path(paths["ocr_dir"]).parent))
        processor.process_playlist(Path(paths["keyframes_dir"]).parent, folder_name, video_info)
        self.state.set_status(folder_name, "ocr", "done")

    def step7_combine(self, folder_name: str, chunks_file: Path):
        """Gộp OCR vào Chunk."""
        print("\n🔗 BƯỚC 7: COMBINE CONTENT")
        paths = get_playlist_paths(folder_name)
        if not self.no_backup:
            self.state.backup("step7_combine", folder_name, [str(chunks_file)])
            
        combiner = ContentCombiner()
        combiner.combine_for_playlist(folder_name, paths["ocr_dir"], chunks_file)
        self.state.set_status(folder_name, "combine", "done")

    def step8_index(self, folder_name: str, playlist_id: str, chunks_file: Path, target: Path, *, refresh: bool):
        """Đăng chunks mới, sau đó xóa chunk cũ của đúng nguồn."""
        print("\n🗄️ BƯỚC 8: INDEX TO VECTOR DB")
        from langchain_core.documents import Document

        chunks_data = json.loads(chunks_file.read_text(encoding="utf-8"))
        sources = defaultdict(list)
        for chunk in chunks_data:
            metadata = chunk["metadata"]
            metadata["playlist"] = metadata.get("playlist") or playlist_id
            if metadata["playlist"] == playlist_id:
                sources[metadata["filename"]].append(chunk)

        indexed = self._indexed_chunks(playlist_id)
        new_docs = {}
        stale_ids = set()
        for filename, chunks in sources.items():
            old = indexed[filename]
            old_digests = {row.get("transcript_sha256") for row in old.values()}
            digests = {chunk["metadata"].get("transcript_sha256") for chunk in chunks}
            if not refresh and old_digests - {None} and old_digests != digests:
                print(f"⚠️ Bỏ qua chunks cũ của {playlist_id}/{filename}.")
                continue

            # ID phụ thuộc nội dung để giữ nguyên vectors cũ cho đến khi thay thế thành công.
            replacement_ids = set()
            for chunk in chunks:
                payload = json.dumps(chunk, sort_keys=True, ensure_ascii=False).encode("utf-8")
                chunk_id = f"puq:{sha256(payload).hexdigest()}"
                replacement_ids.add(chunk_id)
                if chunk_id not in old:
                    new_docs[chunk_id] = Document(**chunk)

            if refresh or None not in digests:
                stale_ids.update(old.keys() - replacement_ids)
            else:
                # Artifact cũ có thể chỉ chứa một phần transcript.
                ordinals = {chunk["metadata"].get("chunk_id", 0) for chunk in chunks}
                stale_ids.update(
                    chunk_id for chunk_id in old.keys() - replacement_ids
                    if old[chunk_id].get("chunk_id", 0) in ordinals
                )

        previous = chunks_file.with_suffix(".previous")
        if target.is_file():
            shutil.copyfile(target, previous)
            if refresh:
                unchanged = [
                    chunk for chunk in json.loads(previous.read_text(encoding="utf-8"))
                    if (chunk["metadata"].get("playlist") or playlist_id) != playlist_id
                    or chunk["metadata"]["filename"] not in sources
                ]
                chunks_data = unchanged + chunks_data
        chunks_file.write_text(json.dumps(chunks_data, ensure_ascii=False, indent=4), encoding="utf-8")

        published = False
        try:
            if new_docs:
                self.vector_db.add_documents(list(new_docs.values()), ids=list(new_docs))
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
        # Step 1 luôn chạy để lấy folder_name
        folder_name = self.step1_crawl(url)
        
        if not skip_transcript:
            self.step2_preprocess(folder_name, force=force_preprocess)

        paths = get_playlist_paths(folder_name)
        metadata_file = Path(paths["metadata_file"])
        playlist_id = folder_name
        if metadata_file.is_file():
            playlist_id = json.loads(metadata_file.read_text(encoding="utf-8"))["playlist_id"]

        chunks_dir = Path(paths["chunks_dir"])
        chunks_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=chunks_dir) as temp_dir:
            staging_dir = Path(temp_dir)
            chunks_file = None if skip_transcript else self.step3_chunk(folder_name, playlist_id, staging_dir)

            if not skip_visual:
                self.step4_download(url, folder_name)
                self.step5_visual_extract(folder_name)
                self.step6_ocr(folder_name)

            refresh = chunks_file is not None
            if refresh:
                target = chunks_dir / chunks_file.name
            else:
                target = self._existing_chunks_file(chunks_dir)
                if not target.is_file():
                    if skip_transcript:
                        raise FileNotFoundError(f"Không tìm thấy file chunks: {target}")
                    return
                chunks_file = staging_dir / target.name
                shutil.copyfile(target, chunks_file)

            self.step7_combine(folder_name, chunks_file)
            self.step8_index(folder_name, playlist_id, chunks_file, target, refresh=refresh)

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
