from __future__ import annotations

import html
import logging
import re
from datetime import UTC, datetime
from time import perf_counter

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import (
    Analysis,
    AnalysisResult,
    AnalysisVersion,
    Document,
    KnowledgeChunk,
    Project,
    RagSearchLog,
    ReanalysisRequest,
    ResultType,
)
from app.services.knowledge_service import build_project_card_context, build_project_experience_context, search_knowledge, search_project_knowledge_cards
from app.services.ollama_service import OllamaError, generate_with_ollama
from app.services.analysis_context_service import select_analysis_context
from app.services.pdf_service import extract_pdf_text
from app.services.requirement_service import (
    build_requirement_markdown,
    extract_rfp_requirements,
    persist_requirement_workbench,
)


RESULT_TYPES = ["REPORT", "BIZ", "ELIG", "REQ", "GUIDE", "EVAL", "DOC", "RISK"]
LEGACY_RESULT_TYPES = ["ETC"]
logger = logging.getLogger("uvicorn.error")

RESULT_LABELS = {
    "REPORT": "제안검토 종합 리포트",
    "BIZ": "사업 판단",
    "ELIG": "참여 조건",
    "REQ": "요구사항",
    "GUIDE": "제안 전략",
    "EVAL": "평가 대응",
    "DOC": "제출 체크",
    "RISK": "리스크",
    "ETC": "리스크",
}

RESULT_INSTRUCTIONS = {
    "REPORT": (
        "너는 RFP 문서 추출기가 아니라 제안 PM/사업개발 담당자입니다. "
        "RFP 원문, 결정적으로 추출된 사업 기본정보와 요구사항, 평가/제출/리스크 분석, "
        "그리고 지식화된 경험 자산/RAG 근거를 종합해서 이 사업을 시작할지 판단할 수 있는 최종 리포트를 작성하세요. "
        "대상 RFP의 사실은 반드시 대상 RFP 원문 또는 결정 추출 결과만 근거로 삼고, "
        "RAG/경험 자산은 제안 전략, 차별화, 리스크 대응 참고로만 사용하세요."
    ),
    "BIZ": "사업명, 발주기관, 사업기간, 예산, 계약방식, 입찰방식, 사업 목적, 추진배경을 원문 근거 중심으로 정리하세요. 제안 참여 여부를 판단할 수 있는 핵심 사실을 우선하세요.",
    "ELIG": "입찰 참가 자격, 공동수급, 실적 조건, 인증/면허, 하도급 제한, 제안 제한사항을 참여 가능성 관점에서 정리하세요.",
    "REQ": "기능, 장비, 인프라, 보안, 성능, 데이터, 운영, 유지보수, 프로젝트관리 요구사항을 하위 구조로 나눠 정리하세요.",
    "GUIDE": "요구사항과 평가 기준, 보유 경험/RAG를 연결하여 제안 대응 방향, 강조 기술, 유사 수행 경험, 차별화 포인트를 정리하세요.",
    "EVAL": "배점표, 정성/정량 평가 항목, 고득점 포인트, 감점 위험을 평가 대응 관점에서 정리하세요.",
    "DOC": "제출서류, 제출 방식, 마감일, 발표, 질의응답, 가격입찰, 산출물을 실행 체크리스트로 정리하세요.",
    "RISK": "예산 불명확, 요구사항 모호, 과업 범위 과다, 기술/인력 리스크, 계약상 불리 조건, 확인 필요 사항을 정리하세요.",
    "ETC": "계약 조건, 특수 조건, 질의응답 일정, 모호한 항목과 추가 확인 필요 사항을 정리하세요.",
}


def _document_text(document: Document) -> str:
    pages = extract_pdf_text(document.file_path)
    return select_analysis_context(pages, settings.analysis_max_chars)


def _build_project_rag_context(search_hits: list[dict]) -> str:
    """Include representative, relevant excerpts from every completed knowledge document."""
    if not search_hits:
        return ""

    by_document: dict[int, list[dict]] = {}
    for hit in search_hits:
        by_document.setdefault(hit["document_id"], []).append(hit)

    selected: list[dict] = []
    selected_keys: set[int] = set()
    used_chars = 0
    max_chars = settings.knowledge_context_max_chars

    for hits in by_document.values():
        hit = hits[0]
        excerpt = hit.get("chunk_text", "")
        if excerpt and used_chars + len(excerpt) <= max_chars:
            selected.append(hit)
            selected_keys.add(hit["chunk_id"])
            used_chars += len(excerpt)

    for hit in search_hits:
        if hit["chunk_id"] in selected_keys:
            continue
        excerpt = hit.get("chunk_text", "")
        if not excerpt or used_chars + len(excerpt) > max_chars:
            continue
        selected.append(hit)
        selected_keys.add(hit["chunk_id"])
        used_chars += len(excerpt)

    return "\n\n".join(
        "[Reference project: {project}; document: {name}, page {page}]\n{text}".format(
            project=hit.get("project_name") or "unknown project",
            name=hit.get("document_name") or f"document {hit['document_id']}",
            page=hit.get("page_no") or "-",
            text=hit["chunk_text"],
        )
        for hit in selected
    )

def _markdown_to_html(text: str) -> str:
    raw_html_marker = "<!-- RAW_HTML -->"
    if text.lstrip().startswith(raw_html_marker):
        return text.lstrip()[len(raw_html_marker) :].strip()

    lines = text.strip().splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith("|") and index + 1 < len(lines) and re.fullmatch(r"[| :\-]+", lines[index + 1].strip()):
            headers = [html.escape(cell.strip()) for cell in line.strip("|").split("|")]
            rows: list[list[str]] = []
            index += 2
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append([html.escape(cell.strip()) for cell in lines[index].strip().strip("|").split("|")])
                index += 1
            output.append("<table style=\"width:100%;border-collapse:collapse;margin:12px 0\"><thead><tr>" + "".join(f"<th style=\"border:1px solid #cbd5e1;padding:8px;text-align:left;background:#eef2ff\">{cell}</th>" for cell in headers) + "</tr></thead><tbody>")
            for row in rows:
                padded = row + [""] * max(0, len(headers) - len(row))
                output.append("<tr>" + "".join(f"<td style=\"border:1px solid #cbd5e1;padding:8px;vertical-align:top\">{cell}</td>" for cell in padded[: len(headers)]) + "</tr>")
            output.append("</tbody></table>")
            continue
        if line.startswith("### "):
            output.append(f"<h3>{html.escape(line[4:])}</h3>")
        elif line.startswith("## "):
            output.append(f"<h2>{html.escape(line[3:])}</h2>")
        elif line.startswith(("- ", "* ", "• ")):
            items: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(("- ", "* ", "• ")):
                items.append(html.escape(lines[index].strip()[2:]))
                index += 1
            output.append("<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>")
            continue
        else:
            paragraph = [line]
            index += 1
            while index < len(lines) and lines[index].strip() and not lines[index].strip().startswith(("|", "#", "- ", "* ", "• ")):
                paragraph.append(lines[index].strip())
                index += 1
            output.append(f"<p>{html.escape(' '.join(paragraph))}</p>")
            continue
        index += 1
    return "".join(output)

def _clean_model_response(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return text.strip()


FACT_STOP_LABELS = (
    "사업명", "사업기간", "사업비용", "사업비", "사업예산", "예산액", "총사업비", "추정가격", "추정금액",
    "발주기관", "발주처", "수요기관", "공고기관", "주관기관", "계약방법", "계약방식", "입찰방법", "입찰방식",
    "추진배경", "필요성", "사업범위", "과업범위", "주의사항", "관련근거", "사업목적",
)


def _label_regex(label: str) -> str:
    return r"\s*".join(re.escape(char) for char in re.sub(r"\s+", "", label))


def _clean_fact_value(value: str) -> str:
    value = re.sub(r"^[□○●ㆍ·\-\s]+", "", value)
    value = re.sub(r"\s+", " ", value)
    value = re.split(
        r"\s+\d+\.\s*(?:용역|사업|과업|제안|요구사항|평가|제출|계약|리스크)\s*"
        r"(?:개요|내용|범위|요구사항|안내|전략|조건|절차|방식)",
        value,
        maxsplit=1,
    )[0]
    value = re.split(r"\s+[가-힣]\.\s+", value)[0]
    value = re.split(r"\s+[□○●ㆍ·]\s*", value)[0]
    value = re.split(r"\s+\*\s+", value)[0]
    section_breaks = "|".join(_label_regex(label) for label in ("주의사항", "관련근거", "사업목적"))
    value = re.split(rf"\s+(?:{section_breaks})\b", value)[0]
    value = re.split(r"\s+\d{4}\.\s*\d{1,2}\.", value)[0]
    return value.strip(" :-\t")


def _field_pattern(label: str) -> str:
    return rf"(?:[□○●ㆍ·\-\s]|^){_label_regex(label)}\s*[:：]"


def _extract_labeled_value(text: str, labels: tuple[str, ...]) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    stop_pattern = "|".join(_label_regex(label) for label in FACT_STOP_LABELS)
    for label in labels:
        label_pattern = _label_regex(label)
        pattern = rf"(?:[□○●ㆍ·\-\s]|^){label_pattern}\s*[:：]\s*(.*?)(?=\s*(?:[□○●ㆍ·\-\s])?(?:{stop_pattern})\s*[:：]|$)"
        match = re.search(pattern, compact)
        if match:
            value = _clean_fact_value(match.group(1))
            if value and value != label:
                return value[:180]
        loose_pattern = rf"(?:[□○●ㆍ·\-\s]|^){label_pattern}\s+(.*?)(?=\s*(?:[□○●ㆍ·\-\s])?(?:{stop_pattern})(?:\s|[:：])|$)"
        match = re.search(loose_pattern, compact)
        if match:
            value = _clean_fact_value(match.group(1))
            if value and value != label:
                return value[:180]
    return "확인 필요"


def _extract_money_value(text: str) -> str:
    labels = ("사업비용", "사업 비용", "사업예산", "예산액", "총사업비", "사업비", "추정가격", "추정금액", "기초금액", "입찰금액")
    value = _extract_labeled_value(text, labels)
    if value != "확인 필요":
        return value
    compact = re.sub(r"\s+", " ", text)
    match = re.search(r"((?:금|일금)?\s*\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*원(?:\s*\(?부가[가치]*세\s*포함\)?)?)", compact)
    if match:
        return match.group(1).strip()
    return "확인 필요"


def _business_overview_source(pages: list[tuple[int, str]]) -> str:
    candidates: list[tuple[int, int, str]] = []
    label_patterns = [_field_pattern(label) for label in ("사업명", "사업기간", "사업비용", "사업예산", "계약방법")]
    loose_label_patterns = [_label_regex(label) for label in ("사업명", "주관기관", "발주기관", "사업기간", "사업예산", "계약방법")]
    for page_no, text_value in pages:
        cleaned = re.sub(r"\s+", " ", text_value).strip()
        if not cleaned:
            continue
        for marker in re.finditer(r"(?:^|\s)(?:\d+\.\s*)?사업\s*개요", cleaned):
            window = cleaned[marker.start() : marker.start() + 2800]
            label_count = sum(1 for pattern in label_patterns if re.search(pattern, window))
            if label_count == 0:
                continue
            score = 100 + (25 * label_count)
            if re.search(r"\d{1,3}(?:,\d{3})+\s*원", window):
                score += 20
            if re.search(r"착수일|계약\s*체결|개월|일\s*이내", window):
                score += 10
            if re.search(r"수행\s*실적|실적\s*증명|별지|서식", window[:500]):
                score -= 150
            candidates.append((score, page_no, window))

        label_count = sum(1 for pattern in label_patterns if re.search(pattern, cleaned))
        if label_count >= 3 and page_no <= 10:
            score = 60 + (20 * label_count)
            if re.search(r"\d{1,3}(?:,\d{3})+\s*원", cleaned):
                score += 20
            candidates.append((score, page_no, cleaned[:2800]))

        loose_label_count = sum(1 for pattern in loose_label_patterns if re.search(pattern, cleaned))
        if page_no <= 3 and loose_label_count >= 2:
            candidates.append((70 + 15 * loose_label_count, page_no, cleaned[:1600]))

    if not candidates:
        return "\n".join(text for _, text in pages[:5])

    candidates.sort(key=lambda item: (-item[0], item[1]))
    selected: list[str] = []
    selected_pages: set[int] = set()
    for _, page_no, text in candidates:
        if page_no in selected_pages:
            continue
        selected.append(text)
        selected_pages.add(page_no)
        if len(selected) == 3:
            break
    return "\n\n".join(selected)


def _build_business_fact_markdown(source_text: str) -> str:
    fact_specs = [
        ("사업명", ("사업명", "사업 명", "용역명", "공고명", "입찰건명")),
        ("사업기간", ("사업기간", "사업 기간", "계약기간", "용역기간", "수행기간", "과업기간")),
        ("발주처/수요기관", ("발주기관", "발주 기관", "발주처", "발주 처", "수요기관", "수요 기관", "공고기관", "주관기관", "주관 기관")),
        ("예산/추정가격", ()),
        ("계약방식", ("계약방법", "계약방식", "계약체결방법")),
        ("입찰방식", ("입찰방법", "입찰방식", "낙찰자 결정방법")),
    ]
    rows: list[tuple[str, str, str]] = []
    for title, labels in fact_specs:
        if title == "예산/추정가격":
            value = _extract_money_value(source_text)
        else:
            value = _extract_labeled_value(source_text, labels)
            if title == "입찰방식" and value == "확인 필요":
                value = _extract_labeled_value(source_text, ("계약방법", "계약방식", "계약체결방법"))
        status = "확인 필요" if value == "확인 필요" else "확인"
        rows.append((title, value, status))
    table = ["### 핵심 사업 정보", "| 판단 항목 | 원문 값 | 상태 |", "|---|---|---|"]
    table.extend(f"| {title} | {value} | {status} |" for title, value, status in rows)
    return "\n".join(table)


BUSINESS_FACT_ALIASES = {
    "사업명": ("사업명", "용역명", "공고명", "입찰건명"),
    "사업기간": ("사업기간", "계약기간", "용역기간", "수행기간", "과업기간"),
    "발주처/수요기관": ("발주기관", "발주처", "수요기관", "공고기관", "주관기관"),
    "예산/추정가격": ("예산", "사업예산", "사업비", "사업비용", "추정가격", "추정금액"),
    "계약방식": ("계약방식", "계약방법", "계약체결방법"),
    "입찰방식": ("입찰방식", "입찰방법", "낙찰자 결정방법"),
}


def _extract_business_facts_from_analysis(text: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    plain = _html_to_plain_text(text)
    for title, aliases in BUSINESS_FACT_ALIASES.items():
        for alias in aliases:
            pattern = rf"(?:^|[\n\-•*]\s*)\**{re.escape(alias)}\**\s*[:：]\s*(.+?)(?=\n|$)"
            match = re.search(pattern, plain, flags=re.IGNORECASE)
            if not match:
                continue
            value = _clean_fact_value(match.group(1))
            if value and value != "확인 필요":
                facts[title] = value[:220]
                break
    return facts


def _merge_business_fact_markdown(table_markdown: str, analysis_text: str) -> str:
    """Prefer BIZ LLM fact bullets over brittle regex table values.

    The initial fact table is built by regex before the BIZ LLM pass.  PDF text
    extraction can collapse labels and section text, causing false "confirmed"
    values such as a project name plus the next contract-period sentence.  When
    the BIZ analysis explicitly emits a fact bullet, use that value even if the
    regex table row was not marked "확인 필요".
    """
    facts = _extract_business_facts_from_analysis(analysis_text)
    if not facts:
        return table_markdown

    lines = table_markdown.splitlines()
    merged: list[str] = []
    for line in lines:
        if not line.startswith("|") or line.startswith("|---"):
            merged.append(line)
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] == "판단 항목":
            merged.append(line)
            continue
        title, value, status = cells
        replacement = facts.get(title)
        if replacement:
            merged.append(f"| {title} | {replacement} | 확인 |")
        else:
            merged.append(line)
    return "\n".join(merged)


def _html_to_plain_text(value: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", value or "", flags=re.IGNORECASE)
    text = re.sub(r"</(?:p|div|section|header|h[1-6]|li|tr)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def _wrap_result_html(result_type: str, body: str, model_name: str, is_mock: bool) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    raw_html_marker = "<!-- RAW_HTML -->"
    if body.lstrip().startswith(raw_html_marker):
        return _markdown_to_html(body)
    return f"""
    <section class="analysis-result">
      <header>
        <h2>{html.escape(label)}</h2>
      </header>
      <div class="analysis-body">{_markdown_to_html(body)}</div>
    </section>
    """


def _format_rule_for_type(result_type: str) -> str:
    rules = {
        "BIZ": (
            "\n\n형식 규칙: '### 핵심 사업 정보' 표는 시스템이 먼저 생성하므로 다시 만들지 마세요. "
            "'### 사업 목적·추진배경', '### 사업 범위', '### 제안 참여 1차 판단' 순서로만 정리하세요. "
            "예산, 사업기간, 계약방식, 입찰방식은 원문 표현 그대로 적고 없으면 확인 필요로 표시하세요."
        ),
        "ELIG": (
            "\n\n형식 규칙: '### 참여 가능성 요약'을 먼저 쓰고, "
            "| 조건 | 원문 근거 | 충족 필요사항 | 확인/대응 | 표를 만드세요. "
            "입찰 참가 자격, 공동수급, 실적, 인증/면허, 하도급, 제안 제한사항을 빠짐없이 검토하세요."
        ),
        "REQ": (
            "\n\n형식 규칙: 기능, 장비, 인프라, 보안, 성능, 데이터, 운영, 유지보수, 프로젝트관리 등 대분류별로 "
            "'### 대분류명' 제목을 쓰고, 각 요구사항은 Markdown 표(| ID | 요구사항 | 필수 조건/산출물 | 원문 근거 |)에 한 행씩 출력하세요."
        ),
        "GUIDE": (
            "\n\n형식 규칙: '### 제안 대응 전략' 아래 | 대응 영역 | 제안 방향 | 강조 기술/경험 | 차별화 포인트 | 표를 만드세요. "
            "이어서 '### 요구사항별 대응 방향'과 '### 보유 경험/RAG 활용 포인트'를 정리하세요."
        ),
        "EVAL": (
            "\n\n형식 규칙: '### 평가 대응' 아래 | 평가항목 | 배점 | 원문 근거 | 고득점 포인트 | 감점 위험 | 표로 정리하세요. "
            "배점이 원문에 없으면 확인 필요로 표시하세요."
        ),
        "DOC": (
            "\n\n형식 규칙: '### 제출·일정 체크리스트' 아래 | 구분 | 항목 | 제출/수행 방식 | 기한 | 담당/주의사항 | 표를 만드세요. "
            "제출서류, 제출 방식, 마감일, 발표, 질의응답, 가격입찰, 산출물을 포함하세요."
        ),
        "RISK": (
            "\n\n형식 규칙: '### 리스크/확인 필요' 아래 | 리스크 | 원문 근거 | 영향 | 확인/대응 | 심각도 | 표로 정리하세요. "
            "예산 불명확, 요구사항 모호, 과업 범위 과다, 기술/인력 리스크, 계약상 불리 조건을 검토하세요."
        ),
        "ETC": "\n\n형식 규칙: '### 리스크/확인 필요' 아래 | 리스크 | 원문 근거 | 영향 | 확인/대응 | 심각도 | 표로 정리하세요.",
    }
    return rules.get(result_type, "")


def _run_llm_for_type(
    result_type: str,
    document_text: str,
    memo: str | None,
    rag_context: str,
    instruction: str,
    business_fact_markdown: str | None = None,
) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    format_rule = ""
    if result_type == "BIZ":
        format_rule = (
            "\n\n\ud615\uc2dd \uaddc\uce59: \ubb38\ub2e8\uc744 '### \uc0ac\uc5c5 \ubaa9\uc801', '### \uc0ac\uc5c5 \uc131\uaca9', '### \ucd94\uc9c4\ubc30\uacbd'\uc73c\ub85c \ub098\ub204\uc138\uc694. "
            "\ub3c4\uc785\ubb3c\ud488\uacfc \uc0b0\ucd9c\ubb3c\uc740 \ubc18\ub4dc\uc2dc \ubcc4\ub3c4\uc758 Markdown \ud45c\ub85c \ucd9c\ub825\ud558\uc138\uc694. "
            "\ub3c4\uc785\ubb3c\ud488 \ud45c \uceec\ub7fc: | \ub3c4\uc785 \ubb3c\ud488 | \uc218\ub7c9/\uaddc\uaca9 | \ub3c4\uc785 \ubaa9\uc801 |. "
            "\uc0b0\ucd9c\ubb3c \ud45c \uceec\ub7fc: | \uc0b0\ucd9c\ubb3c | \ub0b4\uc6a9 | \uc81c\ucd9c \uc2dc\uc810 |. \ucd94\uac00\ub85c \uc81c\uc548 \ucc38\uc5ec \ud310\ub2e8 \ud45c(| \ud310\ub2e8 \ud56d\ubaa9 | \ud310\ub2e8 \ub0b4\uc6a9 | \uc0c1\ud0dc |)\ub97c \ub9cc\ub4dc\uc138\uc694."
            " \ud575\uc2ec \uc0ac\uc5c5 \uc815\ubcf4 \ud45c\ub294 \uc2dc\uc2a4\ud15c\uc774 \uba3c\uc800 \uc0dd\uc131\ud558\ubbc0\ub85c \ubc18\ubcf5\ud574\uc11c \ub9cc\ub4e4\uc9c0 \ub9c8\uc138\uc694."
        )
    elif result_type == "REQ":
        format_rule = "\n\n\ud615\uc2dd \uaddc\uce59: \ub300\ubd84\ub958\ubcc4\ub85c '### \ub300\ubd84\ub958\uba85' \uc81c\ubaa9\uc744 \uc4f0\uace0, \uac01 \uc694\uad6c\uc0ac\ud56d\uc740 Markdown \ud45c(| ID | \uc694\uc57d | \ud544\uc218 \uc870\uac74/\uc0b0\ucd9c\ubb3c |)\uc5d0 \ud55c \ud589\uc529 \ucd9c\ub825\ud558\uc138\uc694."
    elif result_type == "GUIDE":
        format_rule = "\n\n\ud615\uc2dd \uaddc\uce59: '### \uc791\uc131 \uc804\ub7b5'\uc744 \uc4f0\uace0 | \ubb38\uc11c/\ubaa9\ucc28 | \uc791\uc131 \ud3ec\uc778\ud2b8 | \ubd84\ub7c9/\ud615\uc2dd | \ud45c\ub85c \uc815\ub9ac\ud558\uc138\uc694. \uc774\uc5b4\uc11c '### \uc81c\uc548 \ucc38\uc5ec \ud310\ub2e8'\uc5d0 | \ud310\ub2e8 \ud56d\ubaa9 | \uc6d0\ubb38 \uadfc\uac70 | \uc0c1\ud0dc | \ud45c\ub97c \ub9cc\ub4dc\uc138\uc694."
    elif result_type == "DOC":
        format_rule = "\n\n\ud615\uc2dd \uaddc\uce59: '### \uc81c\ucd9c \ud544\uc218\uc11c\ub958' \uc81c\ubaa9 \uc544\ub798 | \uc11c\ub958 | \uc81c\ucd9c\ubc29\uc2dd/\uae30\ud55c | \ud544\uc218\uc5ec\ubd80 | \ubbf8\uc81c\ucd9c \ub9ac\uc2a4\ud06c | \ud45c\ub85c \ub9cc\ub4dc\uc138\uc694."
    elif result_type == "EVAL":
        format_rule = "\n\n\ud615\uc2dd \uaddc\uce59: '### \ud3c9\uac00\u00b7\ub4dd\uc810 \uc804\ub7b5' \uc81c\ubaa9 \uc544\ub798 | \ud3c9\uac00\ud56d\ubaa9 | \ubc30\uc810 | \uc6d0\ubb38 \uadfc\uac70 | \uc81c\uc548 \uc804\ub7b5 | \ud45c\ub85c \uc815\ub9ac\ud558\uace0, \ubc30\uc810 \uc5c6\uc74c\uc740 \ud655\uc778 \ud544\uc694\ub85c \ud45c\uc2dc\ud558\uc138\uc694."
    elif result_type == "ETC":
        format_rule = "\n\n\ud615\uc2dd \uaddc\uce59: '### \uacc4\uc57d\u00b7\ucc38\uc5ec \ub9ac\uc2a4\ud06c' \uc81c\ubaa9 \uc544\ub798 | \ud56d\ubaa9 | \uc6d0\ubb38 \uc870\uac74 | \ucc38\uc5ec \uc601\ud5a5 | \ud655\uc778/\ub300\uc751 | \ud45c\ub85c \uc815\ub9ac\ud558\uc138\uc694."
    format_rule = _format_rule_for_type(result_type)
    system = (
        f"{instruction}{format_rule}\n\n"
        "추가 규칙:\n"
        "- 반드시 한국어로 답변합니다.\n"
        "- 위 분석 지시의 항목, 순서, 형식을 그대로 따릅니다.\n"
        "- RFP 원문에 근거가 없으면 추정하지 말고 '확인 필요'라고 표시합니다.\n"
        "- HTML 태그 없이 일반 텍스트/Markdown만 사용합니다."
    )
    user_prompt = f"""
/no_think

아래 RFP 원문을 분석해 "{label}" 결과를 작성하세요.

사용자 메모:
{memo or "-"}

참고 지식/RAG:
{rag_context or "-"}

RFP 원문:
{document_text}
""".strip()
    response = _clean_model_response(generate_with_ollama(user_prompt, system=system))
    if result_type == "BIZ":
        fact_table = business_fact_markdown or _build_business_fact_markdown(document_text)
        fact_table = _merge_business_fact_markdown(fact_table, response)
        response = f"{fact_table}\n\n{response}"
    return response


def _run_reanalysis_for_type(
    result_type: str,
    previous_result: str,
    document_text: str,
    memo: str | None,
    rag_context: str,
    reanalysis_prompt: str,
    business_fact_markdown: str | None = None,
) -> str:
    label = RESULT_LABELS.get(result_type, result_type)
    instruction = RESULT_INSTRUCTIONS.get(result_type, RESULT_INSTRUCTIONS["ETC"])
    format_rule = ""
    if result_type == "BIZ":
        format_rule = (
            "\n\n형식 규칙: 문단을 '### 사업 목적', '### 사업 성격', '### 추진배경'으로 나누세요. "
            "도입물품과 산출물은 반드시 별도의 Markdown 표로 출력하세요. "
            "도입물품 표 컬럼: | 도입 물품 | 수량/규격 | 도입 목적 |. "
            "산출물 표 컬럼: | 산출물 | 내용 | 제출 시점 |. 추가로 제안 참여 판단 표(| 판단 항목 | 판단 내용 | 상태 |)를 만드세요."
            " 핵심 사업 정보 표는 시스템이 먼저 생성하므로 반복해서 만들지 마세요."
        )
    elif result_type == "REQ":
        format_rule = "\n\n형식 규칙: 대분류별로 '### 대분류명' 제목을 쓰고, 각 요구사항은 Markdown 표(| ID | 요약 | 필수 조건/산출물 |)에 한 행씩 출력하세요."
    elif result_type == "GUIDE":
        format_rule = "\n\n형식 규칙: '### 작성 전략'을 쓰고 | 문서/목차 | 작성 포인트 | 분량/형식 | 표로 정리하세요. 이어서 '### 제안 참여 판단'에 | 판단 항목 | 원문 근거 | 상태 | 표를 만드세요."
    elif result_type == "DOC":
        format_rule = "\n\n형식 규칙: '### 제출 필수서류' 제목 아래 | 서류 | 제출방식/기한 | 필수여부 | 미제출 리스크 | 표로 만드세요."
    elif result_type == "EVAL":
        format_rule = "\n\n형식 규칙: '### 평가·득점 전략' 제목 아래 | 평가항목 | 배점 | 원문 근거 | 제안 전략 | 표로 정리하고, 배점 없음은 확인 필요로 표시하세요."
    elif result_type == "ETC":
        format_rule = "\n\n형식 규칙: '### 계약·참여 리스크' 제목 아래 | 항목 | 원문 조건 | 참여 영향 | 확인/대응 | 표로 정리하세요."
    format_rule = _format_rule_for_type(result_type)

    system = (
        f"{instruction}{format_rule}\n\n"
        "추가 규칙:\n"
        "- 반드시 한국어로 답변합니다.\n"
        "- 기존 분석 결과의 맞는 내용은 유지하고, 재분석 의견에 적힌 프롬프트/명령을 반영해 보완·확장합니다.\n"
        "- 재분석 의견이 요구한 추가 항목은 기존 결과 뒤에 자연스럽게 추가하거나 해당 섹션에 병합합니다.\n"
        "- RFP 원문에 근거가 없으면 추정하지 말고 '확인 필요'라고 표시합니다.\n"
        "- 다른 프로젝트의 RAG 내용은 전략·리스크 참고용이며, 대상 RFP의 사실로 단정하지 않습니다.\n"
        "- HTML 태그 없이 Markdown만 사용합니다."
    )
    user_prompt = f"""
/no_think

아래 기존 "{label}" 분석 결과를 기준으로 재분석하세요.
목표는 기존 결과를 버리는 것이 아니라, 기존 분석 결과에 재분석 의견의 프롬프트 내용을 반영하여 보완된 새 결과를 작성하는 것입니다.

재분석 의견/추가 프롬프트:
{reanalysis_prompt}

기존 분석 결과:
{previous_result or "-"}

사용자 메모:
{memo or "-"}

참고 지식 RAG:
{rag_context or "-"}

RFP 원문:
{document_text}
""".strip()
    response = _clean_model_response(generate_with_ollama(user_prompt, system=system))
    if result_type == "BIZ":
        fact_table = business_fact_markdown or _build_business_fact_markdown(document_text)
        fact_table = _merge_business_fact_markdown(fact_table, response)
        response = f"{fact_table}\n\n{response}"
    return response


def _run_llm_for_all_types(
    document_text: str,
    memo: str | None,
    rag_context: str,
    instructions: dict[str, str],
) -> dict[str, str]:
    section_guide = "\n".join(
        f"[[{code}]]\n{RESULT_LABELS.get(code, code)}: {instructions.get(code, RESULT_INSTRUCTIONS['ETC'])}\n[[/{code}]]"
        for code in RESULT_TYPES
    )
    system = (
        "You are an RFP analysis assistant. Answer in Korean.\n"
        "Return exactly eight sections using these markers: [[REPORT]], [[BIZ]], [[ELIG]], [[REQ]], [[GUIDE]], [[EVAL]], [[DOC]], [[RISK]].\n"
        "Start directly with [[REPORT]]; never output a preamble or reasoning.\n"
        "Do not use HTML. Use concise Markdown bullets. If evidence is missing, write '확인 필요'.\n"
        "Keep all reasoning internal and output only the eight completed sections.\n"
        "Treat the target RFP text as the sole authoritative source. Reference knowledge may support strategy, structure, and risk analysis, but must never add another project budget, schedule, organization, or requirement as a fact of the target RFP."
    )
    user_prompt = f"""
/no_think

Analyze the RFP once and fill every section below.

Section instructions:
{section_guide}

User memo:
{memo or "-"}

Reference knowledge:
{rag_context or "-"}

RFP text:
{document_text}
""".strip()
    response = _clean_model_response(generate_with_ollama(user_prompt, system=system))
    parsed = _parse_marked_sections(response)
    if not any(parsed.values()):
        parsed["BIZ"] = response or "확인 필요"
    return {code: parsed.get(code) or "확인 필요" for code in RESULT_TYPES}


def _parse_marked_sections(text: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    for code in RESULT_TYPES:
        pattern = rf"\[\[{code}\]\](.*?)(?:\[\[/{code}\]\]|\[\[(?:{'|'.join(RESULT_TYPES)})\]\]|$)"
        match = re.search(pattern, text, flags=re.DOTALL | re.IGNORECASE)
        if match:
            sections[code] = match.group(1).strip()
    return sections



def _requirement_batches(document: Document) -> list[str]:
    batches: list[str] = []
    for page_no, text in extract_pdf_text(document.file_path):
        cleaned = re.sub(r"\s+", " ", text).strip()
        if not cleaned or not ("\uc694\uad6c\uc0ac\ud56d" in cleaned or re.search(r"[A-Za-z\uac00-\ud7a3]+-\d{3}", cleaned)):
            continue
        for start in range(0, len(cleaned), 3200):
            chunk = cleaned[start : start + 3200]
            if re.search(r"[A-Za-z\uac00-\ud7a3]+-\d{3}", chunk):
                batches.append(f"[page {page_no}]\n{chunk}")
    return batches


def _run_requirement_analysis(document: Document, memo: str | None, rag_context: str, instruction: str) -> str:
    batches = _requirement_batches(document)
    if not batches:
        return _run_llm_for_type("REQ", _document_text(document), memo, rag_context, instruction)
    item_instruction = (
        instruction
        + "\n\n\ud544\uc218 \ucd9c\ub825 \uaddc\uce59: \ubcf8\ubb38\uc5d0 \ubcf4\uc774\ub294 \uc694\uad6c\uc0ac\ud56d ID(\uc608: \uc7a5\ube44-001)\ub97c \ube60\uc9d0\uc5c6\uc774 \ud558\ub098\uc529 \ucd9c\ub825\ud558\uc138\uc694. "
        "\uac01 \ud56d\ubaa9\uc740 'ID | \uc694\uad6c\uc0ac\ud56d \uc694\uc57d | \ud544\uc218 \uc870\uac74/\uc0b0\ucd9c\ubb3c' \ud615\uc2dd\uc73c\ub85c \ud55c \uc904\uc5d0 \uc815\ub9ac\ud558\uace0, \uc77c\ubc18\uc801\uc778 \uc0ac\uc5c5\ubc30\uacbd\uc740 \ubc18\ubcf5\ud558지 \ub9c8\uc138\uc694."
    )
    return "\n\n".join(
        _run_llm_for_type("REQ", batch, memo, rag_context, item_instruction)
        for batch in batches
    )


def _truncate_for_prompt(value: str | None, max_chars: int) -> str:
    text_value = (value or "").strip()
    if len(text_value) <= max_chars:
        return text_value
    return text_value[:max_chars].rstrip() + "\n... [truncated]"


def _build_material_context(responses: dict[str, str]) -> str:
    parts: list[str] = []
    for code in ("BIZ", "ELIG", "REQ", "GUIDE", "EVAL", "DOC", "RISK"):
        content = _html_to_plain_text(responses.get(code, ""))
        if not content:
            continue
        parts.append(
            "## {label}\n{content}".format(
                label=RESULT_LABELS.get(code, code),
                content=_truncate_for_prompt(content, 3500 if code == "REQ" else 2200),
            )
        )
    return "\n\n".join(parts)


def _run_proposal_review_report(
    document_text: str,
    memo: str | None,
    rag_context: str,
    business_fact_markdown: str,
    requirement_markdown: str,
    material_responses: dict[str, str],
) -> str:
    material_context = _build_material_context(material_responses)
    verified_business_context = _truncate_for_prompt(
        _html_to_plain_text(material_responses.get("BIZ", "")) or business_fact_markdown,
        5000,
    )
    system = (
        f"{RESULT_INSTRUCTIONS['REPORT']}\n\n"
        "출력은 반드시 한국어 Markdown으로 작성합니다.\n"
        "이 단계의 역할은 원문을 새로 추출하는 것이 아니라, 이미 검증된 하위 분석 결과를 종합해 제안 착수 판단 리포트를 만드는 것입니다.\n"
        "사업명, 발주기관, 사업기간, 예산, 계약방식, 입찰방식은 반드시 [검증된 사업 판단 결과]를 최우선으로 사용하세요.\n"
        "RFP 원문 뒤쪽에 포함된 입찰서식, 하도급 계획서, 사업자등록번호, 대표자, 주소, [입력] 같은 작성 양식은 절대 사업 정보로 사용하지 마세요.\n"
        "표나 양식에 있는 '[사업명 입력]', '[개월 수 입력]', '[상호명 입력]' 같은 플레이스홀더를 출력하면 실패입니다.\n"
        "단순 원문 추출표를 반복하지 말고, 사실·요구사항·평가·제출·리스크·경험자산을 연결해 해석하세요.\n"
        "대상 RFP 사실과 다른 프로젝트의 RAG 사실을 섞지 마세요. RAG는 '우리 경험/참고 전략'으로만 표현하세요.\n"
        "근거가 약하거나 원문에서 확인되지 않는 항목은 '확인 필요'로 표시하세요.\n\n"
        "필수 출력 형식:\n"
        "# 제안검토 종합 리포트\n"
        "## 1. 한 줄 판단\n"
        "## 2. 참여 추천도\n"
        "## 3. 핵심 사업 정보 해석\n"
        "## 4. 사업 성격과 난이도\n"
        "## 5. 요구사항 구조 해석\n"
        "## 6. 평가/제출 관점 핵심 포인트\n"
        "## 7. 지식화 경험/RAG 활용 포인트\n"
        "## 8. 주요 리스크와 확인 필요사항\n"
        "## 9. 제안 착수 액션 플랜\n"
        "## 10. 종합 결론"
    )
    user_prompt = f"""
/no_think

아래 자료를 종합해서 RFP 제안검토 최종 리포트를 작성하세요.

사용자 메모:
{memo or "-"}

[대상 RFP 핵심 사업 정보 - 결정 추출]
{business_fact_markdown or "-"}

[검증된 사업 판단 결과 - 최우선 사용]
{verified_business_context or "-"}

[대상 RFP 요구사항 - 결정 추출]
{_truncate_for_prompt(requirement_markdown, 9000) or "-"}

[하위 분석 결과]
{material_context or "-"}

[지식화 경험/RAG 참고 자료]
{_truncate_for_prompt(rag_context, max(settings.knowledge_context_max_chars, 4000)) or "-"}

[대상 RFP 원문 발췌 - 보조 참고용]
아래 원문은 하위 분석 결과를 보조 확인할 때만 사용하세요. 입찰서식/작성양식/하도급계획서 양식은 무시하세요.
{_truncate_for_prompt(document_text, min(settings.analysis_max_chars, 4000))}
""".strip()
    return _clean_model_response(generate_with_ollama(user_prompt, system=system))


def _fixed_prompt_instructions() -> dict[str, str]:
    """Use only code-owned base instructions.

    The admin-managed system_prompts table is intentionally ignored. Operators
    can steer a single reanalysis through the reanalysis reason instead of
    changing global prompts for every future analysis.
    """
    return {code: RESULT_INSTRUCTIONS.get(code, RESULT_INSTRUCTIONS["ETC"]) for code in RESULT_TYPES}


def _create_result_htmls(db: Session, document: Document, memo: str | None) -> dict[str, str]:
    document_started_at = perf_counter()
    pages = extract_pdf_text(document.file_path)
    document_text = select_analysis_context(pages, settings.analysis_max_chars)
    business_fact_markdown = _build_business_fact_markdown(_business_overview_source(pages))
    logger.info(
        "Analysis document=%s text selection completed in %.2fs (%d chars)",
        document.document_id,
        perf_counter() - document_started_at,
        len(document_text),
    )

    requirements_started_at = perf_counter()
    requirements = extract_rfp_requirements(document.file_path)
    logger.info(
        "Analysis document=%s requirement extraction completed in %.2fs (%d requirements)",
        document.document_id,
        perf_counter() - requirements_started_at,
        len(requirements),
    )

    knowledge_query = f"{document.title}\n{document_text[:2000]}\n{memo or ''}"
    rag_started_at = perf_counter()
    project_scope = None if settings.cross_project_knowledge_enabled else document.project_id
    card_hits = search_project_knowledge_cards(
        db,
        knowledge_query,
        project_id=project_scope,
        preferred_project_id=document.project_id,
        limit=5,
    )
    card_context = build_project_card_context(card_hits, max(settings.knowledge_context_max_chars // 2, 1500))
    experience_context = build_project_experience_context(
        db,
        knowledge_query,
        project_id=project_scope,
        preferred_project_id=document.project_id,
        max_chars=max(settings.knowledge_context_max_chars // 2, 1500),
    )
    search_hits = search_knowledge(
        db,
        knowledge_query,
        project_id=project_scope,
        preferred_project_id=document.project_id,
        limit=200,
    )
    chunk_context = _build_project_rag_context(search_hits)
    rag_context = "\n\n".join(
        part
        for part in (
            f"Structured proposal experience:\n{experience_context}" if experience_context else "",
            f"Project knowledge cards:\n{card_context}" if card_context else "",
            f"Source excerpts for evidence:\n{chunk_context}" if chunk_context else "",
        )
        if part
    )
    logger.info(
        "Analysis document=%s RAG search completed in %.2fs (scope=%s, cards=%d, chunks=%d, context_chars=%d)",
        document.document_id,
        perf_counter() - rag_started_at,
        "cross-project" if settings.cross_project_knowledge_enabled else "project-only",
        len(card_hits),
        len(search_hits),
        len(rag_context),
    )
    prompt_instructions = _fixed_prompt_instructions()
    result_htmls: dict[str, str] = {}

    if settings.use_mock_llm:
        raise ValueError(
            "현재 Mock 분석 모드(USE_MOCK_LLM=true)입니다. "
            "backend/.env 에서 USE_MOCK_LLM=false 로 변경하고 Notebook 2 API를 재시작한 뒤 분석을 다시 실행하세요."
        )

    # Analyze each result type independently. A combined response can omit its
    # section markers and place an unrelated section in the BIZ result.
    responses: dict[str, str] = {}
    material_result_types = [code for code in RESULT_TYPES if code != "REPORT"]
    for code in material_result_types:
        type_started_at = perf_counter()
        if code == "REQ":
            # Requirement coverage is deterministic.  A model can summarize this
            # data later, but it must not decide which RFP IDs are present.
            responses[code] = build_requirement_markdown(requirements)
        else:
            responses[code] = _run_llm_for_type(
                code,
                document_text,
                memo,
                "" if code == "BIZ" else rag_context,
                prompt_instructions[code],
                business_fact_markdown if code == "BIZ" else None,
            )
        logger.info(
            "Analysis document=%s type=%s completed in %.2fs (%s)",
            document.document_id,
            code,
            perf_counter() - type_started_at,
            "deterministic" if code == "REQ" else "LLM",
        )
    report_started_at = perf_counter()
    responses["REPORT"] = _run_proposal_review_report(
        document_text=document_text,
        memo=memo,
        rag_context=rag_context,
        business_fact_markdown=business_fact_markdown,
        requirement_markdown=responses.get("REQ", build_requirement_markdown(requirements)),
        material_responses=responses,
    )
    logger.info(
        "Analysis document=%s type=REPORT completed in %.2fs (LLM synthesis)",
        document.document_id,
        perf_counter() - report_started_at,
    )
    for code in RESULT_TYPES:
        response = responses.get(code, "확인 필요")
        result_htmls[code] = _wrap_result_html(code, response, settings.ollama_model, is_mock=False)

    return result_htmls


def _latest_results_for_analysis(db: Session, analysis_id: int) -> dict[str, str]:
    version = (
        db.query(AnalysisVersion)
        .filter(AnalysisVersion.analysis_id == analysis_id)
        .order_by(AnalysisVersion.version_no.desc())
        .first()
    )
    if version is None:
        return {}
    return {
        item["result_type_code"]: _html_to_plain_text(item["result_html"])
        for item in get_results_for_version(db, version.analysis_version_id)
    }


def _create_reanalysis_result_htmls(
    db: Session,
    analysis: Analysis,
    document: Document,
    memo: str | None,
    reanalysis_prompt: str,
) -> dict[str, str]:
    pages = extract_pdf_text(document.file_path)
    document_text = select_analysis_context(pages, settings.analysis_max_chars)
    business_fact_markdown = _build_business_fact_markdown(_business_overview_source(pages))
    knowledge_query = f"{document.title}\n{document_text[:2000]}\n{memo or ''}\n{reanalysis_prompt}"
    project_scope = None if settings.cross_project_knowledge_enabled else document.project_id
    card_hits = search_project_knowledge_cards(
        db,
        knowledge_query,
        project_id=project_scope,
        preferred_project_id=document.project_id,
        limit=5,
    )
    card_context = build_project_card_context(card_hits, max(settings.knowledge_context_max_chars // 2, 1500))
    experience_context = build_project_experience_context(
        db,
        knowledge_query,
        project_id=project_scope,
        preferred_project_id=document.project_id,
        max_chars=max(settings.knowledge_context_max_chars // 2, 1500),
    )
    search_hits = search_knowledge(
        db,
        knowledge_query,
        project_id=project_scope,
        preferred_project_id=document.project_id,
        limit=200,
    )
    chunk_context = _build_project_rag_context(search_hits)
    rag_context = "\n\n".join(
        part
        for part in (
            f"Structured proposal experience:\n{experience_context}" if experience_context else "",
            f"Project knowledge cards:\n{card_context}" if card_context else "",
            f"Source excerpts for evidence:\n{chunk_context}" if chunk_context else "",
        )
        if part
    )
    previous_results = _latest_results_for_analysis(db, analysis.analysis_id)
    result_htmls: dict[str, str] = {}
    for code in RESULT_TYPES:
        type_started_at = perf_counter()
        response = _run_reanalysis_for_type(
            code,
            previous_results.get(code, ""),
            document_text,
            memo,
            "" if code == "BIZ" else rag_context,
            reanalysis_prompt,
            business_fact_markdown if code == "BIZ" else None,
        )
        logger.info(
            "Reanalysis document=%s type=%s completed in %.2fs (LLM, prompt-driven)",
            document.document_id,
            code,
            perf_counter() - type_started_at,
        )
        result_htmls[code] = _wrap_result_html(code, response, settings.ollama_model, is_mock=False)
    return result_htmls


def _extract_markdown_table_items(markdown: str) -> list[dict[str, str]]:
    lines = [line.strip() for line in markdown.splitlines()]
    items: list[dict[str, str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.startswith("|") or index + 1 >= len(lines) or not re.fullmatch(r"[| :\-]+", lines[index + 1]):
            index += 1
            continue
        headers = [cell.strip() for cell in line.strip("|").split("|")]
        index += 2
        while index < len(lines) and lines[index].startswith("|"):
            values = [cell.strip() for cell in lines[index].strip("|").split("|")]
            if values:
                padded = values + [""] * max(0, len(headers) - len(values))
                title = padded[0] or "항목"
                summary = " / ".join(
                    f"{header}: {value}"
                    for header, value in zip(headers[1:], padded[1:])
                    if value
                )
                items.append({"title": title[:500], "summary": summary})
            index += 1
    return items


def _persist_decision_items(db: Session, analysis_version_id: int, result_htmls: dict[str, str]) -> None:
    db.execute(text("DELETE FROM rfp_decision_items WHERE analysis_version_id = :version_id"), {"version_id": analysis_version_id})
    for code in RESULT_TYPES:
        markdown = _html_to_plain_text(result_htmls.get(code, ""))
        section_name = RESULT_LABELS.get(code, code)
        table_items = _extract_markdown_table_items(markdown)
        if not table_items and markdown:
            table_items = [{"title": section_name, "summary": markdown[:4000]}]
        for item in table_items[:100]:
            db.execute(
                text(
                    """
                    INSERT INTO rfp_decision_items (
                        analysis_version_id, section_code, section_name, item_title, item_summary, metadata_json
                    )
                    VALUES (
                        :analysis_version_id, :section_code, :section_name, :item_title, :item_summary, CAST(:metadata_json AS JSONB)
                    )
                    """
                ),
                {
                    "analysis_version_id": analysis_version_id,
                    "section_code": code,
                    "section_name": section_name,
                    "item_title": item["title"],
                    "item_summary": item.get("summary") or "",
                    "metadata_json": '{"source":"analysis_result"}',
                },
            )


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
    db.flush()
    _persist_decision_items(db, version.analysis_version_id, generated_htmls)

    # Store a source-traceable snapshot alongside the readable decision-section result.
    # This deliberately runs for every version, so a reanalysis never overwrites
    # a previous version's requirement review evidence.
    persist_requirement_workbench(db, version.analysis_version_id, document.file_path)

    search_hits = search_knowledge(
        db,
        document.title,
        project_id=None if settings.cross_project_knowledge_enabled else document.project_id,
        preferred_project_id=document.project_id,
        limit=20,
    )
    highest_score = max((float(hit["similarity_score"]) for hit in search_hits), default=0.0)
    for rank, hit in enumerate(search_hits, start=1):
        if hit.get("chunk_id"):
            # Keyword-match scores are unbounded counts, while the audit table
            # stores a normalized similarity value constrained to [0, 1].
            normalized_score = float(hit["similarity_score"]) / highest_score if highest_score else 0.0
            db.add(
                RagSearchLog(
                    analysis_id=analysis.analysis_id,
                    chunk_id=hit["chunk_id"],
                    query_text=document.title,
                    similarity_score=normalized_score,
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


def queue_analysis(db: Session, document_id: int, requested_by: int, memo: str | None = None) -> Analysis:
    document = db.get(Document, document_id)
    if document is None:
        raise ValueError("RFP 문서를 찾을 수 없습니다.")
    if document.document_type_code != "RFP":
        raise ValueError("RFP 문서만 분석할 수 있습니다.")

    analysis = Analysis(document_id=document_id, requested_by=requested_by, status="PENDING", memo=memo)
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    return analysis


def execute_queued_analysis(analysis_id: int) -> None:
    db = SessionLocal()
    try:
        analysis = db.get(Analysis, analysis_id)
        if analysis is None or analysis.status == "CANCELLED":
            return
        document = db.get(Document, analysis.document_id)
        if document is None:
            analysis.status = "FAILED"
            db.commit()
            return

        analysis.status = "IN_PROGRESS"
        analysis.error_message = None
        db.commit()
        started_at = datetime.now(UTC)
        logger.info("Analysis %s started", analysis_id)

        try:
            _create_version_with_results(
                db,
                analysis,
                "INITIAL",
                analysis.requested_by,
                document,
                analysis.memo,
                version_memo="최초 분석",
            )
            analysis.status = "COMPLETED"
            db.commit()
            elapsed = (datetime.now(UTC) - started_at).total_seconds()
            logger.info("Analysis %s completed in %.1f seconds", analysis_id, elapsed)
        except (OllamaError, Exception) as exc:
            # A failed flush leaves the session unusable until it is rolled back.
            db.rollback()
            analysis = db.get(Analysis, analysis_id)
            if analysis is None:
                raise
            analysis.status = "FAILED"
            analysis.error_message = str(exc)
            db.commit()
            elapsed = (datetime.now(UTC) - started_at).total_seconds()
            logger.exception("Analysis %s failed after %.1f seconds", analysis_id, elapsed)
            raise
    finally:
        db.close()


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


def execute_queued_reanalysis(request_id: int, version_memo: str | None = None) -> None:
    """Run a reanalysis in a dedicated session so the API can return immediately."""
    db = SessionLocal()
    try:
        request = db.get(ReanalysisRequest, request_id)
        if request is None or request.status != "PENDING":
            return
        logger.info("Reanalysis %s started", request_id)
        run_reanalysis(db, request, version_memo)
        logger.info("Reanalysis %s completed", request_id)
    except Exception as exc:
        db.rollback()
        request = db.get(ReanalysisRequest, request_id)
        if request is not None:
            request.status = "FAILED"
            analysis = db.get(Analysis, request.analysis_id)
            if analysis is not None and analysis.status != "COMPLETED":
                analysis.status = "FAILED"
                analysis.error_message = str(exc)
            db.commit()
        logger.exception("Reanalysis %s failed", request_id)
    finally:
        db.close()
def run_reanalysis(db: Session, request: ReanalysisRequest, version_memo: str | None = None) -> AnalysisVersion:
    analysis = db.get(Analysis, request.analysis_id)
    if analysis is None:
        raise ValueError("\ubd84\uc11d \uc791\uc5c5\uc744 \ucc3e\uc744 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")
    document = db.get(Document, analysis.document_id)
    if document is None:
        raise ValueError("\ubb38\uc11c\ub97c \ucc3e\uc744 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")

    analysis.status = "IN_PROGRESS"
    analysis.error_message = None
    request.status = "IN_PROGRESS"
    # Make progress visible to the separate status-request session before Ollama runs.
    db.commit()
    db.refresh(request)

    try:
        result_htmls = _create_reanalysis_result_htmls(
            db,
            analysis,
            document,
            analysis.memo,
            request.reason,
        )
        version = _create_version_with_results(
            db,
            analysis,
            "REANALYSIS",
            request.requested_by,
            document,
            analysis.memo,
            result_htmls=result_htmls,
            change_reason=request.reason,
            version_memo=version_memo or "\uc7ac\ubd84\uc11d \uacb0\uacfc",
        )
        analysis.status = "COMPLETED"
        request.status = "COMPLETED"
        db.commit()
    except Exception as exc:
        db.rollback()
        analysis = db.get(Analysis, request.analysis_id)
        request = db.get(ReanalysisRequest, request.request_id)
        if analysis is None or request is None:
            raise
        analysis.status = "FAILED"
        analysis.error_message = str(exc)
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


def get_knowledge_evidence_for_version(db: Session, analysis_version_id: int) -> list[dict]:
    try:
        version = db.get(AnalysisVersion, analysis_version_id)
        if version is None:
            return []
        stmt = (
            select(RagSearchLog, KnowledgeChunk, Document, Project)
            .join(KnowledgeChunk, KnowledgeChunk.chunk_id == RagSearchLog.chunk_id)
            .join(Document, Document.document_id == KnowledgeChunk.document_id)
            .join(Project, Project.project_id == Document.project_id)
            .where(RagSearchLog.analysis_id == version.analysis_id)
            .order_by(RagSearchLog.rank_no.asc())
        )
        rows = db.execute(stmt).all()
    except Exception:
        logger.exception("Failed to load knowledge evidence for analysis_version_id=%s", analysis_version_id)
        return []

    evidence: list[dict] = []
    seen: set[int] = set()
    for log, chunk, document, project in rows:
        chunk_id = int(chunk.chunk_id)
        if chunk_id in seen:
            continue
        seen.add(chunk_id)
        evidence.append(
            {
                "rank_no": int(log.rank_no or len(evidence) + 1),
                "similarity_score": float(log.similarity_score) if log.similarity_score is not None else None,
                "source_type": "지식 청크",
                "source_project_id": project.project_id,
                "source_project_name": project.project_name,
                "source_document_id": document.document_id,
                "source_document_name": document.original_file_name or document.title or f"문서 #{document.document_id}",
                "chunk_id": chunk_id,
                "chunk_no": chunk.chunk_no,
                "page_no": chunk.page_no,
                "section_title": chunk.section_title,
                "evidence_text": (chunk.chunk_text or "")[:900],
                "used_in_section": "분석 프롬프트 RAG 근거",
            }
        )
        if len(evidence) >= 20:
            break
    return evidence
