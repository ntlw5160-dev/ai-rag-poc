"""Deterministic RFP requirement extraction and workbench persistence.

LLM summaries are useful for reading, but they cannot be the source of truth for
an RFP response matrix.  This module keeps every extracted requirement connected
to the original PDF page and stores the review fields separately from the prose
analysis result.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.services.pdf_service import extract_pdf_text

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models import RfpRequirement


REQUIREMENT_HEADER = re.compile(
    r"요구\s*사항\s*(?:번호|ID)\s*[:：]?\s*"
    r"(?P<code>[A-Za-z가-힣]{2,}(?:\s*-\s*[A-Za-z0-9가-힣]+){1,3})",
    re.IGNORECASE,
)
PAGE_MARKER = re.compile(r"\[\[PAGE:(\d+)\]\]")
_FIELD_BOUNDARY = r"(?=(?:요구\s*사항\s*)?(?:번호|ID|분류|명칭|명|이름|정의|(?:상세\s*)?내용|산출\s*정보)\s*[:：]?|\[\[PAGE:|\Z)"

CATEGORY_NAMES = {
    "SFR": "기능 요구사항",
    "PER": "성능 요구사항",
    "SIR": "인터페이스 요구사항",
    "SER": "보안 요구사항",
    "QUR": "품질 요구사항",
    "PSR": "프로젝트지원 요구사항",
}


def _clean(text: str) -> str:
    text = re.sub(r"\[\[PAGE:\d+\]\]", " ", text.replace("\x00", " "))
    return re.sub(r"\s+", " ", text).strip()


def _page_at(text: str, position: int) -> int:
    markers = list(PAGE_MARKER.finditer(text, 0, position + 1))
    return int(markers[-1].group(1)) if markers else 1


def _section(body: str, start_label: str, end_labels: tuple[str, ...]) -> str:
    start = body.find(start_label)
    if start < 0:
        return ""
    text = body[start + len(start_label) :]
    end_positions = [text.find(label) for label in end_labels if text.find(label) >= 0]
    if end_positions:
        text = text[: min(end_positions)]
    return _clean(text)


def _conditions(body: str, detail: str) -> list[str]:
    """Keep source phrases; do not attempt to turn requirements into invented specs."""
    candidates = re.split(r"(?:▪|\n|\s+-\s+)", body)
    items: list[str] = []
    for candidate in candidates:
        cleaned = _clean(candidate)
        if len(cleaned) < 12 or cleaned.startswith("요구사항번호"):
            continue
        if cleaned not in items:
            items.append(cleaned[:500])
        if len(items) == 12:
            break
    return items or ([detail[:500]] if detail else [])


def _field(body: str, labels: str) -> str:
    match = re.search(
        rf"(?:요구\s*사항\s*)?(?:{labels})\s*[:：]?\s*(.*?){_FIELD_BOUNDARY}",
        body,
        re.DOTALL | re.IGNORECASE,
    )
    return _clean(match.group(1)) if match else ""


def _category_from_code(code: str) -> str:
    return code.split("-", 1)[0].strip()[:20]


def _normalize_category(raw_category: str, code: str) -> str:
    """Store only the requirement category, never copied requirement body text."""
    fallback = _category_from_code(code)
    category = _clean(raw_category)
    if not category:
        return fallback

    category = re.sub(r"\s*요구\s*사항\s*$", " 요구사항", category).strip()
    if len(category) <= 20 and not re.search(r"[。.;]|제\d+조|본\s*사업|대상\s*정보|개인정보|문서|시스템|프로그램", category):
        return category
    return fallback


def extract_rfp_requirements(file_path: str) -> list[dict]:
    """Extract requirement records from Korean and English-style RFP layouts."""
    pages = extract_pdf_text(file_path)
    source = "\n".join(f"[[PAGE:{page_no}]]\n{text}" for page_no, text in pages)
    matches = list(REQUIREMENT_HEADER.finditer(source))
    requirements: list[dict] = []

    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(source)
        if index + 1 == len(matches):
            # The last requirement is followed by the proposal guide and forms,
            # not another requirement header. Do not attach those pages to it.
            section_break = re.search(r"(?:Ⅲ|III)\s*제안\s*안내", source[match.end() :])
            if section_break:
                end = match.end() + section_break.start()

        body = source[match.start() : end]
        code = re.sub(r"\s*-\s*", "-", match.group("code").strip())
        category = _normalize_category(_field(body, "분류"), code)
        title = _field(body, "명칭|명|이름")
        definition = _field(body, "정의")
        detail = _field(body, "(?:상세\s*)?내용") or definition
        start_page = _page_at(source, match.start())
        end_page = _page_at(source, max(match.start(), end - 1))

        requirements.append(
            {
                "requirement_code": code,
                "requirement_category": category,
                "category_name": CATEGORY_NAMES.get(category, category),
                "requirement_name": title or code,
                "requirement_definition": definition,
                "requirement_text": detail or _clean(body),
                "mandatory_conditions": _conditions(body, detail),
                "source_page_start": start_page,
                "source_page_end": end_page,
                "source_anchor": f"PDF p.{start_page}" + (f"-{end_page}" if end_page != start_page else ""),
                "source_excerpt": _clean(body)[:6000],
            }
        )
    return _deduplicate_requirements(requirements)


def _deduplicate_requirements(requirements: list[dict]) -> list[dict]:
    """Keep one row per requirement code while preserving useful repeated text."""
    merged: dict[str, dict] = {}
    for item in requirements:
        code = item["requirement_code"]
        if code not in merged:
            merged[code] = item
            continue

        existing = merged[code]
        for field in ("requirement_definition", "requirement_text", "source_excerpt"):
            current = (existing.get(field) or "").strip()
            incoming = (item.get(field) or "").strip()
            if incoming and incoming not in current:
                existing[field] = (current + "\n" + incoming).strip() if current else incoming

        existing["source_page_start"] = min(existing["source_page_start"], item["source_page_start"])
        existing["source_page_end"] = max(existing["source_page_end"], item["source_page_end"])
        existing["source_anchor"] = f"PDF p.{existing['source_page_start']}-{existing['source_page_end']}"
        existing["mandatory_conditions"] = list(
            dict.fromkeys(existing.get("mandatory_conditions", []) + item.get("mandatory_conditions", []))
        )
    return list(merged.values())


def build_requirement_markdown(requirements: list[dict]) -> str:
    if not requirements:
        return "원문에서 요구사항 ID를 추출하지 못했습니다. PDF 텍스트 추출 결과를 확인하세요."

    lines = ["원문에서 추출한 요구사항입니다. 세부 근거와 검토 상태는 요구사항 대응 워크벤치에서 관리하세요."]
    categories: dict[str, list[dict]] = {}
    for requirement in requirements:
        categories.setdefault(requirement["requirement_category"], []).append(requirement)

    for category, items in categories.items():
        lines.extend(["", f"### {CATEGORY_NAMES.get(category, category)}", "| ID | 요구사항 | 원문 근거 |", "|---|---|---|"])
        for item in items:
            summary = item["requirement_definition"] or item["requirement_text"]
            summary = _clean(summary).replace("|", "\\|")[:240]
            lines.append(f"| {item['requirement_code']} | {item['requirement_name']} | {summary} ({item['source_anchor']}) |")
    return "\n".join(lines)


def _add_checklist_items(db: Session, analysis_version_id: int, pages: list[tuple[int, str]]) -> None:
    from app.models import BidChecklistItem

    patterns = (
        ("SUBMISSION", "제출·작성", ("제출", "제안서", "서식")),
        ("EVALUATION", "평가·시연", ("평가", "시연", "발표")),
        ("SECURITY", "보안·계약", ("보안", "하도급", "폐기", "반납")),
        ("SCHEDULE", "일정·기간", ("일정", "기한", "계약일")),
    )
    seen: set[tuple[str, int]] = set()
    for page_no, page_text in pages:
        compact = _clean(page_text)
        for item_type, title, keywords in patterns:
            if (item_type, page_no) in seen or not any(keyword in compact for keyword in keywords):
                continue
            seen.add((item_type, page_no))
            db.add(
                BidChecklistItem(
                    analysis_version_id=analysis_version_id,
                    item_type=item_type,
                    item_name=f"{title} 확인 (p.{page_no})",
                    item_description=compact[:1200],
                    source_page_no=page_no,
                    source_anchor=f"PDF p.{page_no}",
                    is_required=True,
                )
            )


def _add_detected_issues(db: Session, analysis_version_id: int, pages: list[tuple[int, str]]) -> None:
    from app.models import RfpIssue

    source = "\n".join(f"[[PAGE:{page_no}]] {text}" for page_no, text in pages)
    rules = (
        (
            "기간 표현 불일치 확인",
            "365일" in source and "30일" in source,
            "RFP에 365일과 30일 기간 표현이 함께 발견되었습니다. 계약기간, 구축기간, 영향평가 작성값의 관계를 발주처 질의 또는 제안서 전제로 확인하세요.",
            "HIGH",
        ),
        (
            "현장 시연 준비",
            "현장 시연" in source,
            "평가 시 현장 시연으로 기능 구현과 정상 동작을 입증해야 하는 조건이 있습니다. 제안 기능과 시연 시나리오를 1:1로 연결하세요.",
            "HIGH",
        ),
        (
            "하도급 제한",
            "하도급을 불허" in source,
            "하도급 불허 조건이 발견되었습니다. 참여 인력·외부 솔루션 계약 구조를 사전에 검토하세요.",
            "HIGH",
        ),
    )
    for title, matched, description, severity in rules:
        if matched:
            db.add(
                RfpIssue(
                    analysis_version_id=analysis_version_id,
                    issue_type="RISK",
                    title=title,
                    description=description,
                    severity=severity,
                    source_anchor="RFP 원문 자동 점검",
                    status="OPEN",
                )
            )


def persist_requirement_workbench(db: Session, analysis_version_id: int, file_path: str) -> int:
    """Create a fresh, auditable workbench snapshot for an analysis version."""
    from sqlalchemy import delete, select

    from app.models import BidChecklistItem, RequirementEvidence, RfpIssue, RfpRequirement

    requirements = extract_rfp_requirements(file_path)
    pages = extract_pdf_text(file_path)

    existing_requirement_ids = select(RfpRequirement.rfp_requirement_id).where(
        RfpRequirement.analysis_version_id == analysis_version_id
    )
    db.execute(
        delete(RequirementEvidence).where(
            RequirementEvidence.rfp_requirement_id.in_(existing_requirement_ids)
        )
    )
    db.execute(delete(RfpRequirement).where(RfpRequirement.analysis_version_id == analysis_version_id))
    db.execute(delete(BidChecklistItem).where(BidChecklistItem.analysis_version_id == analysis_version_id))
    db.execute(delete(RfpIssue).where(RfpIssue.analysis_version_id == analysis_version_id))
    db.flush()

    seen_codes: set[str] = set()
    for item in requirements:
        if item["requirement_code"] in seen_codes:
            continue
        seen_codes.add(item["requirement_code"])
        requirement = RfpRequirement(
            analysis_version_id=analysis_version_id,
            requirement_code=item["requirement_code"],
            requirement_category=_normalize_category(item["requirement_category"], item["requirement_code"]),
            requirement_name=item["requirement_name"],
            requirement_definition=item["requirement_definition"] or None,
            requirement_text=item["requirement_text"],
            mandatory_conditions_json=item["mandatory_conditions"],
            source_page_start=item["source_page_start"],
            source_page_end=item["source_page_end"],
            source_anchor=item["source_anchor"],
        )
        db.add(requirement)
        db.flush()
        db.add(
            RequirementEvidence(
                rfp_requirement_id=requirement.rfp_requirement_id,
                evidence_type="REQUIREMENT",
                page_no=item["source_page_start"],
                excerpt=item["source_excerpt"],
                source_anchor=item["source_anchor"],
            )
        )

    _add_checklist_items(db, analysis_version_id, pages)
    _add_detected_issues(db, analysis_version_id, pages)
    return len(requirements)


def mark_requirement_reviewed(requirement: "RfpRequirement", user_id: int) -> None:
    requirement.reviewed_by = user_id
    requirement.reviewed_at = datetime.now(UTC)
