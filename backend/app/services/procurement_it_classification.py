from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Iterable


IT_CLASSIFICATION_VERSION = "it-rules-v1"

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

_CATEGORY_PRIORITY = tuple(IT_CATEGORY_PATTERNS)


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
        else:
            parts.append(str(value))
    return " \n".join(parts)


def classify_it_text(*values: Any) -> ITClassification:
    source = _text(values)
    matches: dict[str, list[str]] = {}
    for category, patterns in IT_CATEGORY_PATTERNS.items():
        found: list[str] = []
        for pattern in patterns:
            match = re.search(pattern, source, flags=re.IGNORECASE)
            if match:
                value = re.sub(r"\s+", " ", match.group(0)).strip()
                if value and value not in found:
                    found.append(value)
        if found:
            matches[category] = found

    categories = [category for category in _CATEGORY_PRIORITY if category in matches]
    if not categories:
        return ITClassification(False, None, [], [])

    # 대표 분야는 상세 분야 배열의 고정 우선순위를 사용해 재실행 시 항상 동일하게 만듭니다.
    primary = categories[0]
    basis = [
        f"{category}:{keyword}"
        for category in categories
        for keyword in matches[category][:5]
    ]
    return ITClassification(True, primary, categories, basis)
