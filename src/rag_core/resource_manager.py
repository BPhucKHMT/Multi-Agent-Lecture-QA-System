"""Quản lý tài nguyên nặng dùng chung cho RAG."""

import asyncio
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from src.shared.metrics import RAG_PREWARM_READY

_LOCK = threading.RLock()
_INITIALIZATION_LOCK = threading.Lock()
_INITIALIZATION_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rag-init")
_initializations = {}

_vector_db = None
_vector_retriever = None
_documents = None
_bm25_retriever = None
_hybrid_retriever = None
# Reranker đa backend (OpenVINO / ONNX / TensorRT / PyTorch) dùng chung một singleton thread-safe.
_reranker = None
_rag_core = None

logger = logging.getLogger(__name__)


def _initialize(getter):
    try:
        return getter()
    finally:
        with _INITIALIZATION_LOCK:
            del _initializations[getter]


async def acquire_resource(getter):
    get_ready = _ready_resources.get(getter)
    if get_ready is not None:
        ready = get_ready()
        if ready is not None:
            return ready

    with _INITIALIZATION_LOCK:
        pending = _initializations.get(getter)
        if pending is None:
            pending = _INITIALIZATION_EXECUTOR.submit(_initialize, getter)
            _initializations[getter] = pending

    result = asyncio.wrap_future(pending)
    try:
        return await asyncio.shield(result)
    except asyncio.CancelledError:
        result.add_done_callback(lambda finished: finished.exception())
        raise


def _get_device() -> str:
    import os
    import torch

    device = os.getenv("RAG_DEVICE", "auto").strip().lower()
    if device == "cuda" and torch.cuda.is_available():
        return "cuda"
    if device == "cpu":
        return "cpu"
    return "cuda" if torch.cuda.is_available() else "cpu"


def _build_vector_db():
    from src.storage.vectorstore import VectorDB

    return VectorDB()


def _build_vector_retriever():
    return get_vector_db().get_retriever()


def _build_documents():
    return get_vector_db().get_documents()


def _build_bm25_retriever():
    from src.retrieval.keyword_search import BM25KeywordSearch

    docs = get_documents()
    logger.info("[prewarm] Building BM25 retriever with documents=%d", len(docs))
    return BM25KeywordSearch(docs).get_retriever()


def _build_hybrid_retriever():
    from src.retrieval.hybrid_search import HybridSearch

    return HybridSearch(get_vector_retriever(), get_bm25_retriever()).get_retriever()


def _build_reranker():
    from src.retrieval.reranking import load_reranker

    return load_reranker(device=_get_device())

def _build_rag_core():
    from src.generation.llm_model import get_llm, get_internal_llm
    from src.rag_core.offline_rag import Offline_RAG

    streaming_llm = get_llm()
    internal_llm = get_internal_llm()

    return Offline_RAG(
        streaming_llm,
        get_hybrid_retriever(),
        get_reranker(),
        llm_internal=internal_llm,
    )


def get_vector_db():
    global _vector_db
    if _vector_db is None:
        with _LOCK:
            if _vector_db is None:
                _vector_db = _build_vector_db()
    return _vector_db


def get_vector_retriever():
    global _vector_retriever
    if _vector_retriever is None:
        with _LOCK:
            if _vector_retriever is None:
                _vector_retriever = _build_vector_retriever()
    return _vector_retriever


def get_documents():
    global _documents
    if _documents is None:
        with _LOCK:
            if _documents is None:
                _documents = _build_documents()
    return _documents


def get_bm25_retriever():
    global _bm25_retriever
    if _bm25_retriever is None:
        with _LOCK:
            if _bm25_retriever is None:
                _bm25_retriever = _build_bm25_retriever()
    return _bm25_retriever


def get_hybrid_retriever():
    global _hybrid_retriever
    if _hybrid_retriever is None:
        with _LOCK:
            if _hybrid_retriever is None:
                _hybrid_retriever = _build_hybrid_retriever()
    return _hybrid_retriever


def get_reranker():
    global _reranker
    if _reranker is None:
        with _LOCK:
            if _reranker is None:
                _reranker = _build_reranker()
    return _reranker



def get_rag_core():
    global _rag_core
    if _rag_core is None:
        with _LOCK:
            if _rag_core is None:
                _rag_core = _build_rag_core()
    return _rag_core


_ready_resources = {
    get_vector_db: lambda: _vector_db,
    get_vector_retriever: lambda: _vector_retriever,
    get_documents: lambda: _documents,
    get_bm25_retriever: lambda: _bm25_retriever,
    get_hybrid_retriever: lambda: _hybrid_retriever,
    get_reranker: lambda: _reranker,
    get_rag_core: lambda: _rag_core,
}


def prewarm_all_resources(should_stop: Callable[[], bool] = lambda: False):
    try:
        with _LOCK:
            if should_stop():
                return
            RAG_PREWARM_READY.set(0)
            logger.info("[prewarm] Step 1/2: build RAG core")
            get_rag_core()
        if should_stop():
            return
        logger.info("[prewarm] Step 2/2: run vector retrieval & reranking")
        retriever = get_vector_retriever()
        if should_stop():
            return
        retriever.invoke("khởi động hệ thống")
        if should_stop():
            return
        reranker = get_reranker()
        if should_stop():
            return
        reranker.score_pairs(
            "khởi động hệ thống",
            ["Tài liệu khởi động cho bộ tái xếp hạng."],
        )
        RAG_PREWARM_READY.set(1)
        logger.info("[prewarm] All resources initialized")
    except Exception:
        RAG_PREWARM_READY.set(0)
        raise
