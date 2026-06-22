from __future__ import annotations

import re

KEYWORDS = (
    "\uc0ac\uc5c5", "\ubaa9\uc801", "\uc694\uad6c", "\uae30\ub2a5", "\uc81c\uc548", "\uc81c\ucd9c",
    "\ud3c9\uac00", "\ubc30\uc810", "\uacc4\uc57d", "\uc77c\uc815", "\uc608\uc0b0", "\ubcf4\uc548",
)


def select_analysis_context(pages: list[tuple[int, str]], max_chars: int) -> str:
    """Select substantive PDF excerpts instead of blindly using its first page."""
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
            candidates.append((score, page_no, start, chunk))
    if not candidates:
        candidates = [(0, page_no, 0, re.sub(r"\s+", " ", text).strip()) for page_no, text in pages if text.strip()]
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    limit = max(1, max_chars // 800)
    selected = sorted(candidates[:limit], key=lambda item: (item[1], item[2]))
    return "\n\n".join(
        f"[page {page_no}]\n{chunk}" for _, page_no, _, chunk in selected
    )[:max_chars]
