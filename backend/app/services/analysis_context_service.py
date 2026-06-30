from __future__ import annotations

import re

KEYWORDS = (
    "\uc0ac\uc5c5", "\ubaa9\uc801", "\uc694\uad6c", "\uae30\ub2a5", "\uc81c\uc548", "\uc81c\ucd9c",
    "\ud3c9\uac00", "\ubc30\uc810", "\uacc4\uc57d", "\uc77c\uc815", "\uc608\uc0b0", "\ubcf4\uc548",
)
BUSINESS_KEYWORDS = (
    "\uc0ac\uc5c5\uba85", "\uc0ac\uc5c5\uae30\uac04", "\uc0ac\uc5c5\ube44", "\uc0ac\uc5c5\uc608\uc0b0",
    "\ucd94\uc9c4\ubc30\uacbd", "\ud544\uc694\uc131", "\ub3c4\uc785", "\ubb3c\ud488", "\uc0b0\ucd9c\ubb3c",
    "\ubc1c\uc8fc\uae30\uad00", "\ubc1c\uc8fc\ucc98", "\uc218\uc694\uae30\uad00", "\uc785\ucc30\ubc29\uc2dd",
    "\uacc4\uc57d\ubc29\uc2dd", "\uc0ac\uc5c5\uac1c\uc694",
)
BUDGET_KEYWORDS = (
    "\uc0ac\uc5c5\uc608\uc0b0", "\uc608\uc0b0\uc561", "\ucd1d\uc0ac\uc5c5\ube44", "\uc0ac\uc5c5\ube44",
    "\ucd94\uc815\uac00\uaca9", "\ucd94\uc815\uae08\uc561", "\uae30\ucd08\uae08\uc561", "\uc785\ucc30\uae08\uc561",
    "\ubd80\uac00\uc138", "\ubd80\uac00\uac00\uce58\uc138", "\uc6d0(\ubd80\uac00\uc138",
)
MONEY_PATTERN = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*\uc6d0")


def _is_budget_chunk(chunk: str) -> bool:
    return any(keyword in chunk for keyword in BUDGET_KEYWORDS) or bool(MONEY_PATTERN.search(chunk))


def select_analysis_context(pages: list[tuple[int, str]], max_chars: int) -> str:
    """Select RFP excerpts, always retaining explicit budget evidence when it exists."""
    candidates: list[tuple[int, int, int, str, bool]] = []
    for page_no, text in pages:
        cleaned = re.sub(r"\s+", " ", text).strip()
        if not cleaned:
            continue
        for start in range(0, len(cleaned), 800):
            chunk = cleaned[start : start + 800]
            is_budget = _is_budget_chunk(chunk)
            if re.search(r"\.{4,}", chunk) and not is_budget:
                continue
            score = sum(chunk.count(keyword) for keyword in KEYWORDS)
            score += 5 * sum(chunk.count(keyword) for keyword in BUSINESS_KEYWORDS)
            if is_budget:
                score += 100
            candidates.append((score, page_no, start, chunk, is_budget))

    if not candidates:
        candidates = [
            (0, page_no, 0, re.sub(r"\s+", " ", text).strip(), False)
            for page_no, text in pages
            if text.strip()
        ]

    limit = max(1, max_chars // 800)
    selected: list[tuple[int, int, int, str, bool]] = []
    selected_keys: set[tuple[int, int]] = set()

    def add(item: tuple[int, int, int, str, bool]) -> bool:
        if len(selected) >= limit:
            return False
        key = (item[1], item[2])
        if key in selected_keys:
            return False
        selected.append(item)
        selected_keys.add(key)
        return True

    # These chunks are output first so joining/truncation cannot hide an explicit budget.
    for item in sorted((item for item in candidates if item[4]), key=lambda value: (value[1], value[2])):
        add(item)

    early_summary = [
        item for item in candidates
        if item[1] <= 5 and any(keyword in item[3] for keyword in BUSINESS_KEYWORDS)
    ]
    for item in sorted(early_summary, key=lambda value: (value[1], value[2])):
        if len(selected) >= min(4, limit):
            break
        add(item)

    for item in sorted(candidates, key=lambda value: (-value[0], value[1], value[2])):
        if len(selected) >= limit:
            break
        add(item)

    return "\n\n".join(
        f"[page {page_no}]\n{chunk}" for _, page_no, _, chunk, _ in selected
    )[:max_chars]
