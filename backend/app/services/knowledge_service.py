from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import Document, KnowledgeChunk, KnowledgeJob, VectorEmbedding
from app.services.pdf_service import chunk_pages, extract_pdf_text


def queue_knowledge(db: Session, document_id: int, requested_by: int) -> KnowledgeJob:
    document = db.get(Document, document_id)
    if document is None:
        raise ValueError("\ubb38\uc11c\ub97c \ucc3e\uc744 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")
    job = KnowledgeJob(document_id=document_id, requested_by=requested_by, status="PENDING")
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def execute_queued_knowledge(knowledge_job_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.get(KnowledgeJob, knowledge_job_id)
        if job is None or job.status != "PENDING":
            return
        document = db.get(Document, job.document_id)
        if document is None:
            job.status = "FAILED"
            job.error_message = "Document was not found."
            job.completed_at = datetime.now(UTC)
            db.commit()
            return

        job.status = "IN_PROGRESS"
        job.started_at = datetime.now(UTC)
        job.error_message = None
        job.chunk_count = 0
        job.embedding_count = 0
        db.commit()

        pages = extract_pdf_text(document.file_path)
        chunks_data = chunk_pages(
            pages,
            chunk_size=settings.knowledge_chunk_size,
            chunk_overlap=settings.knowledge_chunk_overlap,
        )
        for index, item in enumerate(chunks_data, start=1):
            chunk = KnowledgeChunk(
                knowledge_job_id=job.knowledge_job_id,
                document_id=document.document_id,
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
            job.chunk_count = index
            job.embedding_count = index
            if index % 10 == 0:
                db.commit()

        job.status = "COMPLETED"
        job.completed_at = datetime.now(UTC)
        db.commit()
    except Exception as exc:
        db.rollback()
        job = db.get(KnowledgeJob, knowledge_job_id)
        if job is not None:
            job.status = "FAILED"
            job.error_message = str(exc)
            job.completed_at = datetime.now(UTC)
            db.commit()
    finally:
        db.close()


def build_knowledge(db: Session, document_id: int, requested_by: int) -> KnowledgeJob:
    job = queue_knowledge(db, document_id, requested_by)
    execute_queued_knowledge(job.knowledge_job_id)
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
