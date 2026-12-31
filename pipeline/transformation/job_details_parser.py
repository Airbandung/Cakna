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
_EMPLOYMENT_LABELS = {
    "job schedule",
    "employment type",
    "position type",
    "schedule",
    "job type",
    "contract type",
    "work type",
    "time type",
}
_CANONICAL_EMPLOYMENT_TYPES = {
    "full time": "Full time",
    "full-time": "Full time",
    "part time": "Part time",
    "part-time": "Part time",
    "fte": "Full time",
    "ft permanent": "Full time",
    "permanent": "Full time",
    "regular": "Full time",
    "regular employee": "Full time",
    "internship": "Internship",
    # JobStreet's label, so both sources share one category.
    "contract": "Contract/Temp",
    "temporary": "Contract/Temp",
    "freelance": "Contract/Temp",
}
_EMPLOYMENT_PHRASE_PATTERN = re.compile(
    r"""
    (?:
        \bthis\s+is\s+(?:a|an)\s+(?:flexible\s+)?
        (?P<phrase_a>full[\s-]time|part[\s-]time|contract|permanent|internship|temporary|freelance)
        \s+(?:position|role|opportunity|job)\b
      | \boffered\s+on\s+(?:a|an)\s+
        (?P<phrase_b>full[\s-]time|part[\s-]time|contract|permanent|temporary|freelance)
        \s+basis\b
      | ^\s*(?P<phrase_c>full[\s-]time|part[\s-]time)\s+regular\s*$
      | \b(?:job|work|employment)\s+type\s*:[\s*]*
        (?P<phrase_d>full[\s-]time|part[\s-]time|contract|permanent|internship|temporary|freelance)\b
        (?!\s+or\b)
      | \b(?:this\s+(?:is\s+(?:a|an)\s+)?|permanent,?\s+)
        (?P<phrase_e>full[\s-]time|part[\s-]time),?\s+
        (?:[\w-]+\s+){0,2}(?:position|role|opportunity|job)\b
    )
    """,
    re.IGNORECASE | re.VERBOSE | re.MULTILINE,
)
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


def _normalize_employment_label(raw_value: Optional[str]) -> Optional[str]:
    text = _known_text(raw_value)
    if not text:
        return None
    first_part = re.split(r"[,(]", text, maxsplit=1)[0].strip()
    return _CANONICAL_EMPLOYMENT_TYPES.get(first_part.casefold())


def _job_schedule(description: Optional[str]) -> Optional[str]:
    if not description:
        return None

    lines = description.splitlines()
    for index, line in enumerate(lines):
        cleaned_line = line.replace("**", "").strip()
        label, separator, value = cleaned_line.partition(":")
        if label.strip().casefold() not in _EMPLOYMENT_LABELS:
            continue
        if separator:
            return _normalize_employment_label(value)

        for candidate in lines[index + 1 :]:
            candidate = candidate.replace("**", "").strip()
            if not candidate:
                continue
            if candidate.rstrip(":").casefold() in _JOB_SCHEDULE_HEADINGS:
                return None
            return _normalize_employment_label(candidate)
    return None


def parse_employment_type(
    title: Optional[str],
    description: Optional[str],
    source_value: Optional[str] = None,
) -> Optional[str]:
    known_source_value = _known_text(source_value)
    if known_source_value:
        return _CANONICAL_EMPLOYMENT_TYPES.get(
            known_source_value.casefold(), known_source_value
        )

    schedule = _job_schedule(description)
    if schedule:
        return schedule

    if title:
        if re.search(r"\bintern(?:ship)?\b", title, re.IGNORECASE):
            return "Internship"
        if re.search(r"\b(?:contract|freelance)\b", title, re.IGNORECASE):
            return "Contract/Temp"

    if description:
        phrase_match = _EMPLOYMENT_PHRASE_PATTERN.search(description)
        if phrase_match:
            return _normalize_employment_label(phrase_match[phrase_match.lastgroup])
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
