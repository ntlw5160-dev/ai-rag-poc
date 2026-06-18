from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Analysis,
    AnalysisResult,
    AnalysisVersion,
    Document,
    KnowledgeChunk,
    RagSearchLog,
    ReanalysisRequest,
    ResultType,
)
from app.services.knowledge_service import search_knowledge
from app.services.pdf_service import extract_pdf_text


RESULT_TYPES = ["BIZ", "REQ", "GUIDE", "DOC", "EVAL", "ETC"]

RESULT_LABELS = {
    "BIZ": "사업개요 분석",
    "REQ": "요구사항 분석",
    "GUIDE": "제안서 작성 지침 분석",
    "DOC": "제출서류 분석",
    "EVAL": "평가항목 분석",
    "ETC": "기타 항목 분석",
}


def _build_html(result_type: str, document: Document, excerpt: str, memo: str | None) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    return f"""
    <div class="analysis-result">
      <h2>{label}</h2>
      <p><strong>문서:</strong> {document.title}</p>
      <p><strong>파일:</strong> {document.original_file_name}</p>
      <p><strong>요약:</strong> {excerpt[:300]}...</p>
      <p><strong>메모:</strong> {memo or '-'}</p>
    </div>
    """


def _next_version_no(db: Session, analysis_id: int) -> int:
    current = db.scalar(select(func.max(AnalysisVersion.version_no)).where(AnalysisVersion.analysis_id == analysis_id))
    return (current or 0) + 1


def _create_version_with_results(
    db: Session,
    analysis: Analysis,
    change_type_code: str,
    created_by: int,
    document: Document,
    memo: str | None,
    result_htmls: dict[str, str] | None = None,
    change_reason: str | None = None,
    version_memo: str | None = None,
) -> AnalysisVersion:
    pages = extract_pdf_text(document.file_path)
    excerpt = pages[0][1] if pages else document.title
    version_no = _next_version_no(db, analysis.analysis_id)

    version = AnalysisVersion(
        analysis_id=analysis.analysis_id,
        version_no=version_no,
        change_type_code=change_type_code,
        change_reason=change_reason,
        version_memo=version_memo,
        created_by=created_by,
    )
    db.add(version)
    db.flush()

    for code in RESULT_TYPES:
        html = (result_htmls or {}).get(code) or _build_html(code, document, excerpt, memo)
        db.add(AnalysisResult(analysis_version_id=version.analysis_version_id, result_type_code=code, result_html=html))

    search_hits = search_knowledge(db, document.title, document_id=document.document_id, limit=3)
    for rank, hit in enumerate(search_hits, start=1):
        if hit.get("chunk_id"):
            db.add(
                RagSearchLog(
                    analysis_id=analysis.analysis_id,
                    chunk_id=hit["chunk_id"],
                    query_text=document.title,
                    similarity_score=hit["similarity_score"],
                    rank_no=rank,
                )
            )

    return version


def run_analysis(db: Session, document_id: int, requested_by: int, memo: str | None = None) -> tuple[Analysis, AnalysisVersion]:
    document = db.get(Document, document_id)
    if document is None:
        raise ValueError("RFP 문서를 찾을 수 없습니다.")
    if document.document_type_code != "RFP":
        raise ValueError("RFP 문서만 분석할 수 있습니다.")

    analysis = Analysis(document_id=document_id, requested_by=requested_by, status="IN_PROGRESS", memo=memo)
    db.add(analysis)
    db.flush()

    version = _create_version_with_results(
        db, analysis, "INITIAL", requested_by, document, memo, version_memo="최초 분석"
    )
    analysis.status = "COMPLETED"
    db.commit()
    db.refresh(analysis)
    db.refresh(version)
    return analysis, version


def manual_edit_results(
    db: Session,
    analysis_id: int,
    created_by: int,
    version_memo: str,
    result_htmls: dict[str, str],
    change_reason: str | None = None,
) -> AnalysisVersion:
    analysis = db.get(Analysis, analysis_id)
    if analysis is None:
        raise ValueError("분석 작업을 찾을 수 없습니다.")
    document = db.get(Document, analysis.document_id)
    if document is None:
        raise ValueError("문서를 찾을 수 없습니다.")

    version = _create_version_with_results(
        db,
        analysis,
        "MANUAL_EDIT",
        created_by,
        document,
        analysis.memo,
        result_htmls=result_htmls,
        change_reason=change_reason,
        version_memo=version_memo,
    )
    db.commit()
    db.refresh(version)
    return version


def run_reanalysis(db: Session, request: ReanalysisRequest, version_memo: str | None = None) -> AnalysisVersion:
    analysis = db.get(Analysis, request.analysis_id)
    if analysis is None:
        raise ValueError("분석 작업을 찾을 수 없습니다.")
    document = db.get(Document, analysis.document_id)
    if document is None:
        raise ValueError("문서를 찾을 수 없습니다.")

    analysis.status = "IN_PROGRESS"
    request.status = "IN_PROGRESS"
    db.flush()

    version = _create_version_with_results(
        db,
        analysis,
        "REANALYSIS",
        request.requested_by,
        document,
        analysis.memo,
        change_reason=request.reason,
        version_memo=version_memo or "재분석 결과",
    )
    analysis.status = "COMPLETED"
    request.status = "COMPLETED"
    db.commit()
    db.refresh(version)
    return version


def get_results_for_version(db: Session, analysis_version_id: int) -> list[dict]:
    stmt = (
        select(AnalysisResult, ResultType)
        .join(ResultType, ResultType.result_type_code == AnalysisResult.result_type_code)
        .where(AnalysisResult.analysis_version_id == analysis_version_id)
    )
    rows = db.execute(stmt).all()
    return [
        {
            "result_type_code": result.result_type_code,
            "type_name": rtype.type_name,
            "result_html": result.result_html,
        }
        for result, rtype in rows
    ]
