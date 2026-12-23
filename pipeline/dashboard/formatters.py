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
    "about the role", "about us", "benefits", "duties", "education",
    "essential criteria", "experience", "job description", "job descriptions",
    "job highlights", "job requirements", "key duties / responsibilities",
    "key responsibilities", "qualifications", "requirements", "responsibilities",
    "roles & responsibilities", "roles and responsibilities", "skills",
    "what we offer", "what we're looking for", "what you will do",
    "what you'll do", "who you are", "your role",
}
DESCRIPTION_BULLET_PATTERN = re.compile(r"^(?:[-*•●▪◦‣·]|\d+[.)])\s*(\S.*)$")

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


def _format_job_description(description: Optional[str]) -> str:
    if not description or not description.strip():
        return "No description available."

    text = re.sub(r"<br\s*/?>", "\n", description, flags=re.IGNORECASE)
    text = re.sub(r"<li\b[^>]*>", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"</(?:p|div|li|ul|ol|h[1-6])\s*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = html.unescape(re.sub(r"<[^>]*>", "", text))
    # Some source descriptions encode bullet points with this private-use glyph.
    text = text.replace("\uf0b7", "\n• ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    entries: List[Tuple[str, str]] = []
    for raw_line in text.split("\n"):
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            entries.append(("blank", ""))
            continue

        inline_heading = re.match(r"^([^:]{2,60}):\s*(.*)$", line)
        heading_key = (
            inline_heading.group(1).strip().lower()
            if inline_heading
            else line.rstrip(":").strip().lower()
        )
        if line.endswith(":") or heading_key in DESCRIPTION_SECTION_HEADINGS:
            heading_text = (
                inline_heading.group(1).strip()
                if inline_heading
                and heading_key in DESCRIPTION_SECTION_HEADINGS
                else line.rstrip(":").strip()
            )
            entries.append(("heading", heading_text))
            if (
                inline_heading
                and heading_key in DESCRIPTION_SECTION_HEADINGS
                and inline_heading.group(2).strip()
            ):
                entries.append(("text", inline_heading.group(2).strip()))
            continue

        bullet = DESCRIPTION_BULLET_PATTERN.match(line)
        if bullet:
            entries.append(("bullet", bullet.group(1).strip()))
        else:
            entries.append(("text", line))

    formatted_lines: List[str] = []
    index = 0
    while index < len(entries):
        kind, value = entries[index]
        if kind != "heading":
            formatted_lines.append(
                "" if kind == "blank" else f"- {value}" if kind == "bullet" else value
            )
            index += 1
            continue

        end = index + 1
        while end < len(entries) and entries[end][0] != "heading":
            end += 1
        section_entries = entries[index + 1 : end]
        if formatted_lines and formatted_lines[-1]:
            formatted_lines.append("")
        formatted_lines.append(f"**{value}**")
        for section_kind, section_value in section_entries:
            if section_kind == "blank":
                formatted_lines.append("")
            elif section_kind == "bullet":
                formatted_lines.append(f"- {section_value}")
            else:
                formatted_lines.append(section_value)
        index = end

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


