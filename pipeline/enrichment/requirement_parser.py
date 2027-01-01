"""Read language and education requirements from a job description.

Each one is marked required, preferred or unclear, using nearby words first and
then the heading above it.
"""

import re
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Pattern, Sequence, Tuple


PREFERRED_STATUS_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?<!\w)(?:preferred|preferably|desirable|advantage|advantageous|bonus|asset)(?!\w)",
        r"(?<!\w)(?:a\s+)?plus(?!\w)",
        r"(?<!\w)nice\s+to\s+have(?!\w)",
        r"(?<!\w)not\s+(?:mandatory|required|compulsory)(?!\w)",
    )
]

REQUIRED_STATUS_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?<!\w)(?:required|mandatory|must|essential|necessary|minimum)(?!\w)",
        r"(?<!\w)at\s+least(?!\w)",
        r"(?<!\w)(?:able|ability)\s+to(?!\w)",
        r"(?<!\w)(?:fluent|proficient|proficiency)(?!\w)",
        r"(?<!\w)(?:good|strong|excellent)\s+command(?!\w)",
        r"(?<!\w)(?:good|strong|excellent|effective|advanced)\s+(?:(?:verbal|written|spoken|english|mandarin|malay|and|,)\s+)*communication(?:\s+skills?)?(?!\w)",
        r"(?<!\w)only\s+[a-z]+\s+is\s+spoken(?!\w)",
        r"(?<!\w)communicate\s+(?:[\w]+\s+){0,3}clearly\s+in(?!\w)",
    )
]

STATUS_PRIORITY = {
    "unclear": 0,
    "preferred": 1,
    "required": 2,
}

REQUIREMENT_HEADINGS = {
    "required": "required",
    "requirement": "required",
    "requirements": "required",
    "key requirement": "required",
    "key requirements": "required",
    "job requirement": "required",
    "job requirements": "required",
    "position requirement": "required",
    "position requirements": "required",
    "basic qualifications": "required",
    "requirements and qualifications": "required",
    "qualification & experience requirements": "required",
    "qualifications & experience": "required",
    "minimum requirements": "required",
    "minimum qualifications": "required",
    "required qualifications": "required",
    "qualifications required": "required",
    "required skills": "required",
    "required skills & experience": "required",
    "required education": "required",
    "essential criteria": "required",
    "must have": "required",
    "what we're looking for": "required",
    "what we are looking for": "required",
    "what you'll need": "required",
    "what you will need": "required",
    "what you bring": "required",
    "preferred": "preferred",
    "preferred qualifications": "preferred",
    "preferred skills": "preferred",
    "desired qualifications": "preferred",
    "nice to have": "preferred",
}
NEUTRAL_HEADINGS = {
    "qualifications", "responsibilities", "duties", "benefits",
    "about us", "about the role", "job description", "what we offer",
}
NESTED_REQUIREMENT_HEADINGS = {
    "education", "formal education", "language", "languages", "skills",
    "knowledge & experience",
}
NON_LANGUAGE_CONTEXT = re.compile(
    r"^\s+(?:labou?r\s+law|law|laws|government|tax|currency|regulations?|passport|citizenship)\b",
    re.IGNORECASE,
)
INLINE_QUALIFICATION_HEADING = re.compile(
    r"^\*{1,2}(qualifications)\*{1,2}\s*:?\s+(.+)$",
    re.IGNORECASE,
)
NON_MANDATORY_EDUCATION = re.compile(
    r"(?<!\w)(?:pursuing|enrolled\s+in|studying\s+(?:for|toward|towards)|"
    r"final\s+year\s+(?:degree|diploma)\s+student|alternatively|"
    r"or\s+(?:(?:an?|equivalent|relevant|related|recognized|professional|"
    r"work)\s+)*(?:experience|qualification|certification))(?!\w)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class JobRequirement:
    """One requirement, with the sentence it came from."""
    requirement_type: str
    requirement_value: str
    requirement_status: str
    evidence: str


@dataclass(frozen=True)
class RequirementPattern:
    """The text to look for. A generic one only says 'degree', not which kind."""
    requirement_type: str
    value: str
    pattern: Pattern
    is_generic: bool


def _clauses(text: str) -> List[str]:
    """Split text into short parts, without breaking 'Ph.D.' at its dots."""
    protected = re.sub(
        r"(?<!\w)ph\.?\s*d\.?(?!\w)",
        lambda match: match.group(0).replace(".", "\0"),
        text,
        flags=re.IGNORECASE,
    )
    return [
        clause.replace("\0", ".").strip()
        for clause in re.split(r"[.!?;:\n•]+", protected)
        if clause.strip()
    ]


_INLINE_HEADING_SPLIT = re.compile(
    r"(?<!\w)("
    + "|".join(
        re.escape(key)
        for key in sorted(REQUIREMENT_HEADINGS, key=len, reverse=True)
        if len(key.split()) >= 2
    )
    + r")\s+(?=[•\-*])",
    re.IGNORECASE,
)


def clauses_with_headings(
    text: str,
) -> Iterator[Tuple[str, Optional[str], Optional[str]]]:
    """Return each part of the text with the status set by its heading."""
    sections: List[Tuple[int, Optional[str], Optional[str]]] = []
    expanded_lines: List[str] = []
    for raw_line in text.splitlines():
        if "•" in raw_line and _INLINE_HEADING_SPLIT.search(raw_line):
            parts = _INLINE_HEADING_SPLIT.split(raw_line)
            # parts alternates: [before, heading, after, heading, after, ...]
            if parts[0].strip():
                expanded_lines.append(parts[0])
            for idx in range(1, len(parts), 2):
                expanded_lines.append(f"{parts[idx]}:")
                if idx + 1 < len(parts) and parts[idx + 1].strip():
                    expanded_lines.append(parts[idx + 1])
        else:
            expanded_lines.append(raw_line)

    for raw_line in expanded_lines:
        line = raw_line.strip()
        if not line:
            continue
        inline_qualification = INLINE_QUALIFICATION_HEADING.match(line)
        marker = re.match(r"^(#{1,6})\s*", line)
        if marker:
            line = line[marker.end():].strip()

        if inline_qualification:
            heading = inline_qualification.group(1)
            separator = ":"
            remainder = inline_qualification.group(2).strip()
            line = remainder
        else:
            prefix, separator, remainder = line.partition(":")
            heading = prefix.strip().strip("*").strip()
        key = re.sub(r"\s+", " ", heading.casefold())
        known = key in REQUIREMENT_HEADINGS or key in NEUTRAL_HEADINGS
        nested = key in NESTED_REQUIREMENT_HEADINGS
        heading_only = not separator or not remainder.strip()
        is_heading = bool(marker or inline_qualification) or (
            (known or nested) and (heading_only or bool(separator))
        ) or (bool(separator) and not remainder.strip() and len(key.split()) <= 10)

        if is_heading:
            if not known and not nested:
                for clause in _clauses(heading):
                    yield clause, None, None
            if marker:
                level = len(marker.group(1))
                if sections and sections[-1][0] == 0:
                    sections.clear()
                while sections and sections[-1][0] >= level:
                    sections.pop()
            else:
                level = 0
                if not nested:
                    sections.clear()

            if key in REQUIREMENT_HEADINGS:
                sections.append((level, REQUIREMENT_HEADINGS[key], heading))
            elif inline_qualification:
                sections.append((level, "required", heading))
            elif nested and sections:
                sections.append((level, sections[-1][1], sections[-1][2]))
            else:
                sections.append((level, None, None))

            if not separator or not remainder.strip():
                continue
            line = remainder.strip()

        status = sections[-1][1] if sections else None
        evidence_heading = sections[-1][2] if sections else None
        for clause in _clauses(line):
            yield clause, status, evidence_heading


def status_for_match(
    clause: str,
    match_start: int,
    match_end: int,
) -> str:
    """Use the closest clue word, such as 'must' or 'preferred', to set the status."""
    cues: List[Tuple[int, int, str]] = []
    for status, patterns in (
        ("preferred", PREFERRED_STATUS_PATTERNS),
        ("required", REQUIRED_STATUS_PATTERNS),
    ):
        for pattern in patterns:
            for cue in pattern.finditer(clause):
                if cue.end() < match_start:
                    distance = match_start - cue.end()
                elif cue.start() > match_end:
                    distance = cue.start() - match_end
                else:
                    distance = 0
                # If two clues are equally close, choose 'preferred'.
                tie_priority = 0 if status == "preferred" else 1
                cues.append((distance, tie_priority, status))

    if not cues:
        return "unclear"
    return min(cues)[2]


def education_matches(
    clause: str,
    patterns: Sequence[RequirementPattern],
) -> List[Tuple[int, int, str]]:
    """Find education levels, dropping 'degree' where a specific level also matches."""
    specific_matches: List[Tuple[int, int, str]] = []
    generic_degree_matches: List[Tuple[int, int, str]] = []

    for rule in patterns:
        if rule.requirement_type != "education":
            continue
        for match in rule.pattern.finditer(clause):
            item = (match.start(), match.end(), rule.value)
            if rule.is_generic:
                generic_degree_matches.append(item)
            else:
                specific_matches.append(item)

    for generic in generic_degree_matches:
        if not any(
            generic[0] < specific[1] and specific[0] < generic[1]
            for specific in specific_matches
        ):
            specific_matches.append(generic)

    return specific_matches


def extract_requirements_from_text(
    text: Optional[str],
    patterns: Sequence[RequirementPattern],
) -> List[JobRequirement]:
    """Return each requirement once, keeping its strongest status."""
    if not text:
        return []

    requirements: Dict[Tuple[str, str], JobRequirement] = {}
    for clause, heading_status, heading in clauses_with_headings(text):
        matches: List[Tuple[int, int, str, str]] = []
        for rule in patterns:
            if rule.requirement_type != "language":
                continue
            for match in rule.pattern.finditer(clause):
                if NON_LANGUAGE_CONTEXT.search(clause[match.end():]):
                    continue
                matches.append((match.start(), match.end(), "language", rule.value))
        matches.extend(
            (start, end, "education", value)
            for start, end, value in education_matches(clause, patterns)
        )

        for start, end, requirement_type, value in matches:
            status = status_for_match(clause, start, end)
            evidence = clause
            # 'Degree or equivalent experience' does not make the degree a must.
            ambiguous_education = (
                requirement_type == "education"
                and heading_status == "required"
                and NON_MANDATORY_EDUCATION.search(clause)
            )
            if status == "unclear" and heading_status and not ambiguous_education:
                status = heading_status
                evidence = f"{heading}: {clause}"
            key = (requirement_type, value)
            existing = requirements.get(key)
            if (
                existing is None
                or STATUS_PRIORITY[status]
                > STATUS_PRIORITY[existing.requirement_status]
            ):
                requirements[key] = JobRequirement(
                    requirement_type=requirement_type,
                    requirement_value=value,
                    requirement_status=status,
                    evidence=evidence[:300],
                )

    return sorted(
        requirements.values(),
        key=lambda item: (item.requirement_type, item.requirement_value),
    )
