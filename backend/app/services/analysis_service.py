from __future__ import annotations

import html
import re
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Analysis,
    AnalysisResult,
    AnalysisVersion,
    Document,
    RagSearchLog,
    ReanalysisRequest,
    ResultType,
    SystemPrompt,
)
from app.services.knowledge_service import search_knowledge
from app.services.ollama_service import OllamaError, generate_with_ollama
from app.services.pdf_service import extract_pdf_text


RESULT_TYPES = ["BIZ", "REQ", "GUIDE", "DOC", "EVAL", "ETC"]

RESULT_LABELS = {
    "BIZ": "사업개요 분석",
    "REQ": "요구사항 분석",
    "GUIDE": "제안서 작성 지침 분석",
    "DOC": "제출서류 분석",
    "EVAL": "평가항목 분석",
    "ETC": "기타항목 분석",
}

RESULT_INSTRUCTIONS = {
    "BIZ": "사업명, 발주기관, 사업 배경, 목적, 사업 범위, 추진 일정, 예산/기간 정보를 정리하세요.",
    "REQ": "기능 요구사항, 비기능 요구사항, 기술 요구사항, 보안/운영 요구사항을 표로 정리하세요.",
    "GUIDE": "제안서 목차, 작성 형식, 분량, 제출 방식, 유의사항을 실행 가능한 체크리스트로 정리하세요.",
    "DOC": "제출해야 하는 서류, 증빙자료, 서식, 제출 기한과 누락 위험 항목을 정리하세요.",
    "EVAL": "평가 기준, 배점, 정량/정성 평가 요소, 고득점 전략과 리스크를 정리하세요.",
    "ETC": "계약 조건, 특수 조건, 질의응답 일정, 모호한 항목과 추가 확인 필요 사항을 정리하세요.",
}


def _document_text(document: Document) -> str:
    pages = extract_pdf_text(document.file_path)
    joined = "\n\n".join(f"[page {page_no}]\n{text}" for page_no, text in pages)
    return joined[: settings.analysis_max_chars]


def _markdown_to_html(text: str) -> str:
    escaped = html.escape(text.strip())
    return escaped.replace("\n", "<br>")


def _clean_model_response(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return text.strip()


def _wrap_result_html(result_type: str, body: str, model_name: str, is_mock: bool) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    return f"""
    <section class="analysis-result">
      <header>
        <h2>{html.escape(label)}</h2>
      </header>
      <div class="analysis-body">{_markdown_to_html(body)}</div>
    </section>
    """


def _mock_response(result_type: str, document: Document, document_text: str, memo: str | None) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    excerpt = document_text[:700] or document.title
    return (
        f"{label}\n\n"
        f"- 문서명: {document.title}\n"
        f"- 파일명: {document.original_file_name}\n"
        f"- 메모: {memo or '-'}\n\n"
        f"PDF에서 추출한 주요 내용 일부:\n{excerpt}\n\n"
        "USE_MOCK_LLM=true 상태에서 생성된 임시 결과입니다. 실제 qwen3 분석을 사용하려면 "
        "backend/.env에서 USE_MOCK_LLM=false로 설정하세요."
    )


def _load_active_prompt_instructions(db: Session) -> dict[str, str]:
    """Load prompt_content from active system_prompts; fall back to defaults when missing."""
    instructions: dict[str, str] = {}
    for row in db.query(SystemPrompt).all():
        if row.is_active and row.prompt_content.strip():
            instructions[row.result_type_code] = row.prompt_content.strip()
    for code in RESULT_TYPES:
        if code not in instructions:
            instructions[code] = RESULT_INSTRUCTIONS.get(code, RESULT_INSTRUCTIONS["ETC"])
    return instructions


def _build_prompt(
    result_type: str,
    document: Document,
    document_text: str,
    memo: str | None,
    rag_context: str,
    instruction: str,
) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    return f"""
/no_think

당신은 공공/기업 RFP 분석 전문가입니다.
아래 RFP 원문을 바탕으로 "{label}" 결과를 한국어로 작성하세요.

작성 규칙:
- 답변은 한국어로 작성합니다.
- 아래 "분석 지시"에 적힌 항목, 순서, 형식을 반드시 따르세요.
- 근거가 부족한 항목은 추정하지 말고 "확인 필요"로 표시합니다.
- 내부 추론 과정, chain-of-thought는 출력하지 않습니다.
- HTML 태그를 직접 만들지 말고 일반 텍스트/Markdown 형식으로 작성합니다.

분석 지시:
{instruction}

사용자 메모:
{memo or "-"}

참고 지식/RAG 컨텍스트:
{rag_context or "-"}

RFP 원문:
{document_text}
""".strip()


def _create_result_htmls(db: Session, document: Document, memo: str | None) -> dict[str, str]:
    document_text = _document_text(document)
    search_hits = search_knowledge(db, document.title, document_id=None, limit=5)
    rag_context = "\n\n".join(
        f"[참고 chunk {hit['chunk_id']}] {hit['chunk_text']}" for hit in search_hits if hit.get("chunk_text")
    )
    prompt_instructions = _load_active_prompt_instructions(db)

    system = (
        "당신은 RFP 분석 전문가입니다. 응답은 반드시 한국어로 작성하고, "
        "관리자가 설정한 분석 지시의 항목과 형식을 정확히 따르세요."
    )
    result_htmls: dict[str, str] = {}

    for code in RESULT_TYPES:
        if settings.use_mock_llm:
            response = _mock_response(code, document, document_text, memo)
            result_htmls[code] = _wrap_result_html(code, response, settings.ollama_model, is_mock=True)
            continue

        prompt = _build_prompt(
            code,
            document,
            document_text,
            memo,
            rag_context,
            prompt_instructions.get(code, RESULT_INSTRUCTIONS["ETC"]),
        )
        response = _clean_model_response(generate_with_ollama(prompt, system=system))
        result_htmls[code] = _wrap_result_html(code, response, settings.ollama_model, is_mock=False)

    return result_htmls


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

    generated_htmls = result_htmls or _create_result_htmls(db, document, memo)
    for code in RESULT_TYPES:
        html_result = generated_htmls.get(code) or ""
        db.add(
            AnalysisResult(
                analysis_version_id=version.analysis_version_id,
                result_type_code=code,
                result_html=html_result,
            )
        )

    search_hits = search_knowledge(db, document.title, document_id=None, limit=3)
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

    try:
        version = _create_version_with_results(
            db, analysis, "INITIAL", requested_by, document, memo, version_memo="최초 분석"
        )
        analysis.status = "COMPLETED"
        db.commit()
    except (OllamaError, Exception) as exc:
        analysis.status = "FAILED"
        db.commit()
        raise ValueError(str(exc)) from exc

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

    try:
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
    except (OllamaError, Exception) as exc:
        analysis.status = "FAILED"
        request.status = "FAILED"
        db.commit()
        raise ValueError(str(exc)) from exc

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
