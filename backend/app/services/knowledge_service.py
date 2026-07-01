from datetime import UTC, datetime
import math
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import (
    DifferentiationPattern,
    Document,
    KnowledgeChunk,
    KnowledgeJob,
    Project,
    ProjectKnowledgeCard,
    ProposalResponse,
    RiskPattern,
    StrategyPattern,
    VectorEmbedding,
)
from app.services.chroma_service import (
    ChromaUnavailableError,
    query_chunk_embeddings,
    upsert_chunk_embedding as upsert_chroma_chunk_embedding,
)
from app.services.ollama_service import OllamaError, embed_with_ollama
from app.services.document_text_service import extract_document_text
from app.services.pdf_service import chunk_pages


KOREAN_CHECK_NEEDED = "\ud655\uc778 \ud544\uc694"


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

        pages = extract_document_text(
            document.file_path,
            original_file_name=document.original_file_name,
            mime_type=document.mime_type,
        )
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
                chunk_text=item["chunk_text"].replace("\x00", " "),
            )
            db.add(chunk)
            db.flush()
            if _upsert_chunk_embedding(db, chunk):
                job.embedding_count += 1
            job.chunk_count = index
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



def _embed_text_for_storage(text: str) -> list[float] | None:
    cleaned = _clean_text(text)
    if not cleaned:
        return None
    try:
        return embed_with_ollama([cleaned[: settings.knowledge_chunk_size * 2]])[0]
    except OllamaError:
        # Keep knowledge builds usable even if the embedding model is temporarily unavailable.
        return None


def _upsert_chunk_embedding(db: Session, chunk: KnowledgeChunk) -> bool:
    embedding_vector = _embed_text_for_storage(chunk.chunk_text)
    if embedding_vector is None:
        return False

    document = db.get(Document, chunk.document_id)
    vector_store_name = "postgres-jsonb"
    try:
        if upsert_chroma_chunk_embedding(chunk, document, embedding_vector):
            vector_store_name = "chroma"
    except ChromaUnavailableError:
        vector_store_name = "postgres-jsonb"

    existing = db.query(VectorEmbedding).filter(VectorEmbedding.chunk_id == chunk.chunk_id).first()
    model_key = settings.ollama_embedding_model.replace(":", "-")
    vector_id = f"ollama-{model_key}-{chunk.chunk_id}"
    if existing is None:
        db.add(
            VectorEmbedding(
                chunk_id=chunk.chunk_id,
                vector_id=vector_id,
                embedding_model=settings.ollama_embedding_model,
                vector_store_name=vector_store_name,
                embedding_json=embedding_vector,
            )
        )
    else:
        existing.vector_id = vector_id
        existing.embedding_model = settings.ollama_embedding_model
        existing.vector_store_name = vector_store_name
        existing.embedding_json = embedding_vector
    return True


def _cosine_similarity(left: list[float] | None, right: list[float] | None) -> float | None:
    if not left or not right or len(left) != len(right):
        return None
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return None
    return dot / (left_norm * right_norm)


def _embed_query(text: str) -> list[float] | None:
    cleaned = _clean_text(text)
    if not cleaned:
        return None
    try:
        return embed_with_ollama([cleaned[:4000]])[0]
    except OllamaError:
        return None


def _enrich_chroma_matches(
    db: Session,
    matches: list[dict],
    preferred_project_id: int | None,
    limit: int,
) -> list[dict]:
    enriched: list[dict] = []
    for item in matches:
        document = db.get(Document, item.get("document_id")) if item.get("document_id") else None
        project = db.get(Project, document.project_id) if document is not None else None
        if document is not None:
            item["document_name"] = document.original_file_name or document.title
            item["project_id"] = document.project_id
        if project is not None:
            item["project_name"] = project.project_name
        if preferred_project_id and item.get("project_id") == preferred_project_id:
            item["similarity_score"] = float(item.get("similarity_score") or 0) + 0.05
        enriched.append(item)
    enriched.sort(key=lambda row: (-float(row.get("similarity_score") or 0), row.get("document_id") or 0, row.get("chunk_no") or 0))
    return enriched[:limit]

def search_knowledge(
    db: Session,
    query_text: str,
    document_id: int | None = None,
    project_id: int | None = None,
    preferred_project_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    stmt = (
        select(KnowledgeChunk, Document, Project, VectorEmbedding)
        .join(KnowledgeJob, KnowledgeChunk.knowledge_job_id == KnowledgeJob.knowledge_job_id)
        .join(Document, KnowledgeChunk.document_id == Document.document_id)
        .join(Project, Document.project_id == Project.project_id)
        .outerjoin(VectorEmbedding, VectorEmbedding.chunk_id == KnowledgeChunk.chunk_id)
        .where(KnowledgeJob.status == "COMPLETED")
    )
    if document_id:
        stmt = stmt.where(KnowledgeChunk.document_id == document_id)
    if project_id:
        stmt = stmt.where(Document.project_id == project_id)

    terms = _query_terms(query_text)
    query_embedding = _embed_query(query_text)
    if query_embedding is not None:
        try:
            chroma_matches = query_chunk_embeddings(
                query_embedding,
                document_id=document_id,
                project_id=project_id,
                limit=max(limit * 5, limit),
            )
            if chroma_matches:
                return _enrich_chroma_matches(db, chroma_matches, preferred_project_id, limit)
        except ChromaUnavailableError:
            pass

    scored: list[dict] = []
    for chunk, document, project, embedding in db.execute(stmt).all():
        chunk_lower = chunk.chunk_text.lower()
        keyword_score = sum(min(chunk_lower.count(term), 3) for term in terms)
        vector_score = _cosine_similarity(
            query_embedding,
            embedding.embedding_json if embedding is not None else None,
        )
        if vector_score is not None:
            score = vector_score + (keyword_score * 0.01)
            score_source = "embedding"
            if preferred_project_id and project.project_id == preferred_project_id:
                score += 0.05
        else:
            score = float(keyword_score)
            score_source = "keyword"
            if preferred_project_id and project.project_id == preferred_project_id:
                score += 1.0

        if preferred_project_id and project.project_id != preferred_project_id and score <= 0:
            continue
        if score <= 0 and not document_id and not project_id:
            continue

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
                "score_source": score_source,
            }
        )
    scored.sort(key=lambda item: (-item["similarity_score"], item["document_id"], item["chunk_no"]))
    return scored[:limit]


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\x00", " ")).strip()


def _collect_relevant_lines(text: str, keywords: tuple[str, ...], limit: int = 8) -> list[str]:
    parts = re.split(r"(?:\n|(?<=[.!?])\s+|(?<=[\ub2e4\uc694\ud568\uc784])\s+)", text)
    items: list[str] = []
    for part in parts:
        cleaned = _clean_text(part)
        if len(cleaned) < 12:
            continue
        lowered = cleaned.lower()
        if not any(keyword.lower() in lowered for keyword in keywords):
            continue
        if cleaned not in items:
            items.append(cleaned[:500])
        if len(items) >= limit:
            break
    return items


def _infer_card_category(document: Document, text: str) -> str:
    source = f"{document.title} {document.original_file_name} {text[:4000]}".lower()
    if any(term in source for term in ("ai", "llm", "rag", "\uc0dd\uc131\ud615", "\uc778\uacf5\uc9c0\ub2a5")):
        return "AI Platform"
    if any(term in source for term in ("dw", "data warehouse", "\ub370\uc774\ud130", "\ubd84\uc11d\ud658\uacbd")):
        return "Data Platform"
    if any(term in source for term in ("\ubcf4\uc548", "\uac1c\uc778\uc815\ubcf4", "\ub9dd\ubd84\ub9ac", "\uc778\uc99d")):
        return "Security"
    if any(term in source for term in ("\uc778\ud504\ub77c", "\uc11c\ubc84", "\uc2a4\ud1a0\ub9ac\uc9c0", "\ub124\ud2b8\uc6cc\ud06c", "cloud")):
        return "Infrastructure"
    return "General"


def _infer_environment(text: str) -> str:
    source = text.lower()
    pairs = [
        ("Private Cloud", ("private cloud", "on-prem", "onprem", "\ud504\ub77c\uc774\ube57", "\uc0ac\uc124\ud074\ub77c\uc6b0\ub4dc")),
        ("Public Cloud", ("public cloud", "aws", "azure", "gcp", "\uacf5\uc6a9\ud074\ub77c\uc6b0\ub4dc")),
        ("Hybrid Cloud", ("hybrid", "\ud558\uc774\ube0c\ub9ac\ub4dc")),
        ("Kubernetes", ("kubernetes", "k8s", "\ucfe0\ubc84\ub124\ud2f0\uc2a4", "\ucee8\ud14c\uc774\ub108")),
        ("GPU", ("gpu", "\uac00\uc18d\uae30")),
    ]
    found = [label for label, terms in pairs if any(term in source for term in terms)]
    return ", ".join(found[:3]) if found else KOREAN_CHECK_NEEDED


def _business_type(document: Document, category: str) -> str:
    doc_type = document.document_type_code.upper()
    if doc_type == "PROPOSAL":
        return f"{category} proposal experience"
    if doc_type == "RFP":
        return f"{category} RFP requirement source"
    return f"{category} reference source"


def _upsert_list(existing: ProjectKnowledgeCard, values: dict) -> None:
    for key, value in values.items():
        setattr(existing, key, value)


def upsert_project_knowledge_card(
    db: Session,
    document: Document,
    job: KnowledgeJob,
    chunks_data: list[dict],
) -> ProjectKnowledgeCard:
    full_text = "\n".join(item.get("chunk_text", "") for item in chunks_data)
    category = _infer_card_category(document, full_text)
    environment = _infer_environment(full_text)
    requirements = _collect_relevant_lines(
        full_text,
        ("\uc694\uad6c\uc0ac\ud56d", "\ud544\uc218", "\uae30\ub2a5", "\uc131\ub2a5", "\ubcf4\uc548", "\uc6b4\uc601", "\uad6c\ucd95", "\ub3c4\uc785"),
        limit=12,
    )
    strategies = _collect_relevant_lines(
        full_text,
        ("\uc804\ub7b5", "\ubc29\uc548", "\uc544\ud0a4\ud14d\ucc98", "\uad6c\uc131", "\uc801\uc6a9", "\uc6b4\uc601\uad00\ub9ac", "\uccb4\uacc4", "strategy", "proposal"),
        limit=10,
    )
    differentiation = _collect_relevant_lines(
        full_text,
        ("\ucc28\ubcc4", "\ud2b9\uc7a5\uc810", "\uac15\uc810", "\uace0\ub3c4\ud654", "\uc790\ub3d9\ud654", "\ucd5c\uc801\ud654", "differentiation"),
        limit=8,
    )
    risks = _collect_relevant_lines(
        full_text,
        ("\ub9ac\uc2a4\ud06c", "\uc704\ud5d8", "\uc8fc\uc758", "\uc57d\ud560", "\ucde8\uc57d", "\ubcf4\uc548", "gpu", "ocr", "risk"),
        limit=10,
    )
    checkpoints = _collect_relevant_lines(
        full_text,
        ("\ud655\uc778", "\uac80\ud1a0", "\ud544\uc694", "\uc81c\ucd9c", "\uc99d\ube59", "\ud569\uc758", "\uc900\ube44", "\uacc4\ud68d"),
        limit=10,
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
        f"business_type: {_business_type(document, category)}",
        f"environment: {environment}",
        "requirements: " + (" / ".join(requirements[:3]) if requirements else KOREAN_CHECK_NEEDED),
        "proposal_strategies: " + (" / ".join(strategies[:3]) if strategies else KOREAN_CHECK_NEEDED),
        "risks: " + (" / ".join(risks[:3]) if risks else KOREAN_CHECK_NEEDED),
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
    upsert_project_experience_assets(
        db,
        document,
        job,
        card,
        chunks_data,
        requirements=requirements,
        strategies=strategies,
        differentiation=differentiation,
        risks=risks,
        checkpoints=checkpoints,
    )
    return card


def _as_pattern_name(text: str, fallback: str) -> str:
    cleaned = _clean_text(text)
    return (cleaned[:120] or fallback).rstrip(" .,:;-")


def _source_anchor(item: dict) -> str | None:
    page_no = item.get("page_no")
    chunk_no = item.get("chunk_no")
    if page_no:
        return f"PDF p.{page_no} / chunk {chunk_no}"
    if chunk_no:
        return f"chunk {chunk_no}"
    return None


def _find_source_item(chunks_data: list[dict], text: str) -> dict:
    needle = _clean_text(text)[:80]
    if needle:
        for item in chunks_data:
            if needle in _clean_text(item.get("chunk_text", "")):
                return item
    return chunks_data[0] if chunks_data else {}


def _candidate_response_lines(chunks_data: list[dict], limit: int = 30) -> list[tuple[str, dict]]:
    keywords = (
        "\uc81c\uc548", "\uad6c\ud604", "\uad6c\ucd95", "\ubc29\uc548", "\uc804\ub7b5", "\uc544\ud0a4\ud14d\ucc98",
        "\uc6b4\uc601", "\uc9c0\uc6d0", "\ud488\uc9c8", "\ubcf4\uc548", "\uc218\ud589", "\uc804\ubb38\uc778\ub825",
        "proposal", "strategy", "architecture", "implementation", "operation", "support", "security",
    )
    selected: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for item in chunks_data:
        text = item.get("chunk_text", "")
        for part in re.split(r"(?:\n|(?<=[.!?])\s+|(?<=[\ub2e4\uc694\ud568\uc784])\s+)", text):
            line = _clean_text(part)
            if len(line) < 30 or len(line) > 900:
                continue
            lowered = line.lower()
            if not any(keyword.lower() in lowered for keyword in keywords):
                continue
            key = line[:160]
            if key in seen:
                continue
            selected.append((line, item))
            seen.add(key)
            if len(selected) >= limit:
                return selected
    return selected


def upsert_project_experience_assets(
    db: Session,
    document: Document,
    job: KnowledgeJob,
    card: ProjectKnowledgeCard,
    chunks_data: list[dict],
    *,
    requirements: list[str],
    strategies: list[str],
    differentiation: list[str],
    risks: list[str],
    checkpoints: list[str],
) -> None:
    db.query(StrategyPattern).filter(
        StrategyPattern.project_id == document.project_id,
        StrategyPattern.source_document_id == document.document_id,
    ).delete(synchronize_session=False)
    db.query(RiskPattern).filter(
        RiskPattern.project_id == document.project_id,
        RiskPattern.source_document_id == document.document_id,
    ).delete(synchronize_session=False)
    db.query(DifferentiationPattern).filter(
        DifferentiationPattern.project_id == document.project_id,
        DifferentiationPattern.source_document_id == document.document_id,
    ).delete(synchronize_session=False)

    for index, text in enumerate(strategies[:20], start=1):
        item = _find_source_item(chunks_data, text)
        db.add(
            StrategyPattern(
                project_id=document.project_id,
                knowledge_card_id=card.knowledge_card_id,
                pattern_name=_as_pattern_name(text, f"Strategy {index}"),
                pattern_category=card.card_category,
                pattern_text=text,
                source_document_id=document.document_id,
                source_anchor=_source_anchor(item),
                quality_status="DRAFT",
            )
        )

    for index, text in enumerate(risks[:20], start=1):
        item = _find_source_item(chunks_data, text)
        db.add(
            RiskPattern(
                project_id=document.project_id,
                knowledge_card_id=card.knowledge_card_id,
                risk_name=_as_pattern_name(text, f"Risk {index}"),
                risk_category=card.card_category,
                risk_text=text,
                mitigation_text="Check proposal response and customer constraints before reuse.",
                source_document_id=document.document_id,
                source_anchor=_source_anchor(item),
                quality_status="DRAFT",
            )
        )

    for index, text in enumerate(differentiation[:20], start=1):
        item = _find_source_item(chunks_data, text)
        db.add(
            DifferentiationPattern(
                project_id=document.project_id,
                knowledge_card_id=card.knowledge_card_id,
                differentiation_name=_as_pattern_name(text, f"Differentiation {index}"),
                differentiation_category=card.card_category,
                differentiation_text=text,
                source_document_id=document.document_id,
                source_anchor=_source_anchor(item),
                quality_status="DRAFT",
            )
        )

    if document.document_type_code.upper() == "PROPOSAL":
        db.query(ProposalResponse).filter(
            ProposalResponse.project_id == document.project_id,
            ProposalResponse.document_id == document.document_id,
        ).delete(synchronize_session=False)
        for index, (line, item) in enumerate(_candidate_response_lines(chunks_data), start=1):
            db.add(
                ProposalResponse(
                    project_id=document.project_id,
                    document_id=document.document_id,
                    knowledge_job_id=job.knowledge_job_id,
                    response_code=f"AUTO-{index:03d}",
                    response_category=card.card_category,
                    response_title=_as_pattern_name(line, f"Proposal response {index}"),
                    response_text=line,
                    source_page_start=item.get("page_no"),
                    source_page_end=item.get("page_no"),
                    source_anchor=_source_anchor(item),
                    evidence_json=[
                        {
                            "document_id": document.document_id,
                            "document_name": document.original_file_name or document.title,
                            "chunk_no": item.get("chunk_no"),
                            "page_no": item.get("page_no"),
                        }
                    ],
                )
            )
    db.flush()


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
                f"Business type: {card.get('business_type') or '-'}",
                f"Environment: {card.get('environment') or '-'}",
                "Requirements: " + ("; ".join(card.get("requirements") or []) or "-"),
                "Proposal strategies: " + ("; ".join(card.get("strategies") or []) or "-"),
                "Differentiation points: " + ("; ".join(card.get("differentiation") or []) or "-"),
                "Risks and cautions: " + ("; ".join(card.get("risks") or []) or "-"),
                "Checkpoints: " + ("; ".join(card.get("checkpoints") or []) or "-"),
            ]
        )
        if used_chars + len(block) > max_chars:
            break
        blocks.append(block)
        used_chars += len(block)
    return "\n\n".join(blocks)


def _score_text(text: str, terms: list[str]) -> float:
    lowered = text.lower()
    return float(sum(min(lowered.count(term), 4) for term in terms))


def build_project_experience_context(
    db: Session,
    query_text: str,
    project_id: int | None = None,
    preferred_project_id: int | None = None,
    max_chars: int = 3000,
) -> str:
    """Build reusable proposal-experience context for a new RFP analysis."""
    terms = _query_terms(query_text)
    sections: list[tuple[float, str]] = []

    response_stmt = (
        select(ProposalResponse, Document, Project)
        .join(Document, ProposalResponse.document_id == Document.document_id)
        .join(Project, ProposalResponse.project_id == Project.project_id)
    )
    strategy_stmt = select(StrategyPattern, Project).join(Project, StrategyPattern.project_id == Project.project_id)
    risk_stmt = select(RiskPattern, Project).join(Project, RiskPattern.project_id == Project.project_id)
    diff_stmt = select(DifferentiationPattern, Project).join(Project, DifferentiationPattern.project_id == Project.project_id)

    if project_id:
        response_stmt = response_stmt.where(ProposalResponse.project_id == project_id)
        strategy_stmt = strategy_stmt.where(StrategyPattern.project_id == project_id)
        risk_stmt = risk_stmt.where(RiskPattern.project_id == project_id)
        diff_stmt = diff_stmt.where(DifferentiationPattern.project_id == project_id)

    for response, document, project in db.execute(response_stmt).all():
        text = f"{response.response_title}\n{response.response_text}"
        score = _score_text(text, terms)
        if preferred_project_id and project.project_id == preferred_project_id:
            score += 2
        if score <= 0 and preferred_project_id and project.project_id != preferred_project_id:
            continue
        block = (
            f"[Past proposal response: {project.project_name} / {document.original_file_name or document.title}]\n"
            f"Category: {response.response_category or '-'}\n"
            f"Evidence: {response.source_anchor or '-'}\n"
            f"Response: {response.response_text}"
        )
        sections.append((score, block))

    for pattern, project in db.execute(strategy_stmt).all():
        text = f"{pattern.pattern_name}\n{pattern.pattern_text}"
        score = _score_text(text, terms)
        if preferred_project_id and project.project_id == preferred_project_id:
            score += 2
        if score <= 0 and preferred_project_id and project.project_id != preferred_project_id:
            continue
        sections.append(
            (
                score,
                f"[Strategy pattern: {project.project_name}]\nCategory: {pattern.pattern_category or '-'}\nStrategy: {pattern.pattern_text}",
            )
        )

    for pattern, project in db.execute(risk_stmt).all():
        text = f"{pattern.risk_name}\n{pattern.risk_text}\n{pattern.mitigation_text or ''}"
        score = _score_text(text, terms)
        if preferred_project_id and project.project_id == preferred_project_id:
            score += 2
        if score <= 0 and preferred_project_id and project.project_id != preferred_project_id:
            continue
        sections.append(
            (
                score,
                f"[Risk pattern: {project.project_name}]\nCategory: {pattern.risk_category or '-'}\nRisk: {pattern.risk_text}\nMitigation: {pattern.mitigation_text or '-'}",
            )
        )

    for pattern, project in db.execute(diff_stmt).all():
        text = f"{pattern.differentiation_name}\n{pattern.differentiation_text}"
        score = _score_text(text, terms)
        if preferred_project_id and project.project_id == preferred_project_id:
            score += 2
        if score <= 0 and preferred_project_id and project.project_id != preferred_project_id:
            continue
        sections.append(
            (
                score,
                f"[Differentiation pattern: {project.project_name}]\nCategory: {pattern.differentiation_category or '-'}\nPoint: {pattern.differentiation_text}",
            )
        )

    sections.sort(key=lambda item: -item[0])
    blocks: list[str] = []
    used_chars = 0
    for _, block in sections:
        if used_chars + len(block) > max_chars:
            continue
        blocks.append(block)
        used_chars += len(block)
        if len(blocks) >= 12:
            break
    return "\n\n".join(blocks)


def list_project_experience_assets(db: Session, project_id: int) -> dict:
    responses = (
        db.query(ProposalResponse)
        .filter(ProposalResponse.project_id == project_id)
        .order_by(ProposalResponse.proposal_response_id.desc())
        .all()
    )
    strategies = (
        db.query(StrategyPattern)
        .filter(StrategyPattern.project_id == project_id)
        .order_by(StrategyPattern.strategy_pattern_id.desc())
        .all()
    )
    risks = (
        db.query(RiskPattern)
        .filter(RiskPattern.project_id == project_id)
        .order_by(RiskPattern.risk_pattern_id.desc())
        .all()
    )
    differentiations = (
        db.query(DifferentiationPattern)
        .filter(DifferentiationPattern.project_id == project_id)
        .order_by(DifferentiationPattern.differentiation_pattern_id.desc())
        .all()
    )
    cards = (
        db.query(ProjectKnowledgeCard)
        .filter(ProjectKnowledgeCard.project_id == project_id)
        .order_by(ProjectKnowledgeCard.knowledge_card_id.desc())
        .all()
    )
    return {
        "project_id": project_id,
        "knowledge_cards": [
            {
                "knowledge_card_id": item.knowledge_card_id,
                "document_id": item.document_id,
                "business_type": item.business_type,
                "environment": item.environment,
                "summary": item.summary,
                "requirements": item.requirements_json or [],
                "strategies": item.strategies_json or [],
                "differentiation": item.differentiation_json or [],
                "risks": item.risks_json or [],
                "checkpoints": item.checkpoints_json or [],
            }
            for item in cards
        ],
        "proposal_responses": [
            {
                "proposal_response_id": item.proposal_response_id,
                "document_id": item.document_id,
                "response_code": item.response_code,
                "response_category": item.response_category,
                "response_title": item.response_title,
                "response_text": item.response_text,
                "source_anchor": item.source_anchor,
            }
            for item in responses
        ],
        "strategy_patterns": [
            {
                "strategy_pattern_id": item.strategy_pattern_id,
                "pattern_name": item.pattern_name,
                "pattern_category": item.pattern_category,
                "pattern_text": item.pattern_text,
                "source_document_id": item.source_document_id,
                "source_anchor": item.source_anchor,
                "quality_status": item.quality_status,
            }
            for item in strategies
        ],
        "risk_patterns": [
            {
                "risk_pattern_id": item.risk_pattern_id,
                "risk_name": item.risk_name,
                "risk_category": item.risk_category,
                "risk_text": item.risk_text,
                "mitigation_text": item.mitigation_text,
                "source_document_id": item.source_document_id,
                "source_anchor": item.source_anchor,
                "quality_status": item.quality_status,
            }
            for item in risks
        ],
        "differentiation_patterns": [
            {
                "differentiation_pattern_id": item.differentiation_pattern_id,
                "differentiation_name": item.differentiation_name,
                "differentiation_category": item.differentiation_category,
                "differentiation_text": item.differentiation_text,
                "source_document_id": item.source_document_id,
                "source_anchor": item.source_anchor,
                "quality_status": item.quality_status,
            }
            for item in differentiations
        ],
    }


def rebuild_project_experience_assets(db: Session, project_id: int) -> dict:
    jobs = (
        db.query(KnowledgeJob)
        .join(Document, KnowledgeJob.document_id == Document.document_id)
        .filter(Document.project_id == project_id, KnowledgeJob.status == "COMPLETED")
        .order_by(KnowledgeJob.knowledge_job_id)
        .all()
    )
    rebuilt_cards = 0
    rebuilt_documents: set[int] = set()
    for job in jobs:
        document = db.get(Document, job.document_id)
        if document is None:
            continue
        chunks = (
            db.query(KnowledgeChunk)
            .filter(KnowledgeChunk.knowledge_job_id == job.knowledge_job_id)
            .order_by(KnowledgeChunk.chunk_no)
            .all()
        )
        if not chunks:
            continue
        embedded_count = 0
        chunks_data = []
        for chunk in chunks:
            if _upsert_chunk_embedding(db, chunk):
                embedded_count += 1
            chunks_data.append(
                {
                    "chunk_no": chunk.chunk_no,
                    "page_no": chunk.page_no,
                    "section_title": chunk.section_title,
                    "chunk_text": chunk.chunk_text,
                }
            )
        job.embedding_count = embedded_count
        upsert_project_knowledge_card(db, document, job, chunks_data)
        rebuilt_cards += 1
        rebuilt_documents.add(document.document_id)
    db.flush()
    return {
        "project_id": project_id,
        "rebuilt_jobs": rebuilt_cards,
        "rebuilt_documents": len(rebuilt_documents),
    }


def update_experience_asset_status(db: Session, asset_type: str, asset_id: int, quality_status: str) -> dict:
    allowed = {"DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"}
    if quality_status not in allowed:
        raise ValueError("Invalid quality status.")
    model_map = {
        "strategy": (StrategyPattern, "strategy_pattern_id"),
        "risk": (RiskPattern, "risk_pattern_id"),
        "differentiation": (DifferentiationPattern, "differentiation_pattern_id"),
    }
    if asset_type not in model_map:
        raise ValueError("Unsupported asset type.")
    model, id_column = model_map[asset_type]
    item = db.query(model).filter(getattr(model, id_column) == asset_id).first()
    if item is None:
        raise ValueError("Experience asset was not found.")
    item.quality_status = quality_status
    db.flush()
    return {
        "asset_type": asset_type,
        "asset_id": asset_id,
        "quality_status": quality_status,
    }