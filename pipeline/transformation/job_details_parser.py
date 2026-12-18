import re
from typing import Optional


_JOB_SCHEDULE_HEADINGS = {
    "apply before",
    "job category",
    "job identification",
    "job schedule",
    "locations",
    "posting date",
}
_UNKNOWN_VALUES = {"", "none", "null", "unknown", "n/a"}
_EXPERIENCE_PATTERN = re.compile(
    r"""
    \b
    (?P<minimum>minimum\s+)?
    (?P<lower>\d{1,2})
    (?P<range>\s*(?:[-\u2010-\u2015]\s*\d{1,2}|\+))?
    \s*(?:years?|yrs?)\b
    (?:\s+of\b)?
    (?:\s+[a-z][\w/&-]*){0,6}
    \s+experiences?\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _known_text(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None

    text = value.strip()
    if text.casefold() in _UNKNOWN_VALUES:
        return None
    return text


def _job_schedule(description: Optional[str]) -> Optional[str]:
    if not description:
        return None

    lines = description.splitlines()
    for index, line in enumerate(lines):
        label, separator, value = line.partition(":")
        if label.strip().casefold() != "job schedule":
            continue
        if separator:
            return _known_text(value)

        for candidate in lines[index + 1 :]:
            candidate = candidate.strip()
            if not candidate:
                continue
            if candidate.rstrip(":").casefold() in _JOB_SCHEDULE_HEADINGS:
                return None
            return _known_text(candidate)
    return None


def parse_employment_type(
    title: Optional[str],
    description: Optional[str],
    source_value: Optional[str] = None,
) -> Optional[str]:
    known_source_value = _known_text(source_value)
    if known_source_value:
        return known_source_value

    schedule = _job_schedule(description)
    if schedule:
        return schedule

    if title and re.search(r"\bintern\b", title, re.IGNORECASE):
        return "Internship"
    return None


def parse_seniority_level(title: Optional[str]) -> Optional[str]:
    if not title:
        return None

    seniority_markers = (
        ("Intern", r"\bintern(?:ship)?\b"),
        ("Principal", r"\bprincipal\b"),
        ("Staff", r"\bstaff\b"),
        ("Lead", r"\blead\b"),
        ("Senior", r"\b(?:senior|sr\.?)\b"),
        ("Junior", r"\b(?:junior|jr\.?)\b"),
    )
    for level, pattern in seniority_markers:
        if re.search(pattern, title, re.IGNORECASE):
            return level
    return None


def parse_required_experience_years(
    description: Optional[str],
) -> Optional[int]:
    if not description:
        return None

    minimums = set()
    for line in description.splitlines():
        for match in _EXPERIENCE_PATTERN.finditer(line):
            if match.group("minimum") and match.group("range"):
                continue
            minimums.add(int(match.group("lower")))

    if len(minimums) == 1:
        return minimums.pop()
    return None
