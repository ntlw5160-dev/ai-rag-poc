"""Deterministic RFP requirement extraction and workbench persistence.

LLM summaries are useful for reading, but they cannot be the source of truth for
an RFP response matrix.  This module keeps every extracted requirement connected
to the original PDF page and stores the review fields separately from the prose
analysis result.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.services.pdf_service import extract_pdf_text

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models import RfpRequirement


REQUIREMENT_HEADER = re.compile(
    r"(?:요구\s*사항\s*)?(?:고유\s*번호|식별\s*번호)\s*[:：]?\s*"
    r"(?P<code>[A-Z]{2,5}\s*-\s*\d{2,4})",
    re.IGNORECASE,
)
REQUIREMENT_CODE = re.compile(
    r"(?P<code>\b[A-Z]{2,5}\s*-\s*\d{2,4}\b)",
    re.IGNORECASE,
)
FALSE_REQUIREMENT_PREFIXES = {
    "AES",
    "ARIA",
    "DES",
    "RSA",
    "SHA",
    "SSL",
    "TLS",
}
PAGE_MARKER = re.compile(r"\[\[PAGE:(\d+)\]\]")
_FIELD_BOUNDARY = (
    r"(?=(?:요구\s*사항\s*)?(?:고유\s*번호|식별\s*번호|분류|명칭|명|이름|정의|상세\s*설명|세부\s*내용|"
    r"(?:상세\s*)?내용|산출\s*정보)\s*[:：]?|\[\[PAGE:|\Z)"
)

CATEGORY_NAMES = {
    "ECR": "시스템요구사항(장비)",
    "FUN": "기능요구사항",
    "INT": "인터페이스요구사항",
    "DAR": "데이터요구사항",
    "TER": "테스트요구사항",
    "SFR": "기능 요구사항",
    "PER": "성능 요구사항",
    "SIR": "인터페이스 요구사항",
    "SER": "보안 요구사항",
    "QUR": "품질 요구사항",
    "PSR": "프로젝트지원 요구사항",
    "PMR": "프로젝트관리 요구사항",
    "MPR": "유지관리 수행 요구사항",
    "MHR": "유지관리 인력 요구사항",
    "COR": "제약사항",
    "GEN": "일반 요구사항",
}

FALLBACK_REQUIREMENT_KEYWORDS = (
    "요구", "필수", "하여야", "해야", "구축", "운영", "유지보수", "제공", "지원", "준수",
    "제출", "연계", "개선", "설치", "관리", "보안", "성능", "기능", "장비", "시스템",
)
FALLBACK_EXCLUDE_KEYWORDS = (
    "제안서 작성", "작성 팁", "평가", "배점", "결론", "신뢰성 강조", "실적 증명", "가격 구조",
    "협상 가능성", "우수한 평가", "목차", "서식", "붙임", "별지",
)


def _clean(text: str) -> str:
    text = re.sub(r"\[\[PAGE:\d+\]\]", " ", text.replace("\x00", " "))
    return re.sub(r"\s+", " ", text).strip()


def _analysis_cell_text(text: str, *, summarize_over: int = 1200, max_points: int = 10) -> str:
    """Format requirement text for the LLM prompt without cutting mid-sentence.

    The database keeps the full extracted text.  This prompt-facing formatter
    keeps short values as-is, and turns long values into a deterministic
    sentence/bullet summary so the model sees the substance instead of a raw
    character slice.
    """
    cleaned = _clean(text)
    if not cleaned:
        return ""
    if len(cleaned) <= summarize_over:
        return cleaned.replace("|", "\\|")

    parts = re.split(
        r"(?:\s*[○◦ㆍ•▪]\s+|\s*-\s+|\s*\d+[.)]\s+|(?<=[.!?。])\s+|(?<=[다요함음됨])\.\s*)",
        cleaned,
    )
    points: list[str] = []
    for part in parts:
        point = _strip_field_labels(part)
        if len(point) < 8:
            continue
        if point in points:
            continue
        points.append(point)
        if len(points) >= max_points:
            break

    if not points:
        return cleaned.replace("|", "\\|")
    return ("요약(원문 세부내용 기준): " + " / ".join(points)).replace("|", "\\|")


def _split_text_and_markdown_tables(text: str) -> tuple[str, str]:
    marker = "#### 원문 표 요약"
    if marker not in text:
        return text, ""
    before, after = text.split(marker, 1)
    return before.strip(), (marker + after).strip()


def _requirement_detail_markdown(text: str) -> str:
    body, tables = _split_text_and_markdown_tables(text or "")
    body_summary = _analysis_cell_text(body, summarize_over=1200, max_points=10)
    if tables:
        return "\n\n".join(part for part in [body_summary, tables] if part)
    return body_summary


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


def _strip_field_labels(text: str) -> str:
    text = re.sub(
        r"^(?:요구\s*사항\s*)?(?:고유\s*번호|식별\s*번호|분류|명칭|명|이름|정의|상세\s*설명|세부\s*내용)\s*[:：]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    return _clean(text)


def _category_from_code(code: str) -> str:
    return code.split("-", 1)[0].strip().upper()[:20]


def _is_false_requirement_prefix(code_or_category: str) -> bool:
    return _category_from_code(code_or_category) in FALSE_REQUIREMENT_PREFIXES


def _filter_false_requirement_items(requirements: list[dict]) -> list[dict]:
    return [
        item
        for item in requirements
        if not _is_false_requirement_prefix(item.get("requirement_code", ""))
        and not _is_false_requirement_prefix(item.get("requirement_category", ""))
    ]


def _normalize_category(raw_category: str, code: str) -> str:
    """Store the code prefix as the category so summary counts match the RFP table.

    Some RFP PDFs have extraction/order mistakes in the "요구사항 분류" cell.  The
    requirement code itself is the authoritative category signal: PMR-006 must be
    counted as PMR even if the extracted classification text contains "(MHR)".
    """
    fallback = _category_from_code(code)
    return fallback


def _looks_like_requirement_summary_row(row_text: str) -> bool:
    """Accept only real requirement-summary rows, not arbitrary acronyms.

    Summary tables use rows like "Equipment Composition Requirement (ECR)" or
    "...요구사항(ECR)".  Technical terms such as AES can also appear in
    parentheses elsewhere in the RFP, so the row must explicitly look like a
    requirement category row.
    """
    normalized = _clean(row_text)
    return bool(
        re.search(r"\bRequirement\b", normalized, re.IGNORECASE)
        or "\uc694\uad6c\uc0ac\ud56d" in normalized
        or re.search(r"\uc694\s*\uad6c\s*\uc0ac\s*\ud56d", normalized)
    )


def _extract_requirement_summary_rows_from_tables(file_path: str) -> list[dict]:
    """Read requirement summary rows from PDF table structure when available."""
    try:
        import pdfplumber
    except ImportError:
        return []

    rows: list[dict] = []
    seen: set[str] = set()
    try:
        with pdfplumber.open(file_path) as pdf:
            for page_no, page in enumerate(pdf.pages, start=1):
                try:
                    tables = page.extract_tables() or []
                except Exception:
                    continue
                for table in tables:
                    table_text = _clean(" ".join(str(cell or "") for raw_row in (table or []) for cell in raw_row))
                    if not re.search(r"요구\s*사항\s*구분|요구\s*사항\s*설명|개\s*수|합\s*계", table_text):
                        continue
                    for raw_row in table or []:
                        cells = [_clean(str(cell or "")) for cell in raw_row]
                        row_text = " ".join(cell for cell in cells if cell)
                        match = re.search(r"\(\s*(?P<korean>[^()\-\d]{1,40})\s*-\s*(?P<code>[A-Z]{2,5})\s*\)", row_text)
                        if not match:
                            continue
                        if not _looks_like_requirement_summary_row(row_text):
                            continue
                        code = match.group("code").upper()
                        if _is_false_requirement_prefix(code):
                            continue
                        if code in seen:
                            continue
                        count = None
                        for cell in reversed(cells):
                            count_match = re.fullmatch(r"\d{1,3}", cell)
                            if count_match:
                                count = int(cell)
                                break
                        if count is None:
                            count_values = [int(value) for value in re.findall(r"\b\d{1,3}\b", row_text)]
                            count = count_values[-1] if count_values else None
                        if count is None:
                            continue

                        label = cells[0] if cells else ""
                        description = cells[1] if len(cells) > 1 else ""
                        if not label:
                            prefix = row_text[max(0, match.start() - 50) : match.start()]
                            label_match = re.search(r"([가-힣A-Za-z\s]{2,40}(?:요구사항|제약사항))\s*$", prefix)
                            label = _clean(label_match.group(1)) if label_match else f"{_clean(match.group('korean'))} 요구사항"
                        rows.append(
                            {
                                "code": code,
                                "label": label,
                                "korean": _clean(match.group("korean")),
                                "description": description[:1000],
                                "count": count,
                                "page_no": page_no,
                            }
                        )
                        seen.add(code)
    except Exception:
        return rows
    return rows


def _extract_requirement_summary_rows_from_text(pages: list[tuple[int, str]]) -> list[dict]:
    """Read the RFP's own requirement summary table.

    Many RFPs define their requirement taxonomy in a "요구사항 총괄표" table.
    That table is more authoritative for category totals than ad-hoc code
    matches found later in product names or prose.
    """
    rows: list[dict] = []
    seen: set[str] = set()
    for page_no, text in pages:
        if not re.search(r"\(\s*[^()\-\d]{1,40}\s*-\s*[A-Z]{2,5}\s*\)", text):
            continue
        compact = _clean(text)
        summary_positions = [pos for pos in (compact.find("요구사항 총괄표"), compact.find("요구사항")) if pos >= 0]
        window_start = min(summary_positions) if summary_positions else 0
        window = compact[window_start : window_start + 6000] if window_start >= 0 else compact[:6000]
        header_pattern = re.compile(
            r"\(\s*(?P<korean>[^()\-\d]{1,40})\s*-\s*(?P<code>[A-Z]{2,5})\s*\)",
            re.DOTALL,
        )
        headers = list(header_pattern.finditer(window))
        for index, match in enumerate(headers):
            code = match.group("code").upper()
            if _is_false_requirement_prefix(code):
                continue
            if code in seen:
                continue
            end = headers[index + 1].start() if index + 1 < len(headers) else len(window)
            row_context = window[max(0, match.start() - 120) : min(len(window), end)]
            if not _looks_like_requirement_summary_row(row_context):
                continue
            segment = window[match.end() : end]
            if index + 1 == len(headers):
                total_match = re.search(r"합\s*계", segment)
                if total_match:
                    segment = segment[: total_match.start()]
            counts = [int(value) for value in re.findall(r"\b\d{1,3}\b", segment)]
            if not counts:
                continue
            count = counts[0] if index + 1 == len(headers) else counts[-1]
            description = _clean(re.sub(r"\b\d{1,3}\b\s*$", "", segment))
            description = re.sub(r"\s*\|\s*", " ", description)
            prefix = window[max(0, match.start() - 50) : match.start()]
            label_match = re.search(r"([가-힣A-Za-z\s]{2,40}(?:요구사항|제약사항))\s*$", prefix)
            label = _clean(label_match.group(1)) if label_match else f"{_clean(match.group('korean'))} 요구사항"
            label = re.sub(r"^(?:요구사항\s*구분|요구사항\s*설명|개수)\s*", "", label).strip()
            rows.append(
                {
                    "code": code,
                    "label": label,
                    "korean": _clean(match.group("korean")),
                    "description": description[:1000],
                    "count": count,
                    "page_no": page_no,
                }
            )
            seen.add(code)
    return rows


def _extract_requirement_summary_rows(file_path: str, pages: list[tuple[int, str]]) -> list[dict]:
    table_rows = _extract_requirement_summary_rows_from_tables(file_path)
    return table_rows or _extract_requirement_summary_rows_from_text(pages)


def _table_rows(table: object) -> list[list[str]]:
    try:
        raw_rows = table.extract()  # pdfplumber Table object
    except AttributeError:
        raw_rows = table
    except Exception:
        raw_rows = []
    return [[_clean(str(cell or "")) for cell in raw_row] for raw_row in (raw_rows or [])]


def _table_text(rows: list[list[str]]) -> str:
    return "\n".join(" ".join(cell for cell in row if cell) for row in rows)


def _bbox_inside(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> bool:
    return inner[0] >= outer[0] and inner[1] >= outer[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _markdown_cell(value: str) -> str:
    return _clean(value).replace("|", "\\|").replace("\n", "<br>")


def _html_cell(value: str) -> str:
    return html.escape(_clean(value)).replace("\n", "<br>")


def _table_to_html(rows: list[list[str]]) -> str:
    rows = [[_html_cell(cell) for cell in row] for row in rows if any(_clean(cell) for cell in row)]
    if not rows:
        return ""
    max_cols = max(len(row) for row in rows)
    normalized = [row + [""] * (max_cols - len(row)) for row in rows]
    header = normalized[0]
    body = normalized[1:] or [[""] * max_cols]
    header_html = "".join(f"<th>{cell}</th>" for cell in header)
    body_html = "\n".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in body
    )
    return (
        '<table class="requirement-embedded-table">'
        f"<thead><tr>{header_html}</tr></thead>"
        f"<tbody>{body_html}</tbody>"
        "</table>"
    )


def _table_to_markdown(rows: list[list[str]]) -> str:
    rows = [[_markdown_cell(cell) for cell in row] for row in rows if any(_clean(cell) for cell in row)]
    if not rows:
        return ""
    max_cols = max(len(row) for row in rows)
    normalized = [row + [""] * (max_cols - len(row)) for row in rows]
    header = normalized[0]
    body = normalized[1:] or [[""] * max_cols]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(lines)


def _is_embedded_detail_table(rows: list[list[str]]) -> bool:
    text = _table_text(rows)
    if not rows or REQUIREMENT_CODE.search(text):
        return False
    if re.search(r"요구\s*사항\s*명칭|요구\s*사항\s*분류|정\s*의", text):
        return False
    return bool(re.search(r"\b구분\b|장비\s*수량|세부\s*요구\s*사항|수량|합계", text))


def _requirement_code_from_detail_table(rows: list[list[str]]) -> str:
    """Return a requirement ID only when it appears in the table's ID position.

    Product names and security algorithms can look like requirement IDs
    (for example AES-256).  Treating every ``[A-Z]-number`` token as a
    requirement code creates bogus categories such as AES.  A valid detail
    table code must be either the first header cell/row value or the value next
    to a requirement-number label.
    """
    for row_index, row in enumerate(rows[:3]):
        cells = [cell for cell in row if cell]
        if not cells:
            continue
        for cell in cells:
            match = REQUIREMENT_CODE.fullmatch(cell)
            if match and (row_index == 0 or len(cells) <= 2):
                return re.sub(r"\s*-\s*", "-", match.group("code").upper())
        row_text = " ".join(cells)
        if re.search(r"(?:요구\s*사항\s*)?(?:고유\s*번호|식별\s*번호)", row_text):
            match = REQUIREMENT_CODE.search(row_text)
            if match:
                return re.sub(r"\s*-\s*", "-", match.group("code").upper())
    return ""


def _is_label_cell(value: str) -> bool:
    return bool(
        re.fullmatch(
            r"(?:요구\s*사항\s*)?(?:고유\s*번호|식별\s*번호|분류|명칭|명|이름|정의|상세\s*설명|세부\s*내용|내용)",
            _clean(value),
            flags=re.IGNORECASE,
        )
    )


def _row_value_after_label(cells: list[str], label_pattern: str) -> str:
    for index, cell in enumerate(cells):
        if re.search(label_pattern, cell, re.IGNORECASE):
            values = [
                value
                for value in cells[index + 1 :]
                if value and not _is_label_cell(value) and not REQUIREMENT_CODE.fullmatch(value)
            ]
            if values:
                return _clean(" ".join(values))
            value = re.sub(label_pattern, "", cell, flags=re.IGNORECASE)
            return _clean(value)
    joined = " ".join(cells)
    match = re.search(rf"{label_pattern}\s*[:：]?\s*(.+)", joined, re.IGNORECASE)
    return _clean(match.group(1)) if match else ""


def _extract_requirement_detail_rows_from_tables(file_path: str, allowed_codes: set[str]) -> list[dict]:
    """Extract requirement detail tables before using free-text regex.

    RFP detail pages usually render each requirement as a small table:
    code row -> requirement name -> category -> definition -> detail bullets.
    The previous free-text scanner could accidentally start from summary/list
    tables, causing names, definitions and detail text to be shifted.  This
    table-first extractor keeps the original cells aligned.
    """
    try:
        import pdfplumber
    except ImportError:
        return []

    requirements: list[dict] = []
    seen_codes: set[str] = set()
    try:
        with pdfplumber.open(file_path) as pdf:
            for page_no, page in enumerate(pdf.pages, start=1):
                try:
                    tables = page.find_tables() or []
                except Exception:
                    tables = []
                if not tables:
                    try:
                        tables = page.extract_tables() or []
                    except Exception:
                        continue
                for table in tables:
                    rows = _table_rows(table)
                    table_text = _table_text(rows)
                    if not re.search(r"요구\s*사항\s*명칭|세부\s*내용|요구\s*사항\s*상세\s*설명", table_text):
                        continue
                    code = _requirement_code_from_detail_table(rows)
                    if not code:
                        continue
                    category = _category_from_code(code)
                    if allowed_codes and category not in allowed_codes:
                        continue
                    if code in seen_codes:
                        continue

                    title = ""
                    raw_category = ""
                    definition = ""
                    detail_parts: list[str] = []
                    embedded_tables: list[str] = []

                    for row in rows:
                        row_text = " ".join(cell for cell in row if cell)
                        if not title and re.search(r"요구\s*사항\s*명칭|요구\s*사항\s*명\b|명칭", row_text):
                            title = _row_value_after_label(row, r"(?:요구\s*사항\s*)?(?:명칭|명|이름)")
                        if not raw_category and re.search(r"요구\s*사항\s*분류|분류", row_text):
                            raw_category = _row_value_after_label(row, r"(?:요구\s*사항\s*)?분류")
                        if not definition and re.search(r"\b정의\b|정\s*의", row_text):
                            definition = _row_value_after_label(row, r"정\s*의")
                        if re.search(r"세부\s*내용", row_text) or (
                            re.search(r"상세\s*설명", row_text) and not re.search(r"정\s*의", row_text)
                        ):
                            value = _row_value_after_label(row, r"(?:요구\s*사항\s*)?(?:상세\s*설명|세부\s*내용|내용)")
                            if not value:
                                # Common shape: ["요구사항 상세설명", "세부내용", "○ ..."]
                                for cell_index, cell in enumerate(row):
                                    if re.search(r"세부\s*내용|상세\s*설명", cell):
                                        value = _clean(
                                            " ".join(
                                                part
                                                for part in row[cell_index + 1 :]
                                                if part and not _is_label_cell(part)
                                            )
                                        )
                                        break
                            if value:
                                detail_parts.append(value)

                    # Some PDFs put detail bullet cells on following rows below
                    # the "세부내용" row, with the first columns blank.
                    in_detail_area = False
                    for row in rows:
                        row_text = " ".join(cell for cell in row if cell)
                        if re.search(r"세부\s*내용", row_text):
                            in_detail_area = True
                            continue
                        if in_detail_area and not re.search(r"요구\s*사항\s*명칭|요구\s*사항\s*분류|정\s*의", row_text):
                            values = [cell for cell in row if cell and not _is_label_cell(cell)]
                            if values:
                                detail_parts.append(" ".join(values))

                    table_bbox = getattr(table, "bbox", None)
                    if table_bbox:
                        for candidate in tables:
                            if candidate is table:
                                continue
                            candidate_bbox = getattr(candidate, "bbox", None)
                            if not candidate_bbox or not _bbox_inside(candidate_bbox, table_bbox):
                                continue
                            candidate_rows = _table_rows(candidate)
                            if not _is_embedded_detail_table(candidate_rows):
                                continue
                            table_html = _table_to_html(candidate_rows)
                            if table_html and table_html not in embedded_tables:
                                embedded_tables.append(table_html)

                    title = _strip_field_labels(title)
                    definition = _strip_field_labels(definition)
                    detail = _clean(" ".join(dict.fromkeys(_strip_field_labels(part) for part in detail_parts if part)))
                    if embedded_tables:
                        table_section = "\n\n#### 원문 표 요약\n\n" + "\n\n".join(embedded_tables)
                        detail = (detail + table_section).strip() if detail else table_section.strip()

                    if not title and not definition and not detail:
                        continue
                    if not title:
                        title = code
                    if not definition and detail:
                        first_sentence = re.split(r"(?:[○◦ㆍ•▪]\s+|-\s+)", detail, maxsplit=1)[0]
                        definition = _clean(first_sentence)[:300]

                    source_excerpt = _clean(table_text)
                    requirements.append(
                        {
                            "requirement_code": code,
                            "requirement_category": category,
                            "category_name": raw_category or CATEGORY_NAMES.get(category, category),
                            "requirement_name": title,
                            "requirement_definition": definition,
                            "requirement_text": detail or definition,
                            "mandatory_conditions": _conditions(table_text, detail or definition),
                            "source_page_start": page_no,
                            "source_page_end": page_no,
                            "source_anchor": f"PDF p.{page_no}",
                            "source_excerpt": source_excerpt[:6000],
                        }
                    )
                    seen_codes.add(code)
    except Exception:
        return []
    return requirements


def _allowed_summary_codes(summary_rows: list[dict]) -> set[str]:
    return {row["code"] for row in summary_rows if row.get("code") and not _is_false_requirement_prefix(row["code"])}


def _filter_to_summary_categories(requirements: list[dict], summary_rows: list[dict]) -> list[dict]:
    allowed = _allowed_summary_codes(summary_rows)
    if not allowed:
        return requirements
    return [
        item
        for item in requirements
        if _category_from_code(item.get("requirement_code", "")) in allowed
        and not _is_false_requirement_prefix(item.get("requirement_code", ""))
    ]


def _cap_summary_category_counts(requirements: list[dict], summary_rows: list[dict]) -> list[dict]:
    if not summary_rows:
        return requirements
    limits = {row["code"]: int(row["count"]) for row in summary_rows}
    used: dict[str, int] = {}
    capped: list[dict] = []
    for item in sorted(requirements, key=lambda value: value.get("requirement_code", "")):
        category = _category_from_code(item.get("requirement_code", ""))
        limit = limits.get(category)
        if limit is None:
            continue
        current = used.get(category, 0)
        if current >= limit:
            continue
        capped.append(item)
        used[category] = current + 1
    return capped


def _backfill_summary_placeholders(requirements: list[dict], summary_rows: list[dict]) -> list[dict]:
    """Keep summary counts honest without inventing detailed requirement text."""
    if not summary_rows:
        return requirements

    existing_codes = {item["requirement_code"] for item in requirements}
    by_category: dict[str, int] = {}
    for item in requirements:
        category = _category_from_code(item["requirement_code"])
        by_category[category] = by_category.get(category, 0) + 1

    output = list(requirements)
    for row in summary_rows:
        category = row["code"]
        if _is_false_requirement_prefix(category):
            continue
        missing = max(0, int(row["count"]) - by_category.get(category, 0))
        if missing <= 0:
            continue
        next_no = 1
        for _ in range(missing):
            while f"{category}-{next_no:03d}" in existing_codes:
                next_no += 1
            code = f"{category}-{next_no:03d}"
            existing_codes.add(code)
            output.append(
                {
                    "requirement_code": code,
                    "requirement_category": category,
                    "category_name": row.get("label") or CATEGORY_NAMES.get(category, category),
                    "requirement_name": "총괄표 기준 상세 미추출 요구사항",
                    "requirement_definition": row.get("description") or "",
                    "requirement_text": (
                        "원문 요구사항 총괄표에는 이 분류의 요구사항이 "
                        f"{row['count']}개로 명시되어 있으나, PDF 상세표 텍스트 추출에서 "
                        "개별 요구사항 ID/세부내용을 안정적으로 복원하지 못했습니다. "
                        "랜덤 본문을 요구사항으로 표시하지 않기 위해 보정 항목으로 표시합니다."
                    ),
                    "mandatory_conditions": [],
                    "source_page_start": row.get("page_no") or 1,
                    "source_page_end": row.get("page_no") or 1,
                    "source_anchor": f"PDF p.{row.get('page_no') or 1}",
                    "source_excerpt": row.get("description") or "",
                    "_from_requirement_summary": True,
                }
            )
            next_no += 1
    return output


def _extract_requirement_list_candidates(pages: list[tuple[int, str]]) -> list[dict]:
    """Extract the RFP's requirement list/table so missing detail rows still count.

    The detailed requirement pages are the source of truth for content.  This
    list is used only to add placeholder rows for codes that appear in the RFP
    requirement list but whose detailed table was not text-extracted.
    """
    candidates: list[dict] = []
    seen: set[str] = set()
    for page_no, text in pages:
        if "요구사항 목록" not in text and "요구사항 요청사항" not in text and "요구사항 명칭" not in text:
            continue
        matches = list(REQUIREMENT_CODE.finditer(text))
        if len(matches) < 3:
            continue
        for index, match in enumerate(matches):
            code = re.sub(r"\s*-\s*", "-", match.group("code").upper())
            if code in seen:
                continue
            end = matches[index + 1].start() if index + 1 < len(matches) else min(len(text), match.end() + 160)
            title = _clean(text[match.end() : end])
            title = re.split(r"(?:[①②③④⑤⑥⑦]\s*|요구사항\s*목록|요구사항\s*요청사항|비고\s*번호|\d+\s*\([A-Z]{2,5}\)|-\s*\d+\s*-)", title)[0]
            title = title.strip(" :-·ㆍ")
            if not title or len(title) > 120:
                continue
            seen.add(code)
            category = _category_from_code(code)
            candidates.append(
                {
                    "requirement_code": code,
                    "requirement_category": category,
                    "category_name": CATEGORY_NAMES.get(category, category),
                    "requirement_name": title,
                    "requirement_definition": "",
                    "requirement_text": "상세 요구사항 표 텍스트 추출 누락: 원문 요구사항 목록 기준으로 보강된 항목입니다.",
                    "mandatory_conditions": [],
                    "source_page_start": page_no,
                    "source_page_end": page_no,
                    "source_anchor": f"PDF p.{page_no}",
                    "source_excerpt": _clean(text[max(0, match.start() - 120) : min(len(text), match.end() + 300)]),
                    "_from_requirement_list": True,
                }
            )
    return candidates


def _guess_fallback_category(text: str) -> str:
    if any(keyword in text for keyword in ("보안", "개인정보", "접근", "인증", "권한")):
        return "SER"
    if any(keyword in text for keyword in ("성능", "속도", "처리", "응답", "용량")):
        return "PER"
    if any(keyword in text for keyword in ("연계", "인터페이스", "API", "연동")):
        return "SIR"
    if any(keyword in text for keyword in ("지원", "교육", "유지보수", "운영", "관리")):
        return "PSR"
    return "GEN"


def _fallback_requirement_title(text: str) -> str:
    cleaned = _clean(text)
    cleaned = re.sub(r"^[\-•▪○\d.)\s]+", "", cleaned)
    title = re.split(r"(?:하여야|해야|한다|함|제공|구축|운영|지원|준수)", cleaned, maxsplit=1)[0]
    title = title.strip(" :-·ㆍ") or cleaned
    return title[:80]


def _iter_candidate_sentences(page_text: str) -> list[str]:
    normalized = re.sub(r"[ \t]+", " ", page_text.replace("\x00", " "))
    parts = re.split(r"(?:\n|[•▪○]\s*|(?<=[.!?。])\s+|(?<=다\.)\s+|(?<=함\.)\s+)", normalized)
    candidates: list[str] = []
    for part in parts:
        cleaned = _clean(part)
        if len(cleaned) < 18 or len(cleaned) > 900:
            continue
        if not any(keyword in cleaned for keyword in FALLBACK_REQUIREMENT_KEYWORDS):
            continue
        if any(keyword in cleaned for keyword in FALLBACK_EXCLUDE_KEYWORDS):
            continue
        if re.fullmatch(r"[\d\W]+", cleaned):
            continue
        if cleaned not in candidates:
            candidates.append(cleaned)
    return candidates


def _extract_fallback_requirements(pages: list[tuple[int, str]]) -> list[dict]:
    # Do not fabricate requirement rows from generic sentences.  If the RFP does
    # not expose structured requirement IDs, the UI should say extraction failed
    # instead of showing unrelated project/proposal text as requirements.
    return []


def _looks_like_requirement_detail(body: str) -> bool:
    labels = ("요구사항 명칭", "요구사항 분류", "정의", "요구사항 상세설명", "세부내용", "요구사항고유번호")
    return sum(1 for label in labels if re.search(r"\s*".join(map(re.escape, label)), body)) >= 2


def _split_definition_and_detail(body: str) -> tuple[str, str]:
    """Extract the definition line and the real detailed bullet text from a requirement table.

    In Korean RFP tables, PDF text extraction often interleaves the left-side
    cell labels ("요구사항 상세설명 / 세부내용") after the first few bullet lines.
    Splitting definition at the first bullet is more reliable than trusting the
    extracted cell order.
    """
    definition_block = _field(body, "정의")
    cleaned = _clean(definition_block)
    if not cleaned:
        return "", ""

    bullet = re.search(r"(?:^|\s)([○◦ㆍ•▪-]\s*)", cleaned)
    if bullet:
        definition = cleaned[: bullet.start()].strip(" :-·ㆍ")
        detail = cleaned[bullet.start() :].strip()
    else:
        definition = cleaned
        detail = ""

    explicit_detail = _field(body, r"세부\s*내용|(?:상세\s*)?내용") or _field(body, r"요구\s*사항\s*상세\s*설명")
    if explicit_detail:
        explicit_detail = _strip_field_labels(explicit_detail)
        if explicit_detail and explicit_detail not in detail:
            detail = (detail + " " + explicit_detail).strip() if detail else explicit_detail

    detail = re.sub(r"\s*요구\s*사항\s*(?:세부\s*)?상세\s*설명\s*(?:세부\s*내용)?\s*", " ", detail)
    detail = re.sub(r"\s*세부\s*내용\s*", " ", detail)
    return _clean(definition), _clean(detail)


def extract_rfp_requirements(file_path: str) -> list[dict]:
    """Extract requirement records from Korean and English-style RFP layouts."""
    pages = extract_pdf_text(file_path)
    summary_rows = _extract_requirement_summary_rows(file_path, pages)
    allowed_codes = _allowed_summary_codes(summary_rows)
    requirements = _extract_requirement_detail_rows_from_tables(file_path, allowed_codes)
    if requirements:
        requirements = _filter_to_summary_categories(requirements, summary_rows)
        existing_codes = {item["requirement_code"] for item in requirements}
        for candidate in _extract_requirement_list_candidates(pages):
            if candidate["requirement_code"] not in existing_codes:
                requirements.append(candidate)
                existing_codes.add(candidate["requirement_code"])
        requirements = _filter_to_summary_categories(requirements, summary_rows)
        requirements = _cap_summary_category_counts(requirements, summary_rows)
        requirements = _backfill_summary_placeholders(requirements, summary_rows)
        return _filter_false_requirement_items(_deduplicate_requirements(requirements))

    source = "\n".join(f"[[PAGE:{page_no}]]\n{text}" for page_no, text in pages)
    matches = list(REQUIREMENT_HEADER.finditer(source))
    if allowed_codes:
        matches = [
            match
            for match in matches
            if _category_from_code(re.sub(r"\s*-\s*", "-", match.group("code").upper())) in allowed_codes
        ]
    if not matches:
        code_matches = list(REQUIREMENT_CODE.finditer(source))
        detail_matches = []
        for index, match in enumerate(code_matches):
            if allowed_codes and _category_from_code(re.sub(r"\s*-\s*", "-", match.group("code").upper())) not in allowed_codes:
                continue
            end = code_matches[index + 1].start() if index + 1 < len(code_matches) else len(source)
            body = source[match.start() : end]
            if _looks_like_requirement_detail(body):
                detail_matches.append(match)
        if detail_matches:
            matches = detail_matches
    requirements = []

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
        raw_category = _field(body, "분류")
        category = _normalize_category(raw_category, code)
        title = _strip_field_labels(_field(body, "명칭|명|이름"))
        definition, detail = _split_definition_and_detail(body)
        start_page = _page_at(source, match.start())
        end_page = _page_at(source, max(match.start(), end - 1))

        if not _looks_like_requirement_detail(body):
            continue

        requirements.append(
            {
                "requirement_code": code,
                "requirement_category": category,
                "category_name": raw_category or CATEGORY_NAMES.get(category, category),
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
    if not requirements:
        requirements = _extract_fallback_requirements(pages)
    requirements = _filter_to_summary_categories(requirements, summary_rows)
    if requirements:
        existing_codes = {item["requirement_code"] for item in requirements}
        for candidate in _extract_requirement_list_candidates(pages):
            if candidate["requirement_code"] not in existing_codes:
                requirements.append(candidate)
                existing_codes.add(candidate["requirement_code"])
    requirements = _filter_to_summary_categories(requirements, summary_rows)
    requirements = _cap_summary_category_counts(requirements, summary_rows)
    requirements = _backfill_summary_placeholders(requirements, summary_rows)
    return _filter_false_requirement_items(_deduplicate_requirements(requirements))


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
        return "원문에서 요구사항 후보를 추출하지 못했습니다. PDF 텍스트 추출 결과를 확인하세요."

    lines = [
        "원문의 요구사항 상세표에서 추출한 요구사항입니다. "
        "텍스트는 요약하고, 원문 안의 표는 표 형태로 별도 보존했습니다."
    ]
    categories: dict[str, list[dict]] = {}
    for requirement in requirements:
        categories.setdefault(requirement["requirement_category"], []).append(requirement)

    for category, items in categories.items():
        lines.extend(["", f"### {CATEGORY_NAMES.get(category, category)} ({category})"])
        for item in items:
            definition = _analysis_cell_text(item["requirement_definition"] or "", summarize_over=600, max_points=4)
            detail = _requirement_detail_markdown(item["requirement_text"] or "")
            lines.extend(
                [
                    "",
                    f"#### {item['requirement_code']} · {item['requirement_name']}",
                    "",
                    f"- **정의:** {definition or '-'}",
                    "",
                    "**세부내용**",
                    "",
                    detail or "-",
                ]
            )
    return "\n".join(lines)


def _plain_text_from_html(value: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", value or "", flags=re.IGNORECASE)
    text = re.sub(r"</(?:tr|p|div|li|h[1-6])>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return _clean(html.unescape(text))


def _token_set(value: str) -> set[str]:
    return set(re.findall(r"[A-Za-z0-9\uac00-\ud7a3]{2,}", _clean(value).lower()))


def _is_table_duplicate_text(text: str, table_text: str) -> bool:
    cleaned = _clean(text)
    if len(cleaned) < 8:
        return False
    if cleaned in table_text:
        return True
    tokens = _token_set(cleaned)
    if len(tokens) < 4:
        return False
    table_tokens = _token_set(table_text)
    overlap = len(tokens & table_tokens) / max(1, len(tokens))
    return overlap >= 0.7


def _non_duplicate_detail_body_html(body: str, table_html: str) -> str:
    table_text = _plain_text_from_html(table_html)
    cleaned = _clean(body)
    if not cleaned:
        return ""

    parts = [part.strip() for part in re.split(r"\s*[•○]\s*", cleaned) if part.strip()]
    if len(parts) <= 1:
        return "" if _is_table_duplicate_text(cleaned, table_text) else f"<div>{html.escape(cleaned)}</div>"

    kept = [part for part in parts if not _is_table_duplicate_text(part, table_text)]
    if not kept:
        return ""
    return "<ul>" + "".join(f"<li>{html.escape(part)}</li>" for part in kept) + "</ul>"


def _extract_flat_quantity_table(body: str) -> tuple[str, str]:
    """Restore flattened quantity tables embedded in a requirement detail cell.

    pdfplumber sometimes extracts an inner table like
    "구분 / 순번 / 분류 / 수량 / 비고" as one long text run.  Keep the outer
    requirement table layout, but render that run back as a table in 세부내용.
    """
    header_pattern = (
        r"(?:\ub3c4\uc785\s*\ub300\uc0c1\s*\uc218\ub7c9\s*)?"
        r"\uad6c\ubd84\s*\uc21c\ubc88\s*\ubd84\ub958\s*\uc218\ub7c9\s*\ube44\uace0"
    )
    match = re.search(
        header_pattern + r"\s*(?P<table>.*?)(?=\uacf5\ud1b5\s*\uc801\uc6a9\s*\uc694\uad6c\s*\uc0ac\ud56d|※|$)",
        body,
        flags=re.DOTALL,
    )
    if not match:
        return body, ""

    segment = _clean(match.group("table"))
    row_pattern = re.compile(
        r"(?P<seq>\d{1,3})\s+"
        r"(?P<name>.+?)\s+"
        r"(?P<count>\d{1,5})\s+"
        r"(?P<ref>[A-Z]{2,5}-\d{3,4}(?:-\d+)?)"
    )
    rows: list[list[str]] = [["순번", "분류", "수량", "비고"]]
    for row_match in row_pattern.finditer(segment):
        name = _clean(row_match.group("name"))
        if not name:
            continue
        rows.append(
            [
                row_match.group("seq"),
                name,
                row_match.group("count"),
                row_match.group("ref"),
            ]
        )
    if len(rows) <= 1:
        return body, ""

    total_match = re.search(r"\ud569\uacc4\s*(?P<total>\d{1,6})", segment)
    if total_match:
        rows.append(["", "합계", total_match.group("total"), ""])

    restored_table = _table_to_html(rows)
    remaining = (body[: match.start()] + " " + body[match.end() :]).strip()
    return remaining, restored_table


def _requirement_detail_html(text: str) -> str:
    body, tables = _split_text_and_markdown_tables(text or "")
    body, flat_table_html = _extract_flat_quantity_table(body)
    if tables:
        table_html = re.sub(r"^\s*####\s*(?:원문\s*표\s*요약|\?먮Ц\s*\?{2,}\s*\?붿빟)\s*", "", tables).strip()
        combined_table_html = flat_table_html + table_html
        body_html = _non_duplicate_detail_body_html(body, combined_table_html)
        return "".join(part for part in (body_html, flat_table_html, table_html) if part) or "-"

    if flat_table_html:
        body_html = _non_duplicate_detail_body_html(body, flat_table_html)
        return "".join(part for part in (body_html, flat_table_html) if part) or "-"

    body_summary = _analysis_cell_text(body, summarize_over=1200, max_points=10)
    return f"<div>{html.escape(body_summary)}</div>" if body_summary else "-"


def build_requirement_markdown(requirements: list[dict]) -> str:
    if not requirements:
        return "원문에서 요구사항 정보를 추출하지 못했습니다. PDF 텍스트 추출 결과를 확인하세요."

    categories: dict[str, list[dict]] = {}
    for requirement in requirements:
        categories.setdefault(requirement["requirement_category"], []).append(requirement)

    lines = [
        "<!-- RAW_HTML -->",
        "<style>",
        ".requirement-result-table{width:100%;border-collapse:collapse;margin:18px 0 28px 0;font-size:15px;}",
        ".requirement-result-table th,.requirement-result-table td{border:1px solid #cbd5e1;padding:10px;vertical-align:top;line-height:1.65;}",
        ".requirement-result-table th{background:#eef3ff;text-align:left;font-weight:700;}",
        ".requirement-result-table td.req-id{width:92px;white-space:nowrap;}",
        ".requirement-result-table td.req-name{width:230px;}",
        ".requirement-result-table td.req-definition{width:36%;}",
        ".requirement-embedded-table{width:100%;border-collapse:collapse;margin-top:8px;font-size:14px;background:#fff;}",
        ".requirement-embedded-table th,.requirement-embedded-table td{border:1px solid #94a3b8;padding:6px 8px;vertical-align:top;}",
        ".requirement-embedded-table th{background:#dbeafe;text-align:center;}",
        ".embedded-table-label{font-weight:700;margin-top:10px;margin-bottom:4px;}",
        "</style>",
        "<h1>요구사항</h1>",
        "<p>원문의 요구사항 상세표에서 추출한 요구사항입니다. 문서의 요구사항고유번호, 명칭, 분류, 정의, 세부내용 기준으로 정리했습니다.</p>",
    ]

    for category, items in categories.items():
        title = html.escape(CATEGORY_NAMES.get(category, category))
        category_code = html.escape(category)
        lines.extend(
            [
                f"<h2>{title} ({category_code})</h2>",
                '<table class="requirement-result-table">',
                "<thead><tr><th>ID</th><th>요구사항 명칭</th><th>정의</th><th>세부내용</th></tr></thead>",
                "<tbody>",
            ]
        )
        for item in items:
            requirement_code = html.escape(item.get("requirement_code") or "-")
            requirement_name = html.escape(item.get("requirement_name") or "-")
            definition = html.escape(
                _analysis_cell_text(item.get("requirement_definition") or "", summarize_over=600, max_points=4)
                or "-"
            )
            detail = _requirement_detail_html(item.get("requirement_text") or "")
            lines.append(
                "<tr>"
                f'<td class="req-id">{requirement_code}</td>'
                f'<td class="req-name">{requirement_name}</td>'
                f'<td class="req-definition">{definition}</td>'
                f"<td>{detail}</td>"
                "</tr>"
            )
        lines.extend(["</tbody>", "</table>"])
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
