from datetime import UTC, datetime
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import Document, KnowledgeChunk, KnowledgeJob, Project, VectorEmbedding
from app.services.pdf_service import chunk_pages, extract_pdf_text


def queue_knowledge(db: Session, document_id: int, requested_by: int) -> KnowledgeJob:
    document = db.get(Document, document_id)
    if document is None:
        raise ValueError("Document was not found.")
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
            job.error_message = str(exc).replace("\x00", "")
            job.completed_at = datetime.now(UTC)
            db.commit()
    finally:
        db.close()


def build_knowledge(db: Session, document_id: int, requested_by: int) -> KnowledgeJob:
    job = queue_knowledge(db, document_id, requested_by)
    execute_queued_knowledge(job.knowledge_job_id)
    db.refresh(job)
    return job


def _query_terms(query_text: str) -> list[str]:
    terms = re.findall(r"[0-9A-Za-z\uac00-\ud7a3]{2,}", query_text.lower())
    ignored = {"the", "and", "for", "with", "from", "this", "that", "document", "analysis"}
    return list(dict.fromkeys(term for term in terms if term not in ignored))[:80]


def search_knowledge(
    db: Session,
    query_text: str,
    document_id: int | None = None,
    project_id: int | None = None,
    preferred_project_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    """Search completed knowledge, including relevant cross-project references."""
    stmt = (
        select(KnowledgeChunk, Document, Project)
        .join(KnowledgeJob, KnowledgeChunk.knowledge_job_id == KnowledgeJob.knowledge_job_id)
        .join(Document, KnowledgeChunk.document_id == Document.document_id)
        .join(Project, Document.project_id == Project.project_id)
        .where(KnowledgeJob.status == "COMPLETED")
    )
    if document_id:
        stmt = stmt.where(KnowledgeChunk.document_id == document_id)
    if project_id:
        stmt = stmt.where(Document.project_id == project_id)

    terms = _query_terms(query_text)
    scored: list[dict] = []
    for chunk, document, project in db.execute(stmt).all():
        chunk_lower = chunk.chunk_text.lower()
        score = sum(min(chunk_lower.count(term), 3) for term in terms)
        if preferred_project_id and project.project_id != preferred_project_id and score == 0:
            continue
        if preferred_project_id and project.project_id == preferred_project_id:
            score += 1
        scored.append(
            {
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "project_id": project.project_id,
                "project_name": project.project_name,
                "document_name": document.original_file_name or document.title,
                "chunk_no": chunk.chunk_no,
                "page_no": chunk.page_no,
                "chunk_text": chunk.chunk_text[:1200],
                "similarity_score": float(score),
            }
        )
    scored.sort(key=lambda item: (-item["similarity_score"], item["document_id"], item["chunk_no"]))
    return scored[:limit]