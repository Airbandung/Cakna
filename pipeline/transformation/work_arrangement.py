"""Decide whether a job is remote, hybrid or on-site from its text."""

import re
from typing import Optional

HYBRID_TECH_FOLLOW = (
    r"(?!\s*(?:cloud|apps?|mobile|applications?|systems?|infrastructure|"
    r"architecture|database|databases|environment|network|networks|"
    r"vehicles?|cars?|search|model|models|approach|ai|analytics)\b)"
)

HYBRID_PATTERNS = (
    re.compile(rf"\bhybrid\b{HYBRID_TECH_FOLLOW}", re.IGNORECASE),
    re.compile(r"\b(?:partial(?:ly)?|semi)[-\s]+remote\b", re.IGNORECASE),
    re.compile(
        r"\b\d+\s*(?:days?|x)\s+(?:a\s+week\s+)?(?:in\s+(?:the\s+)?)?"
        r"(?:office|on-?site)\b.{0,45}\b(?:home|wfh|remotely|remote)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"\b\d+\s*(?:days?|x)\s+(?:a\s+week\s+)?(?:at\s+|from\s+)?"
        r"(?:home|wfh|remotely|remote)\b.{0,45}\b(?:office|on-?site)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"\bboth\s+from\s+home\s+and\s+(?:in\s+|at\s+)?(?:the\s+)?office\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bflexible\s+working\s+(?:arrangement|arrangements|model|mode|"
        r"option|options)\b",
        re.IGNORECASE,
    ),
)

REMOTE_PATTERNS = (
    re.compile(
        r"\b(?:fully|100%|100\s+percent|completely|entirely|strictly)"
        r"\s+remote(?:ly)?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bwork(?:ing)?\s+from\s+home\b", re.IGNORECASE),
    re.compile(r"\bwfh\b", re.IGNORECASE),
    re.compile(
        r"\bremote[-\s]+(?:first|only|friendly|work|working|role|position|job|"
        r"opportunity|basis|setup|arrangement|arrangements|mode|model|"
        r"option|options)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bremote\s+status\s*[:\-–]?\s*remote\b",
        re.IGNORECASE,
    ),
)

ONSITE_PATTERNS = (
    re.compile(
        r"\b(?:100%|fully|strictly|full[-\s]?time)\s+on-?site\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:on-?site|in-?office|in-?person)\s+"
        r"(?:role|position|job|work|working|basis|only|mode|model|setup|"
        r"arrangement|arrangements|development)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bwork(?:ing)?\s+(?:on-?site|in\s+(?:the\s+)?office|"
        r"from\s+(?:the\s+)?office)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\boffice[-\s]+based\b", re.IGNORECASE),
    re.compile(
        r"\bworking\s+mode\s*[:\-–]?\s*(?:on-?site|in-?office)\b",
        re.IGNORECASE,
    ),
)


def parse_work_arrangement(text: Optional[str], title: Optional[str] = None) -> str:
    """Check hybrid first, because hybrid ads often mention home and office too."""
    combined = "\n".join(
        part.strip()
        for part in (title, text)
        if isinstance(part, str) and part.strip()
    )
    if not combined:
        return "Unknown"

    for pattern in HYBRID_PATTERNS:
        if pattern.search(combined):
            return "Hybrid"

    for pattern in REMOTE_PATTERNS:
        if pattern.search(combined):
            return "Remote"

    for pattern in ONSITE_PATTERNS:
        if pattern.search(combined):
            return "On-site"

    return "Unknown"
