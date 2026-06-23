from __future__ import annotations

import re

KEYWORDS = (
    "\uc0ac\uc5c5", "\ubaa9\uc801", "\uc694\uad6c", "\uae30\ub2a5", "\uc81c\uc548", "\uc81c\ucd9c",
    "\ud3c9\uac00", "\ubc30\uc810", "\uacc4\uc57d", "\uc77c\uc815", "\uc608\uc0b0", "\ubcf4\uc548",
)
BUSINESS_KEYWORDS = ("\uc0ac\uc5c5\uba85", "\uc0ac\uc5c5\uae30\uac04", "\uc0ac\uc5c5\ube44", "\ucd94\uc9c4\ubc30\uacbd", "\ud544\uc694\uc131", "\ub3c4\uc785", "\ubb3c\ud488", "\uc0b0\ucd9c\ubb3c")


def select_analysis_context(pages: list[tuple[int, str]], max_chars: int) -> str:
    """Select substantive excerpts while always retaining the early RFP summary."""
    candidates: list[tuple[int, int, int, str]] = []
    for page_no, text in pages:
        cleaned = re.sub(r"\s+", " ", text).strip()
        if not cleaned:
            continue
        for start in range(0, len(cleaned), 800):
            chunk = cleaned[start : start + 800]
            if re.search(r"\.{4,}", chunk):
                continue
            score = sum(chunk.count(keyword) for keyword in KEYWORDS)
            score += 5 * sum(chunk.count(keyword) for keyword in BUSINESS_KEYWORDS)
            candidates.append((score, page_no, start, chunk))

    if not candidates:
        candidates = [(0, page_no, 0, re.sub(r"\s+", " ", text).strip()) for page_no, text in pages if text.strip()]

    limit = max(1, max_chars // 800)
    selected: list[tuple[int, int, int, str]] = []
    selected_keys: set[tuple[int, int]] = set()
    early_summary = [
        item for item in candidates
        if item[1] <= 5 and any(keyword in item[3] for keyword in BUSINESS_KEYWORDS)
    ]
    for item in sorted(early_summary, key=lambda value: (value[1], value[2])):
        if len(selected) >= min(3, limit):
            break
        selected.append(item)
        selected_keys.add((item[1], item[2]))

    for item in sorted(candidates, key=lambda value: (-value[0], value[1], value[2])):
        if len(selected) >= limit:
            break
        key = (item[1], item[2])
        if key not in selected_keys:
            selected.append(item)
            selected_keys.add(key)

    selected.sort(key=lambda value: (value[1], value[2]))
    return "\n\n".join(
        f"[page {page_no}]\n{chunk}" for _, page_no, _, chunk in selected
    )[:max_chars]