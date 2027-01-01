"""Read job type, level and years of experience from a job ad."""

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
# Longer spans are nearly always a company's history, not a requirement.
_MAX_EXPERIENCE_YEARS = 20
_YEARS_PATTERN = re.compile(
    r"""
    (?<![\w.,$-])
    (?P<lower>\d{1,2})\)?
    (?P<open>\s*(?:[-\u2010-\u2015]|to)\s*\d{1,2}\+?|\s*\+|\s*or\s+more)?
    [\s-]*(?:years?(?:\(s\))?|yrs?)(?!\w)['\u2018\u2019]?
    (?!\s*(?:old\b|degree|contract|full[\s-]time\s+contract))
    """,
    re.IGNORECASE | re.VERBOSE,
)
_EXPERIENCE_LABEL_PATTERN = re.compile(
    r"(?:\bexperience(?:\s+(?:required|level|needed))?|\byears\s+of\s+experience|\byoe)"
    r"\s*(?:\([^)]*\)\s*)?[:+\u2022-]?\s*(?:(?:minimum|min\.?|at\s+least)\s+)?$",
    re.IGNORECASE,
)
_MINIMUM_CUE_PATTERN = re.compile(
    r"(?:\b(?:minimum|min\.?|at\s+least|more\s+than|requires?)|>)(?:\s+of)?"
    r"(?:\s+[a-z]+\s*\()?\s*$",
    re.IGNORECASE,
)
_EXPERIENCE_AFTER_PATTERN = re.compile(
    r"^(?:\s+required\b|(?:\s+of\b)?(?:\s+[^\s.;:]+){0,8}?\s+experiences?\b)",
    re.IGNORECASE,
)
_SKILL_AFTER_PATTERN = re.compile(
    r"^\s+(?:of|in|with|working|building|developing|managing)\b", re.IGNORECASE
)
_NOT_REQUIRED_BEFORE_PATTERN = re.compile(
    r"\b(?:we\s+(?:have|bring)|our|company|team|group|firm|provider)\b[^.;:\u2022]{0,40}$"
    r"|\b(?:backed\s+by|past|last|next|within|first|preferably|preferred:?)\s*"
    r"(?:over\s+|the\s+)?$"
    r"|\bmaxim\w+\s+(?:years\s+of\s+)?(?:experience)?\W*$",
    re.IGNORECASE,
)
_PREFERRED_AFTER_PATTERN = re.compile(
    r"^(?:\s+of)?(?:\s+experiences?)?\s+(?:is\s+|are\s+)?"
    r"(?:preferred|preferably|a\s+plus|an?\s+(?:added\s+)?advantage|desirable)\b",
    re.IGNORECASE,
)


def _known_text(value: Optional[str]) -> Optional[str]:
    """Return the text, or None if it is empty or says something like 'unknown'."""
    if not isinstance(value, str):
        return None

    text = value.strip()
    if text.casefold() in _UNKNOWN_VALUES:
        return None
    return text


def _normalize_employment_label(raw_value: Optional[str]) -> Optional[str]:
    """Turn labels such as 'Permanent' into one standard name."""
    text = _known_text(raw_value)
    if not text:
        return None
    first_part = re.split(r"[,(]", text, maxsplit=1)[0].strip()
    return _CANONICAL_EMPLOYMENT_TYPES.get(first_part.casefold())


def _job_schedule(description: Optional[str]) -> Optional[str]:
    """Find a line such as 'Job type: Full time', or a value on the line below it."""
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
    """Find the job type: the source first, then the title or description."""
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
    """Find the level, such as Senior or Junior, in the job title."""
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
    """Return the highest minimum asked for, since a candidate must meet them all."""
    minimums = []
    heading = ""
    for line in re.sub(r"[*\\#]", "", description or "").splitlines():
        if not line.strip():
            continue
        for match in _YEARS_PATTERN.finditer(line):
            before, after = line[: match.start()], line[match.end() :]
            # "Experience" is often a heading on the line above.
            if not re.search(r"\w", before):
                before = heading + before
            years = int(match["lower"])
            if (
                years > _MAX_EXPERIENCE_YEARS
                or _NOT_REQUIRED_BEFORE_PATTERN.search(before)
                or _PREFERRED_AFTER_PATTERN.search(after)
            ):
                continue
            if (
                _EXPERIENCE_LABEL_PATTERN.search(before)
                or _EXPERIENCE_AFTER_PATTERN.search(after)
                or (
                    (match["open"] or _MINIMUM_CUE_PATTERN.search(before))
                    and _SKILL_AFTER_PATTERN.search(after)
                )
            ):
                minimums.append(years)
        heading = line.strip() + " "
    return max(minimums, default=None)
