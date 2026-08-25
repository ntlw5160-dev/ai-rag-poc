from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import re
from typing import Any, Iterable


KST = timezone(timedelta(hours=9))

TECHNOLOGY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "AI": ("인공지능", "머신러닝", "딥러닝", "생성형 ai", "생성형ai", "llm", "챗봇"),
    "클라우드": ("클라우드", "cloud", "saas", "paas", "iaas"),
    "데이터": ("빅데이터", "데이터", "data lake", "데이터레이크", "데이터웨어하우스"),
    "정보보안": ("정보보안", "사이버", "보안관제", "침입방지", "방화벽", "제로트러스트"),
    "네트워크": ("네트워크", "통신망", "백본", "스위치", "라우터", "무선랜"),
    "통합유지보수": ("통합유지보수", "통합 유지보수", "유지관리", "유지보수", "운영지원"),
    "시스템구축": ("시스템 구축", "시스템구축", "정보시스템", "고도화", "차세대", "플랫폼 구축"),
    "소프트웨어": ("소프트웨어", "sw ", "솔루션", "응용프로그램", "라이선스"),
}


def text_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def first_text(item: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = text_value(item.get(key))
        if value:
            return value
    return ""


def normalized_name(value: Any) -> str:
    return re.sub(r"[\s()（）·._\-]+", "", text_value(value)).lower()


def digits_only(value: Any) -> str:
    return "".join(ch for ch in text_value(value) if ch.isdigit())


def stable_key(prefix: str, *values: Any) -> str:
    source = "|".join(text_value(value) for value in values)
    digest = hashlib.sha1(source.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


def agency_identity(code: Any, name: Any) -> dict[str, str] | None:
    agency_code = text_value(code)
    agency_name = text_value(name)
    if not agency_code and not agency_name:
        return None
    key = agency_code or stable_key("agency-name", normalized_name(agency_name))
    return {
        "agency_key": key,
        "agency_code": agency_code,
        "name": agency_name or agency_code,
        "normalized_name": normalized_name(agency_name or agency_code),
    }


def supplier_identity(
    business_no: Any,
    name: Any,
    ceo_name: Any = "",
) -> dict[str, str] | None:
    supplier_business_no = digits_only(business_no)
    supplier_name = text_value(name)
    if not supplier_business_no and not supplier_name:
        return None
    key = supplier_business_no or stable_key("supplier-name", normalized_name(supplier_name))
    return {
        "supplier_key": key,
        "business_no": supplier_business_no,
        "name": supplier_name or supplier_business_no,
        "normalized_name": normalized_name(supplier_name or supplier_business_no),
        "ceo_name": text_value(ceo_name),
    }


def bid_identity(item: dict[str, Any], business_type: str) -> dict[str, str]:
    notice_no = first_text(item, "bidNtceNo", "ntceNo", "bidNo")
    notice_ord = first_text(item, "bidNtceOrd", "bidNtceOdr", "bidOrd") or "000"
    key = (
        f"{notice_no}:{notice_ord}"
        if notice_no
        else stable_key(
            "bid",
            business_type,
            first_text(item, "bidNtceNm", "bidNm", "bizNm"),
            first_text(item, "bidNtceDt", "ntceDt", "opengDt"),
        )
    )
    return {
        "bid_key": key,
        "bid_notice_no": notice_no,
        "bid_notice_ord": notice_ord,
    }


def extract_response_items(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    body = (payload.get("response") or {}).get("body") or {}
    items: Any = body.get("items") or []
    if isinstance(items, list):
        return [item for item in items if isinstance(item, dict)]
    if isinstance(items, dict):
        nested = items.get("item") or []
        if isinstance(nested, list):
            return [item for item in nested if isinstance(item, dict)]
        if isinstance(nested, dict):
            return [nested]
        # Some data.go.kr JSON responses return one item directly under items.
        if items and any(key not in {"item"} for key in items):
            return [items]
    return []


def parse_bracket_records(value: Any) -> list[list[str]]:
    raw = text_value(value)
    if not raw:
        return []
    groups = re.findall(r"\[([^\]]*)\]", raw)
    if not groups:
        groups = [part for part in re.split(r"\s*,\s*", raw) if part]
    return [[field.strip() for field in group.split("^")] for group in groups]


def parse_opening_company(value: Any) -> dict[str, Any] | None:
    fields = [field.strip().lstrip("(") for field in text_value(value).split("^")]
    if not fields or not fields[0]:
        return None
    fields += [""] * (5 - len(fields))
    return {
        "name": fields[0],
        "business_no": fields[1],
        "ceo_name": fields[2],
        "bid_amount": decimal_value(fields[3]),
        "bid_rate": decimal_value(fields[4]),
    }


def parse_bid_notice_numbers(value: Any) -> list[str]:
    raw = text_value(value)
    if not raw:
        return []
    numbers = re.split(r"[,;\s]+", raw)
    return list(dict.fromkeys(number.strip() for number in numbers if number.strip()))


def split_contract_bid_notice_number(value: Any) -> tuple[str, str]:
    raw = text_value(value)
    if len(raw) >= 13 and raw[-2:].isdigit():
        return raw[:-2], raw[-2:]
    return raw, ""


def decimal_value(value: Any) -> Decimal | None:
    raw = text_value(value).replace(",", "")
    if not raw:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", raw)
    if not match:
        return None
    try:
        return Decimal(match.group(0))
    except InvalidOperation:
        return None


def int_value(value: Any) -> int | None:
    parsed = decimal_value(value)
    return int(parsed) if parsed is not None else None


def parse_api_datetime(value: Any) -> datetime | None:
    raw = text_value(value)
    if not raw:
        return None
    compact = re.sub(r"[^0-9]", "", raw)
    formats = (
        ("%Y%m%d%H%M%S", 14),
        ("%Y%m%d%H%M", 12),
        ("%Y%m%d", 8),
    )
    for fmt, length in formats:
        if len(compact) >= length:
            try:
                return datetime.strptime(compact[:length], fmt).replace(tzinfo=KST)
            except ValueError:
                continue
    return None


def parse_api_date(value: Any) -> date | None:
    parsed = parse_api_datetime(value)
    return parsed.date() if parsed else None


def detect_technologies(*values: Any) -> list[str]:
    searchable = " ".join(text_value(value) for value in values).lower()
    found: list[str] = []
    for technology, keywords in TECHNOLOGY_KEYWORDS.items():
        if any(keyword.lower() in searchable for keyword in keywords):
            found.append(technology)
    if re.search(r"(?<![a-z])ai(?![a-z])", searchable) and "AI" not in found:
        found.append("AI")
    return found


def category_values(item: dict[str, Any], business_type: str) -> tuple[str, str]:
    code = first_text(
        item,
        "pubPrcrmntClsfcNo",
        "dtilPrdctClsfcNo",
        "prdctClsfcNo",
        "indstrytyCd",
    )
    name = first_text(
        item,
        "pubPrcrmntMidclsfcNm",
        "pubPrcrmntLrgclsfcNm",
        "pubPrcrmntClsfcNm",
        "dtilPrdctClsfcNoNm",
        "prdctClsfcNoNm",
        "cnsttyNm",
    ) or business_type
    return code, name


def build_search_text(values: Iterable[Any]) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = text_value(value)
        if not text or text in seen:
            continue
        seen.add(text)
        parts.append(text)
    return "\n".join(parts)
