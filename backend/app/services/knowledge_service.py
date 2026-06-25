from datetime import UTC, datetime
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import Document, KnowledgeChunk, KnowledgeJob, Project, ProjectKnowledgeCard, VectorEmbedding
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

        upsert_project_knowledge_card(db, document, job, chunks_data)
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

def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\x00", " ")).strip()


def _collect_relevant_lines(text: str, keywords: tuple[str, ...], limit: int = 8) -> list[str]:
    parts = re.split(r"(?:\n|[•▪○]\s*|(?<=다\.)\s+|(?<=요\.)\s+|(?<=함\.)\s+)", text)
    items: list[str] = []
    for part in parts:
        cleaned = _clean_text(part)
        if len(cleaned) < 12:
            continue
        if not any(keyword.lower() in cleaned.lower() for keyword in keywords):
            continue
        if cleaned not in items:
            items.append(cleaned[:500])
        if len(items) >= limit:
            break
    return items


def _infer_card_category(document: Document, text: str) -> str:
    source = f"{document.title} {document.original_file_name} {text[:4000]}".lower()
    if any(term in source for term in ("ai", "llm", "rag", "생성형", "인공지능")):
        return "AI Platform"
    if any(term in source for term in ("dw", "data warehouse", "데이터", "분석환경")):
        return "Data Platform"
    if any(term in source for term in ("보안", "개인정보", "망분리", "인증")):
        return "Security"
    if any(term in source for term in ("인프라", "서버", "스토리지", "네트워크", "클라우드")):
        return "Infrastructure"
    return "General"


def _infer_environment(text: str) -> str:
    source = text.lower()
    pairs = [
        ("Private Cloud", ("private cloud", "프라이빗", "폐쇄망", "온프레미스", "on-prem", "onprem")),
        ("Public Cloud", ("public cloud", "aws", "azure", "gcp", "클라우드 서비스")),
        ("Hybrid Cloud", ("hybrid", "하이브리드")),
        ("Kubernetes", ("kubernetes", "쿠버네티스", "k8s", "컨테이너")),
        ("GPU", ("gpu", "가속기")),
    ]
    found = [label for label, terms in pairs if any(term in source for term in terms)]
    return ", ".join(found[:3]) if found else "확인 필요"


def _business_type(document: Document, category: str) -> str:
    title = f"{document.title} {document.original_file_name}"
    if "제안" in title and document.document_type_code.upper() == "PROPOSAL":
        return f"{category} 제안 사례"
    if document.document_type_code.upper() == "RFP":
        return f"{category} RFP 사례"
    return f"{category} 참고 사례"


def _upsert_list(existing: ProjectKnowledgeCard, values: dict) -> None:
    for key, value in values.items():
        setattr(existing, key, value)


def upsert_project_knowledge_card(
    db: Session,
    document: Document,
    job: KnowledgeJob,
    chunks_data: list[dict],
) -> ProjectKnowledgeCard:
    """Create the project-level card used before raw chunk RAG."""
    full_text = "\n".join(item.get("chunk_text", "") for item in chunks_data)
    category = _infer_card_category(document, full_text)
    environment = _infer_environment(full_text)
    requirements = _collect_relevant_lines(
        full_text,
        ("요구사항", "필수", "기능", "성능", "보안", "운영", "구축", "도입", "지원"),
        limit=10,
    )
    strategies = _collect_relevant_lines(
        full_text,
        ("전략", "방안", "아키텍처", "구성", "솔루션", "적용", "운영관리", "체계"),
        limit=8,
    )
    differentiation = _collect_relevant_lines(
        full_text,
        ("차별", "특장점", "강점", "고도화", "자동화", "최적화", "관리체계"),
        limit=6,
    )
    risks = _collect_relevant_lines(
        full_text,
        ("리스크", "위험", "주의", "장애", "취약", "보안", "개인정보", "gpu", "ocr", "확장"),
        limit=8,
    )
    checkpoints = _collect_relevant_lines(
        full_text,
        ("확인", "검토", "필요", "제출", "증빙", "협의", "준수", "계획"),
        limit=8,
    )
    evidence = [
        {
            "document_id": document.document_id,
            "document_name": document.original_file_name or document.title,
            "chunk_no": item.get("chunk_no"),
            "page_no": item.get("page_no"),
        }
        for item in chunks_data[:10]
    ]
    summary_parts = [
        f"사업유형: {_business_type(document, category)}",
        f"구축환경: {environment}",
        "핵심 요구사항: " + (" / ".join(requirements[:3]) if requirements else "확인 필요"),
        "제안전략: " + (" / ".join(strategies[:3]) if strategies else "확인 필요"),
        "리스크: " + (" / ".join(risks[:3]) if risks else "확인 필요"),
    ]
    summary = "\n".join(summary_parts)
    search_text = _clean_text(
        "\n".join(
            [
                document.title,
                document.original_file_name,
                category,
                environment,
                summary,
                "\n".join(requirements + strategies + differentiation + risks + checkpoints),
            ]
        )
    )

    card = (
        db.query(ProjectKnowledgeCard)
        .filter(
            ProjectKnowledgeCard.project_id == document.project_id,
            ProjectKnowledgeCard.document_id == document.document_id,
        )
        .first()
    )
    values = {
        "project_id": document.project_id,
        "document_id": document.document_id,
        "knowledge_job_id": job.knowledge_job_id,
        "card_category": category,
        "business_type": _business_type(document, category),
        "environment": environment,
        "requirements_json": requirements,
        "strategies_json": strategies,
        "differentiation_json": differentiation,
        "risks_json": risks,
        "checkpoints_json": checkpoints,
        "evidence_json": evidence,
        "summary": summary,
        "search_text": search_text,
    }
    if card is None:
        card = ProjectKnowledgeCard(**values)
        db.add(card)
    else:
        _upsert_list(card, values)
    db.flush()
    return card


def search_project_knowledge_cards(
    db: Session,
    query_text: str,
    project_id: int | None = None,
    preferred_project_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    stmt = (
        select(ProjectKnowledgeCard, Document, Project)
        .join(Document, ProjectKnowledgeCard.document_id == Document.document_id)
        .join(Project, ProjectKnowledgeCard.project_id == Project.project_id)
    )
    if project_id:
        stmt = stmt.where(ProjectKnowledgeCard.project_id == project_id)

    terms = _query_terms(query_text)
    scored: list[dict] = []
    for card, document, project in db.execute(stmt).all():
        haystack = (card.search_text or card.summary or "").lower()
        score = sum(min(haystack.count(term), 4) for term in terms)
        if preferred_project_id and project.project_id == preferred_project_id:
            score += 2
        if score <= 0 and preferred_project_id and project.project_id != preferred_project_id:
            continue
        scored.append(
            {
                "knowledge_card_id": card.knowledge_card_id,
                "project_id": project.project_id,
                "project_name": project.project_name,
                "document_id": document.document_id,
                "document_name": document.original_file_name or document.title,
                "card_category": card.card_category,
                "business_type": card.business_type,
                "environment": card.environment,
                "requirements": card.requirements_json or [],
                "strategies": card.strategies_json or [],
                "differentiation": card.differentiation_json or [],
                "risks": card.risks_json or [],
                "checkpoints": card.checkpoints_json or [],
                "summary": card.summary,
                "similarity_score": float(score),
            }
        )
    scored.sort(key=lambda item: (-item["similarity_score"], item["project_id"], item["document_id"]))
    return scored[:limit]


def build_project_card_context(cards: list[dict], max_chars: int) -> str:
    blocks: list[str] = []
    used_chars = 0
    for card in cards:
        block = "\n".join(
            [
                f"[Project Knowledge Card: {card['project_name']} / {card['document_name']} / score {card['similarity_score']} ]",
                f"사업유형: {card.get('business_type') or '-'}",
                f"구축환경: {card.get('environment') or '-'}",
                "핵심 요구사항: " + ("; ".join(card.get("requirements") or []) or "-"),
                "과거 제안 전략: " + ("; ".join(card.get("strategies") or []) or "-"),
                "차별화 포인트: " + ("; ".join(card.get("differentiation") or []) or "-"),
                "리스크/주의사항: " + ("; ".join(card.get("risks") or []) or "-"),
                "추가 확인사항: " + ("; ".join(card.get("checkpoints") or []) or "-"),
            ]
        )
        if used_chars + len(block) > max_chars:
            break
        blocks.append(block)
        used_chars += len(block)
    return "\n\n".join(blocks)
