from __future__ import annotations

import re

FALLBACK_KEYWORDS = {
    "BIZ": ("\uc0ac\uc5c5", "\ubaa9\uc801", "\ubc30\uacbd", "\uc608\uc0b0", "\uae30\uac04", "\uc77c\uc815"),
    "REQ": ("\uc694\uad6c", "\uae30\ub2a5", "\uc2dc\uc2a4\ud15c", "\uad6c\ucd95", "\uc131\ub2a5"),
    "GUIDE": ("\uc81c\uc548", "\uc791\uc131", "\uc81c\ucd9c", "\uc591\uc2dd", "\uc720\uc758"),
    "DOC": ("\uc11c\ub958", "\uc99d\ube59", "\uc81c\ucd9c", "\ub4f1\ub85d", "\ud655\uc778"),
    "EVAL": ("\ud3c9\uac00", "\ubc30\uc810", "\uc810\uc218", "\uc2ec\uc0ac", "\uae30\uc900"),
    "ETC": ("\uacc4\uc57d", "\uc9c8\uc758", "\ub2f5\ubcc0", "\ubcf4\uc548", "\uc704\ud5d8", "\ud2b9\uc774"),
}


def build_fallback_responses(document_text: str, result_types: list[str]) -> dict[str, str]:
    """Create labelled, document-only results when Ollama cannot respond."""
    lines = [
        re.sub(r"\s+", " ", line).strip()
        for line in document_text.splitlines()
        if len(re.sub(r"\s+", " ", line).strip()) >= 20
    ]
    responses: dict[str, str] = {}
    for code in result_types:
        keywords = FALLBACK_KEYWORDS.get(code, ())
        ranked = sorted(
            lines,
            key=lambda line: sum(line.count(keyword) for keyword in keywords),
            reverse=True,
        )
        selected = [line for line in ranked if any(keyword in line for keyword in keywords)][:4]
        if not selected:
            selected = lines[:4]
        evidence = "\n".join(f"- {line[:360]}" for line in selected)
        if not evidence:
            evidence = "- \ubb38\uc11c \ub0b4\uc6a9 \ud655\uc778 \ud544\uc694"
        responses[code] = (
            "**\uc790\ub3d9 \ucd94\ucd9c \uacb0\uacfc** (AI \uc751\ub2f5 \uc9c0\uc5f0\uc73c\ub85c \ubb38\uc11c \uadfc\uac70\ub9cc \uc81c\uacf5)\n\n"
            + evidence
            + "\n\n\uc6d0\ubb38 \ud655\uc778 \ud6c4 \ud65c\uc6a9\ud558\uc138\uc694."
        )
    return responses
