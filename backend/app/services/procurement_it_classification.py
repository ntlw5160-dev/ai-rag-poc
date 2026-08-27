from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Iterable, Mapping


IT_CLASSIFICATION_VERSION = "it-rules-v2"

# 업무구분(물품/공사/용역)과 별개로 적용하는 IT 세부분야입니다.
IT_CATEGORY_PATTERNS: dict[str, tuple[str, ...]] = {
    "AI": (
        r"인공지능", r"생성형\s*AI", r"머신\s*러닝", r"딥\s*러닝",
        r"\bAI\b", r"\bLLM\b", r"챗봇", r"자연어\s*처리",
    ),
    "클라우드": (
        r"클라우드", r"\bIaaS\b", r"\bPaaS\b", r"\bSaaS\b",
        r"\bAWS\b", r"\bAzure\b", r"\bGCP\b", r"가상화",
    ),
    "보안": (
        r"정보\s*보안", r"사이버\s*보안", r"보안\s*관제", r"방화벽",
        r"침입\s*(탐지|방지)", r"접근\s*통제", r"개인정보\s*보호",
        r"암호화", r"백신\s*(소프트웨어|프로그램|솔루션)",
    ),
    "데이터": (
        r"빅\s*데이터", r"데이터\s*(분석|플랫폼|레이크|웨어하우스|허브|품질|통합)",
        r"데이터베이스", r"\bDBMS\b", r"\bRDBMS\b", r"\bDW\b", r"메타데이터",
    ),
    "SW개발": (
        r"소프트웨어", r"정보\s*시스템", r"시스템\s*(개발|구축|고도화)",
        r"응용\s*프로그램", r"웹\s*(사이트|서비스|시스템)", r"홈페이지\s*(개편|구축)",
        r"모바일\s*(앱|애플리케이션)", r"플랫폼\s*(개발|구축|고도화)",
    ),
    "유지보수": (
        r"유지\s*보수", r"통합\s*유지", r"시스템\s*유지\s*관리",
        r"정보\s*시스템\s*운영", r"전산\s*(시스템|장비)?\s*운영",
        r"IT\s*아웃소싱", r"운영\s*및\s*유지",
    ),
    "네트워크": (
        r"네트워크", r"정보\s*통신\s*망", r"통신\s*인프라", r"전산\s*망",
        r"\bLAN\b", r"\bWAN\b", r"라우터", r"네트워크\s*스위치", r"무선\s*망",
    ),
    "하드웨어": (
        r"서버\s*(장비|시스템|구매|교체|증설)", r"스토리지", r"GPU\s*(서버|카드|장비)",
        r"전산\s*장비", r"컴퓨터\s*(구매|교체|보급)", r"PC\s*(구매|교체|보급)",
        r"백업\s*장비", r"정보통신\s*장비",
    ),
}

# 나라장터 물품분류/세부품명번호(UNSPSC 계열)는 앞자리 계층을 사용합니다.
PRODUCT_CODE_RULES: tuple[tuple[str, str], ...] = (
    ("432332", "보안"),
    ("811115", "SW개발"),
    ("811118", "유지보수"),
    ("811122", "유지보수"),
    ("811516", "데이터"),
    ("8111", "SW개발"),
    ("4320", "하드웨어"),
    ("4321", "하드웨어"),
    ("4322", "네트워크"),
    ("4323", "SW개발"),
    ("8311", "네트워크"),
)

# 나라장터 입찰참가자격의 업종·면허 코드 중 확인된 IT 관련 코드입니다.
INDUSTRY_CODE_RULES: dict[str, str] = {
    "0036": "네트워크",  # 정보통신공사업
    "1458": "네트워크",  # 기간통신사업
    "1468": "SW개발",    # 소프트웨어사업자(컴퓨터관련서비스사업)
    "1469": "SW개발",    # 소프트웨어사업자(디지털콘텐츠개발서비스사업)
    "1542": "보안",      # 정보보호 전문서비스 기업
}

INDUSTRY_NAME_RULES: tuple[tuple[str, str], ...] = (
    (r"정보\s*통신\s*공사업", "네트워크"),
    (r"기간\s*통신\s*사업", "네트워크"),
    (r"소프트웨어\s*사업자.*컴퓨터\s*관련\s*서비스", "SW개발"),
    (r"소프트웨어\s*사업자.*디지털\s*콘텐츠\s*개발", "SW개발"),
    (r"정보\s*보호\s*전문\s*서비스", "보안"),
)

IT_CATEGORY_ORDER = tuple(IT_CATEGORY_PATTERNS)
_PRODUCT_CODE_KEYS = {
    "pubprcrmntclsfcno", "dtilprdctclsfcno", "prdctclsfcno",
    "prdctclsfcno1", "prdctclsfcno2", "prdctclsfcno3", "prdctclsfcno4", "prdctclsfcno5",
}
_PRODUCT_NAME_KEYS = {
    "pubprcrmntmidclsfcnm", "pubprcrmntlrgclsfcnm", "pubprcrmntclsfcnm",
    "dtilprdctclsfcnonm", "prdctclsfcnonm", "prdctdtllist",
    "specitemnm1", "specitemnm2", "specitemnm3", "specitemnm4", "specitemnm5",
}
_INDUSTRY_CODE_KEYS = {
    "indstrytycd", "lmtindstrytycd", "prtcptpsblindstrytycd", "licensecd", "lcnsno",
}
_INDUSTRY_NAME_KEYS = {
    "indstrytynm", "lmtindstrytynm", "prtcptpsblindstrytynm", "licensenm", "lcnsnm",
}


@dataclass(frozen=True)
class ITClassification:
    is_it: bool
    it_category: str | None
    it_categories: list[str]
    classification_basis: list[str]
    version: str = IT_CLASSIFICATION_VERSION


def _text(values: Iterable[Any]) -> str:
    parts: list[str] = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, (list, tuple, set)):
            parts.extend(str(item) for item in value if item)
        elif isinstance(value, Mapping):
            parts.append(json.dumps(value, ensure_ascii=False, default=str))
        else:
            parts.append(str(value))
    return " \n".join(parts)


def _field_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _code(value: Any) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()


def _values(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [item for item in value if item not in (None, "")]
    return [value] if value != "" else []


def _collect_raw_classification_fields(raw_item: Any) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {
        "product_codes": [], "product_names": [],
        "industry_codes": [], "industry_names": [],
    }
    if isinstance(raw_item, str):
        try:
            raw_item = json.loads(raw_item)
        except (TypeError, ValueError):
            return found

    def visit(value: Any) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                normalized = _field_key(key)
                if normalized in _PRODUCT_CODE_KEYS or any(
                    re.fullmatch(rf"{key}\d+", normalized) for key in _PRODUCT_CODE_KEYS
                ):
                    found["product_codes"].extend(_values(child))
                elif normalized in _PRODUCT_NAME_KEYS:
                    found["product_names"].extend(_values(child))
                elif normalized in _INDUSTRY_CODE_KEYS or any(
                    re.fullmatch(rf"{key}\d+", normalized) for key in _INDUSTRY_CODE_KEYS
                ) or (
                    normalized.endswith("cd") and "indstryty" in normalized
                ):
                    found["industry_codes"].extend(_values(child))
                elif normalized in _INDUSTRY_NAME_KEYS or (
                    normalized.endswith("nm") and "indstryty" in normalized
                ):
                    found["industry_names"].extend(_values(child))
                visit(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child)

    visit(raw_item)
    return found


def _append_match(matches: dict[str, list[str]], category: str, basis: str) -> None:
    values = matches.setdefault(category, [])
    if basis not in values:
        values.append(basis)


def _match_keyword_text(source: str, matches: dict[str, list[str]]) -> None:
    for category, patterns in IT_CATEGORY_PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, source, flags=re.IGNORECASE)
            if match:
                keyword = re.sub(r"\s+", " ", match.group(0)).strip()
                if keyword:
                    _append_match(matches, category, f"키워드:{keyword}->{category}")


def _match_product_code(value: Any, matches: dict[str, list[str]]) -> None:
    normalized = _code(value)
    if not normalized:
        return
    for prefix, category in PRODUCT_CODE_RULES:
        if normalized.startswith(prefix):
            _append_match(matches, category, f"물품·세부품명코드:{normalized}->{category}")
            return


def _match_industry_code(value: Any, matches: dict[str, list[str]]) -> None:
    normalized = _code(value)
    category = INDUSTRY_CODE_RULES.get(normalized)
    if category:
        _append_match(matches, category, f"업종·면허코드:{normalized}->{category}")


def _match_named_source(
    value: Any, source_label: str, matches: dict[str, list[str]], *, industry: bool = False,
) -> None:
    source = str(value or "").strip()
    if not source:
        return
    if industry:
        for pattern, category in INDUSTRY_NAME_RULES:
            if re.search(pattern, source, flags=re.IGNORECASE):
                label = re.sub(r"\s+", " ", source)[:100]
                _append_match(matches, category, f"{source_label}:{label}->{category}")
    for category, patterns in IT_CATEGORY_PATTERNS.items():
        if any(re.search(pattern, source, flags=re.IGNORECASE) for pattern in patterns):
            label = re.sub(r"\s+", " ", source)[:100]
            _append_match(matches, category, f"{source_label}:{label}->{category}")


def classify_it_text(
    *values: Any,
    raw_item: Any = None,
    product_codes: Iterable[Any] = (),
    product_names: Iterable[Any] = (),
    industry_codes: Iterable[Any] = (),
    industry_names: Iterable[Any] = (),
) -> ITClassification:
    raw = _collect_raw_classification_fields(raw_item)
    all_product_codes = [*product_codes, *raw["product_codes"]]
    all_product_names = [*product_names, *raw["product_names"]]
    all_industry_codes = [*industry_codes, *raw["industry_codes"]]
    all_industry_names = [*industry_names, *raw["industry_names"]]

    source = _text(values)
    matches: dict[str, list[str]] = {}
    _match_keyword_text(source, matches)

    # 상세 내용에 코드가 문자열로만 들어 있는 경우도 놓치지 않습니다.
    for embedded in re.findall(r"(?:세부품명(?:번호|코드)|물품분류번호)\s*[:：]?\s*(\d{6,10})", source):
        all_product_codes.append(embedded)
    for embedded in re.findall(r"(?:업종|면허)(?:코드)?\s*[:：]?\s*(\d{4})", source):
        all_industry_codes.append(embedded)

    for value in all_product_codes:
        _match_product_code(value, matches)
    for value in all_industry_codes:
        _match_industry_code(value, matches)
    for value in all_product_names:
        _match_named_source(value, "물품·세부품명", matches)
    for value in all_industry_names:
        _match_named_source(value, "업종·면허", matches, industry=True)

    categories = [category for category in IT_CATEGORY_ORDER if category in matches]
    if not categories:
        return ITClassification(False, None, [], [])

    primary = categories[0]
    basis = [basis for category in categories for basis in matches[category]]
    return ITClassification(True, primary, categories, basis)
