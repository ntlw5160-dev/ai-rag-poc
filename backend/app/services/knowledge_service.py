from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Document, KnowledgeChunk, KnowledgeJob, VectorEmbedding
from app.services.pdf_service import chunk_pages, extract_pdf_text


def build_knowledge(db: Session, document_id: int, requested_by: int) -> KnowledgeJob:
    document = db.get(Document, document_id)
    if document is None:
        raise ValueError("문서를 찾을 수 없습니다.")

    job = KnowledgeJob(
        document_id=document_id,
        requested_by=requested_by,
        status="IN_PROGRESS",
        started_at=datetime.now(UTC),
    )
    db.add(job)
    db.flush()

    try:
        pages = extract_pdf_text(document.file_path)
        chunks_data = chunk_pages(
            pages,
            chunk_size=settings.knowledge_chunk_size,
            chunk_overlap=settings.knowledge_chunk_overlap,
        )
        for item in chunks_data:
            chunk = KnowledgeChunk(
                knowledge_job_id=job.knowledge_job_id,
                document_id=document_id,
                chunk_no=item["chunk_no"],
                page_no=item["page_no"],
                section_title=item["section_title"],
                chunk_text=item["chunk_text"],
            )
            db.add(chunk)
            db.flush()
            db.add(
                VectorEmbedding(
                    chunk_id=chunk.chunk_id,
                    vector_id=f"mock-{chunk.chunk_id}",
                    embedding_model="mock-embedding",
                    vector_store_name="chroma",
                )
            )

        job.chunk_count = len(chunks_data)
        job.embedding_count = len(chunks_data)
        job.status = "COMPLETED"
        job.completed_at = datetime.now(UTC)
    except Exception as exc:
        job.status = "FAILED"
        job.error_message = str(exc)
        job.completed_at = datetime.now(UTC)

    db.commit()
    db.refresh(job)
    return job


def search_knowledge(db: Session, query_text: str, document_id: int | None = None, limit: int = 5) -> list[dict]:
    stmt = select(KnowledgeChunk).join(KnowledgeJob).where(KnowledgeJob.status == "COMPLETED")
    if document_id:
        stmt = stmt.where(KnowledgeChunk.document_id == document_id)
    chunks = db.scalars(stmt.limit(50)).all()
    query_lower = query_text.lower()
    scored = []
    for chunk in chunks:
        score = 1.0 if query_lower in chunk.chunk_text.lower() else 0.3
        scored.append(
            {
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "chunk_no": chunk.chunk_no,
                "page_no": chunk.page_no,
                "chunk_text": chunk.chunk_text[:500],
                "similarity_score": score,
            }
        )
    scored.sort(key=lambda x: x["similarity_score"], reverse=True)
    return scored[:limit]
