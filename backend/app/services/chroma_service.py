from __future__ import annotations

from typing import Any

from app.config import settings
from app.models import Document, KnowledgeChunk


class ChromaUnavailableError(RuntimeError):
    pass


_chroma_collection: Any | None = None
_chroma_disabled_reason: str | None = None


def _metadata_value(value: Any) -> str | int | float | bool:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _build_where(document_id: int | None = None, project_id: int | None = None) -> dict | None:
    filters: list[dict] = []
    if document_id is not None:
        filters.append({"document_id": int(document_id)})
    if project_id is not None:
        filters.append({"project_id": int(project_id)})
    if not filters:
        return None
    if len(filters) == 1:
        return filters[0]
    return {"$and": filters}


def _get_collection():
    global _chroma_collection, _chroma_disabled_reason
    if not settings.chroma_enabled:
        raise ChromaUnavailableError("Chroma is disabled by configuration.")
    if _chroma_disabled_reason:
        raise ChromaUnavailableError(_chroma_disabled_reason)
    if _chroma_collection is not None:
        return _chroma_collection

    try:
        import chromadb

        if settings.chroma_mode.lower() == "local":
            client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
        else:
            client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
            client.heartbeat()
        _chroma_collection = client.get_or_create_collection(
            name=settings.chroma_collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        return _chroma_collection
    except Exception as exc:  # Chroma imports many optional exception types across versions.
        _chroma_disabled_reason = str(exc)
        raise ChromaUnavailableError(str(exc)) from exc


def upsert_chunk_embedding(chunk: KnowledgeChunk, document: Document | None, embedding: list[float]) -> bool:
    collection = _get_collection()
    project_id = document.project_id if document is not None else None
    document_name = ""
    if document is not None:
        document_name = document.original_file_name or document.title or ""
    metadata = {
        "chunk_id": int(chunk.chunk_id),
        "document_id": int(chunk.document_id),
        "project_id": _metadata_value(project_id),
        "document_name": _metadata_value(document_name),
        "chunk_no": _metadata_value(chunk.chunk_no),
        "page_no": _metadata_value(chunk.page_no),
        "section_title": _metadata_value(chunk.section_title),
    }
    collection.upsert(
        ids=[str(chunk.chunk_id)],
        embeddings=[embedding],
        documents=[chunk.chunk_text],
        metadatas=[metadata],
    )
    return True


def query_chunk_embeddings(
    query_embedding: list[float],
    document_id: int | None = None,
    project_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    collection = _get_collection()
    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=max(limit, 1),
        where=_build_where(document_id=document_id, project_id=project_id),
        include=["documents", "metadatas", "distances"],
    )
    ids = (result.get("ids") or [[]])[0]
    documents = (result.get("documents") or [[]])[0]
    metadatas = (result.get("metadatas") or [[]])[0]
    distances = (result.get("distances") or [[]])[0]
    matches: list[dict] = []
    for index, chunk_id in enumerate(ids):
        metadata = metadatas[index] if index < len(metadatas) and metadatas[index] else {}
        distance = distances[index] if index < len(distances) else None
        similarity = 1.0 - float(distance) if distance is not None else 0.0
        matches.append(
            {
                "chunk_id": int(metadata.get("chunk_id") or chunk_id),
                "document_id": int(metadata.get("document_id") or 0),
                "project_id": int(metadata.get("project_id") or 0),
                "project_name": "",
                "document_name": str(metadata.get("document_name") or ""),
                "chunk_no": int(metadata.get("chunk_no") or 0),
                "page_no": int(metadata.get("page_no") or 0),
                "chunk_text": (documents[index] if index < len(documents) else "")[:1200],
                "similarity_score": similarity,
                "score_source": "chroma",
            }
        )
    return matches