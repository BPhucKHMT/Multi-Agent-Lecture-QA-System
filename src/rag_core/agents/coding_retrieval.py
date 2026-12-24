import asyncio

from src.rag_core import resource_manager
from src.rag_core.utils import normalize_for_matching

_LECTURE_SIGNALS = (
    "bài giảng",
    "lecture",
    "theo slide",
    "according to the slides",
    "from the slides",
    "trích dẫn",
    "citation",
    "cite",
    "nguồn tham khảo",
    "nguồn bài giảng",
    "reference source",
    "machine learning",
    "deep learning",
    "trí tuệ nhân tạo",
    "artificial intelligence",
)

_SCORE_KEYS = ("score", "relevance_score", "rerank_score", "cross_encoder_score")
_MIN_RERANK_SCORE = -2.0

_NORMALIZED_LECTURE_SIGNALS = tuple(normalize_for_matching(signal) for signal in _LECTURE_SIGNALS)


def should_use_rag(query: str) -> bool:
    """Check whether the query signals a need for lecture/citation grounding."""
    if not isinstance(query, str):
        return False
    normalized_query = normalize_for_matching(query)
    if not normalized_query:
        return False
    padded_query = f" {normalized_query} "
    return any(f" {signal} " in padded_query for signal in _NORMALIZED_LECTURE_SIGNALS)


def _extract_score(doc):
    for key in _SCORE_KEYS:
        value = getattr(doc, key, None)
        if isinstance(value, (int, float)):
            return float(value)
    metadata = getattr(doc, "metadata", {}) or {}
    if isinstance(metadata, dict):
        for key in _SCORE_KEYS:
            value = metadata.get(key)
            if isinstance(value, (int, float)):
                return float(value)
    return None


async def retrieve_lecture_context(query: str, top_k: int = 3) -> tuple[str, list]:
    """
    Retrieve RAG context for coding requests.
    Returns (text_context, metadata_list).
    """
    try:
        retriever = await resource_manager.acquire_resource(resource_manager.get_hybrid_retriever)
        reranker = await resource_manager.acquire_resource(resource_manager.get_reranker)
        return await asyncio.to_thread(_retrieve_lecture_context, retriever, reranker, query, top_k)
    except Exception:
        return "", []


def _retrieve_lecture_context(retriever, reranker, query: str, top_k: int) -> tuple[str, list]:
    if hasattr(retriever, "invoke"):
        docs = retriever.invoke(query)
    else:
        docs = retriever.get_relevant_documents(query)
    if not docs:
        return "", []

    reranked_docs = reranker.rerank(docs, query, top_k=max(1, int(top_k)))
    if not reranked_docs:
        return "", []

    context_parts = []
    metadata_list = []
    for doc in reranked_docs:
        score = _extract_score(doc)
        if score is not None and score < _MIN_RERANK_SCORE:
            continue

        content = getattr(doc, "page_content", "")
        if isinstance(content, str) and content.strip():
            context_parts.append(content.strip())
            # Extract metadata needed by the frontend
            meta = getattr(doc, "metadata", {}) or {}
            metadata_list.append({
                "video_url": meta.get("video_url", ""),
                "title": meta.get("title", ""),
                "filename": meta.get("filename", ""),
                "start_timestamp": meta.get("start_timestamp", ""),
                "end_timestamp": meta.get("end_timestamp", ""),
                "confidence": "high"
            })

    if not context_parts:
        return "", []

    return "\n---\n".join(context_parts), metadata_list
