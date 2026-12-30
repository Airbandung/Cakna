"""Formatting and text normalization helpers for dashboard listings."""

import html
import re
from typing import Any, Dict, List, Optional, Tuple

EXPERIENCE_PATTERN = re.compile(
    r"\b(?P<amount>\d{1,2}\s*(?:(?:-|–|to)\s*\d{1,2}|\+)?"
    r")\s*(?:years?|yrs?)\s*(?:of\s+)?"
    r"(?:(?:relevant|professional|work)\s+)?experience\b",
    re.IGNORECASE,
)
PREFERRED_EXPERIENCE_CUE = re.compile(
    r"\b(?:preferred|preferably|desirable|ideally|nice\s+to\s+have)\b",
    re.IGNORECASE,
)
REQUIRED_EXPERIENCE_CUE = re.compile(
    r"\b(?:required|minimum|min\.?|at\s+least|must|essential)\b",
    re.IGNORECASE,
)
COMPANY_EXPERIENCE_CUE = re.compile(
    r"\b(?:company|organization|organisation|business|team|leadership)\s+"
    r"(?:has|have|brings?|holds?)\b",
    re.IGNORECASE,
)
DESCRIPTION_SECTION_HEADINGS = {
    "about the company", "about the job", "about the role", "about us",
    "benefits", "benefits & perks", "benefits and perks", "duties",
    "education", "essential criteria", "experience", "how to apply",
    "job description", "job descriptions", "job highlights", "job overview",
    "job requirements", "job schedule", "job summary",
    "key accountabilities", "key duties / responsibilities",
    "key responsibilities", "minimum qualifications", "nice to have",
    "perks & benefits", "perks and benefits", "preferred qualifications",
    "qualifications", "requirements", "requirements & qualifications",
    "requirements and qualifications", "responsibilities", "role overview",
    "roles & responsibilities", "roles and responsibilities", "skills",
    "team responsibilities", "technical skills", "what we offer",
    "what we're looking for", "what you will do", "what you'll do",
    "who you are", "why join us", "working arrangement", "working hours",
    "your role",
}
DESCRIPTION_BULLET_PATTERN = re.compile(
    r"^(?:[-•●▪◦‣·■⁃]|\*(?!\*)|\d+[.)])\s*(\S.*)$"
)
BOLD_LINE_PATTERN = re.compile(r"^\*\*(.+?)\*\*$")
PRIVATE_USE_BULLETS = ("\uf0b7", "\uf0a7", "\uf0d8", "\uf076")
SCRIPT_STYLE_PATTERN = re.compile(
    r"<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>",
    re.IGNORECASE | re.DOTALL,
)
MAX_HEADING_CHARS = 60
MAX_HEADING_WORDS = 7

def _format_salary(
    minimum: Any,
    maximum: Any,
    currency: Optional[str],
    period: Optional[str],
) -> Optional[str]:
    if minimum is None and maximum is None:
        return None

    amount = (
        f"{minimum:,.0f} - {maximum:,.0f}"
        if minimum is not None and maximum is not None
        else f"{minimum if minimum is not None else maximum:,.0f}"
    )
    suffix = " ".join(part for part in (currency, period) if part)
    return f"Salary: {suffix} {amount}".strip()


def _is_colon_heading(line: str) -> bool:
    if not line.endswith(":"):
        return False
    candidate = line[:-1].strip()
    if not (2 <= len(candidate) <= MAX_HEADING_CHARS):
        return False
    if candidate.endswith((".", "!", "?", ";", ",")):
        return False
    return len(candidate.split()) <= MAX_HEADING_WORDS


def _escape_markdown_math(text: str) -> str:
    # Avoid Streamlit rendering pairs of '$' (e.g. "$5,000 - $8,000") as LaTeX math.
    return re.sub(r"(?<!\\)\$", r"\\$", text)


def _format_job_description(description: Optional[str]) -> str:
    if not description or not description.strip():
        return "No description available."

    text = SCRIPT_STYLE_PATTERN.sub("", description)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<li\b[^>]*>", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"</(?:p|div|li|ul|ol|h[1-6])\s*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = html.unescape(re.sub(r"<[^>]*>", "", text))
    # Some source descriptions encode bullet points with private-use glyphs.
    for glyph in PRIVATE_USE_BULLETS:
        text = text.replace(glyph, "\n• ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    entries: List[Tuple[str, str]] = []
    for raw_line in text.split("\n"):
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            if entries and entries[-1][0] != "blank":
                entries.append(("blank", ""))
            continue

        bold_line = BOLD_LINE_PATTERN.match(line)
        if bold_line:
            bold_text = bold_line.group(1).strip().rstrip(":").strip()
            if bold_text and (
                bold_text.lower() in DESCRIPTION_SECTION_HEADINGS
                or len(bold_text) <= MAX_HEADING_CHARS
            ):
                entries.append(("heading", _escape_markdown_math(bold_text)))
                continue

        inline_heading = re.match(r"^([^:]{2,60}):\s*(.*)$", line)
        heading_key = (
            inline_heading.group(1).strip().lower()
            if inline_heading
            else line.rstrip(":").strip().lower()
        )
        is_known_heading = heading_key in DESCRIPTION_SECTION_HEADINGS
        if is_known_heading or _is_colon_heading(line):
            heading_text = (
                inline_heading.group(1).strip()
                if inline_heading and is_known_heading
                else line.rstrip(":").strip()
            )
            entries.append(("heading", _escape_markdown_math(heading_text)))
            if (
                inline_heading
                and is_known_heading
                and inline_heading.group(2).strip()
            ):
                entries.append(
                    ("text", _escape_markdown_math(inline_heading.group(2).strip()))
                )
            continue

        bullet = DESCRIPTION_BULLET_PATTERN.match(line)
        if bullet:
            entries.append(("bullet", _escape_markdown_math(bullet.group(1).strip())))
        else:
            entries.append(("text", _escape_markdown_math(line)))

    def _emit_entries(items: List[Tuple[str, str]], out: List[str]) -> None:
        for i, (item_kind, item_value) in enumerate(items):
            if item_kind == "blank":
                if out and out[-1] != "":
                    out.append("")
                continue
            if item_kind == "bullet":
                out.append(f"- {item_value}")
                continue
            # Preserve visual line breaks between consecutive plain-text lines.
            next_kind = items[i + 1][0] if i + 1 < len(items) else None
            if next_kind == "text":
                out.append(f"{item_value}  ")
            else:
                out.append(item_value)

    formatted_lines: List[str] = []
    index = 0
    while index < len(entries):
        kind, value = entries[index]
        if kind != "heading":
            end = index + 1
            while end < len(entries) and entries[end][0] != "heading":
                end += 1
            _emit_entries(entries[index:end], formatted_lines)
            index = end
            continue

        end = index + 1
        while end < len(entries) and entries[end][0] != "heading":
            end += 1
        if formatted_lines and formatted_lines[-1] != "":
            formatted_lines.append("")
        formatted_lines.append(f"**{value}**")
        _emit_entries(entries[index + 1 : end], formatted_lines)
        index = end

    while formatted_lines and formatted_lines[-1] == "":
        formatted_lines.pop()

    return "\n".join(formatted_lines).strip() or "No description available."


def _extract_experience_tag(
    description: Optional[str],
    required_experience_years: Any,
) -> Optional[str]:
    if required_experience_years is not None:
        return f"Required experience: {required_experience_years:g} years"
    if not description:
        return None

    for match in EXPERIENCE_PATTERN.finditer(description):
        amount = match.group("amount").strip()
        has_range = bool(re.search(r"[-–]|\bto\b", amount, re.IGNORECASE))
        is_explicit = "+" in amount or has_range
        context = description[max(0, match.start() - 70) : match.end() + 70]
        if PREFERRED_EXPERIENCE_CUE.search(context):
            status = "Preferred"
        elif REQUIRED_EXPERIENCE_CUE.search(context):
            status = "Required"
        elif is_explicit:
            if COMPANY_EXPERIENCE_CUE.search(context):
                continue
            status = None
        else:
            continue

        amount = re.sub(r"\s*(?:-|–|to)\s*", "–", amount, flags=re.IGNORECASE)
        label = f"{amount} years"
        return f"{status} experience: {label}" if status else f"Experience: {label}"

    return None


def _normalize_employment_types(value: Optional[str]) -> List[str]:
    if not value:
        return []

    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [
        item
        for part in text.split(",")
        if (item := part.strip().strip("'\""))
    ]


def _source_badge(listing: Dict[str, Any]) -> str:
    if "source" not in listing:
        return "Source unavailable: restart the dashboard API"
    source = listing["source"]
    if not source:
        return "Source: not recorded"
    label = {
        "jobstreet_kaggle": "Kaggle dataset",
        "headcountlabs": "Headcount",
    }.get(source, source)
    return f"Source: {label}"


