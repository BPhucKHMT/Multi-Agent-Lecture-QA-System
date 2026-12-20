from typing import List, Union
import glob
import json
import os
from tqdm import tqdm
import multiprocessing


from dotenv import load_dotenv

from src.data_pipeline.data_loader.utils import CAPTION_LINE, is_indexable_caption
from src.storage.vectorstore import VectorDB # check which files are already chunked
from src.shared.config import get_path
from src.retrieval.text_splitters.chunker import TranscriptChunker, timestamp_to_seconds

# ==========================================================
'''
Transcript directory layout
data
|-- playlist1
|    |-- transcripts
|    |    |-- raw_transcript
|    |    |-- processed_transcript --> target folder for chunking
|    | metadata.json --> shared metadata file for the playlist
|-- playlist2
|    |-- transcripts
|        |-- raw_transcript
|        |-- processed_transcript --> target folder for chunking
|    | metadata.json --> shared metadata file for the playlist
'''
#=========================================================
# Need to check whether a playlist was already loaded to avoid duplicate ingestion
load_dotenv()
gptkey = os.getenv("myAPIKey")

# Paths
root_data_dir = f"{get_path('data_dir')}/"
transcript_dir = "processed_transcripts/"
metadata_dir = "metadata.json"
output_dir = f"{get_path('chunks_dir')}/"
# ==========================================================


def get_num_cpu() -> int:
    """Return available CPU count."""
    return multiprocessing.cpu_count()

def parse_transcript(file_path: str) -> tuple[str, list[dict], str]:
    """Read a processed transcript and reject malformed lines."""
    filename = os.path.splitext(os.path.basename(file_path))[0]
    full_text = ""
    position_map = []
    with open(file_path, "r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            line = line.strip()
            if not is_indexable_caption(line):
                continue
            match = CAPTION_LINE.fullmatch(line)
            if not match:
                raise ValueError(f"Malformed transcript line at {file_path}:{line_number}")
            start, end, text = match.groups()
            if timestamp_to_seconds(end) < timestamp_to_seconds(start):
                raise ValueError(f"End timestamp precedes start timestamp at {file_path}:{line_number}")
            pos = len(full_text)
            full_text += text + " "
            position_map.append({
                "start": start,
                "end": end,
                "text": text,
                "pos_start": pos,
                "pos_end": len(full_text),
            })

    return full_text.strip(), position_map, filename


def map_metadata(metadata_path: str, filename: str) -> tuple[Union[str, None], Union[str, None]]:
    """Read metadata JSON and map filename to title, url, and playlist name."""
    try:
        with open(metadata_path, "r", encoding="utf-8") as f:
            metadata_list = json.load(f)
        playlist_name = metadata_list["playlist_id"] # playlist ID
        metadata = metadata_list["videos"]
        title, url = next(
            ((item["title"], item["url"]) for item in metadata if item["video_id"] == filename),
            (None, None)
        )
    except Exception as e:
        print(f"Error reading metadata from {metadata_path}: {e}")
        return None, None, None
    return title, url, playlist_name


def load_transcript(file_path: str, metadata_path: str) -> dict:
    """Load one transcript file and attach metadata."""
    full_text, position_map, filename = parse_transcript(file_path)
    title, url, playlist_name = map_metadata(metadata_path, filename)
    return {
        "full_text": full_text,
        "position_map": position_map,
        "playlist" : playlist_name, 
        "filename": filename,
        "title": title,
        "url": url
    }


class BaseLoader:
    """Base class for loaders."""
    def __init__(self) -> None:
        self.num_processes = get_num_cpu()

    def __call__(self, files: List[str], **kwargs):
        raise NotImplementedError("Subclasses must implement __call__.")


class TranscriptLoader(BaseLoader):
    """Loader for .txt transcripts."""
    def __init__(self) -> None:
        super().__init__()

    def __call__(self, txt_files: List[str], metadata_path: str, workers: int = 2) -> List[dict]:
        data = []
        total_files = len(txt_files)
        
        # Load sequentially to avoid multiprocessing deadlock on Windows
        with tqdm(total=total_files, desc="Loading Transcripts", unit="file") as pbar:
            for path in txt_files:
                result = load_transcript(path, metadata_path)
                data.append(result)
                pbar.update(1)
                
        return data




class Loader:
    """Primary class: load and chunk transcripts."""
    def __init__(self, open_api_key: str, vector_db = None,split_kwargs: dict = None) -> None:
        self.transcript_loader = TranscriptLoader()
        self.chunker = TranscriptChunker(open_api_key=open_api_key)
        self.split_kwargs = split_kwargs or {}
        self.db = vector_db if vector_db is not None else VectorDB().db  # initialize vector DB to check already-chunked files

    def load(self, txt_files: Union[str, List[str]], metadata_path: str, workers: int = 1):
        if isinstance(txt_files, str):
            txt_files = [txt_files]
        docs = self.transcript_loader(txt_files, metadata_path=metadata_path, workers=workers)
        return docs
    
    def get_filename_already_chunks(self, chroma_db) -> set: # fetch filenames already chunked
        try:
            collection = chroma_db._collection

            results = collection.get(
                limit=1000000  # assumes fewer than 1M chunks
            )
            filenames = set()
            metadatas  = results.get("metadatas", [])
            filenames = {meta.get("filename") for meta in metadatas if meta and "filename" in meta}
            return filenames
        except Exception as e:
            print(f"Error fetching filenames from vector DB: {e}")
            return set()


    def load_dir(self, root_data_dir: str, transcript_dir: str, metadata_dir: str, output_dir: str, workers: int = 1, target_playlist: str = None):
        all_chunks = []
        try:
            filename_already_chunked = self.get_filename_already_chunks(chroma_db=self.db)
        except Exception as e:
            print(f"Unable to connect to vector DB: {e}")
            filename_already_chunked = set()

        if target_playlist:
            playlists = [target_playlist]
        else:
            playlists = [
                p for p in os.listdir(root_data_dir)
                if os.path.isdir(os.path.join(root_data_dir, p)) and p != "logs"
            ]

        for playlist_folder in tqdm(playlists, desc="Playlists", unit="playlist"):
            try:
                output_path = os.path.join(output_dir, playlist_folder)
                artifact = self.chunker.output_path(output_path)
                if artifact.is_file() and any(
                    "transcript_sha256" in chunk["metadata"]
                    for chunk in json.loads(artifact.read_text(encoding="utf-8"))
                ):
                    raise ValueError(
                        f"Artifact {artifact} is managed by the pipeline. "
                        "Run src.data_pipeline.data_loader.pipeline or set a different PUQ_CHUNKS_DIR to export chunks."
                    )
                playlist_path = os.path.join(root_data_dir, playlist_folder)
                os.makedirs(output_path, exist_ok=True)

                metadata_path = os.path.join(playlist_path, metadata_dir)
                transcript_path = os.path.join(playlist_path, transcript_dir)

                txt_list = glob.glob(os.path.join(transcript_path, "*.txt"))

                print(f"[{playlist_folder}] total transcripts: {len(txt_list)}")

                txt_files = [
                    f for f in txt_list
                    if os.path.basename(f).replace(".txt", "") not in filename_already_chunked
                ]
                print(f"[{playlist_folder}] to process: {len(txt_files)} file(s)")

                assert len(txt_files) > 0, "All transcripts have already been chunked"

                docs = self.load(txt_files, metadata_path, workers)

                # Chunk and save all docs for this playlist at once
                print(f"[{playlist_folder}] Chunking {len(docs)} documents...")
                out = self.chunker(docs, output_path)
                all_chunks.extend(out)

            except Exception as e:
                print(f"Error processing playlist {playlist_folder}: {e}")

        return all_chunks
        


if __name__ == "__main__":
    loader = Loader(open_api_key=gptkey)
    chunks = loader.load_dir(root_data_dir=root_data_dir, transcript_dir=transcript_dir, metadata_dir=metadata_dir, output_dir=output_dir, workers=2)
    print(f"Loaded and chunked {len(chunks)} transcripts.")
    
