import re
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Pattern, Sequence, Tuple

from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

PREFERRED_STATUS_PATTERNS = [
    re.compile(
        pattern,
        re.IGNORECASE,
    )
    for pattern in (
        r"(?<!\w)(?:preferred|preferably|desirable|advantage|advantageous|bonus|asset)(?!\w)",
        r"(?<!\w)(?:a\s+)?plus(?!\w)",
        r"(?<!\w)nice\s+to\s+have(?!\w)",
        r"(?<!\w)not\s+(?:mandatory|required|compulsory)(?!\w)",
    )
]

REQUIRED_STATUS_PATTERNS = [
    re.compile(
        pattern,
        re.IGNORECASE,
    )
    for pattern in (
        r"(?<!\w)(?:required|mandatory|must|essential|necessary|minimum)(?!\w)",
        r"(?<!\w)at\s+least(?!\w)",
        r"(?<!\w)(?:able|ability)\s+to(?!\w)",
        r"(?<!\w)(?:fluent|proficient|proficiency)(?!\w)",
        r"(?<!\w)(?:good|strong|excellent)\s+command(?!\w)",
    )
]

STATUS_PRIORITY = {
    "unclear": 0,
    "preferred": 1,
    "required": 2,
}

REQUIREMENT_HEADINGS = {
    "requirement": "required",
    "requirements": "required",
    "job requirement": "required",
    "job requirements": "required",
    "requirements and qualifications": "required",
    "qualification & experience requirements": "required",
    "qualifications & experience": "required",
    "minimum requirements": "required",
    "minimum qualifications": "required",
    "required qualifications": "required",
    "qualifications required": "required",
    "required skills": "required",
    "required education": "required",
    "essential criteria": "required",
    "must have": "required",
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
NESTED_REQUIREMENT_HEADINGS = {"education", "language", "languages", "skills"}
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
    requirement_type: str
    requirement_value: str
    requirement_status: str
    evidence: str


@dataclass(frozen=True)
class RequirementPattern:
    requirement_type: str
    value: str
    pattern: Pattern
    is_generic: bool


def load_requirement_patterns(cursor) -> List[RequirementPattern]:
    cursor.execute(
        """
        SELECT requirement_type, requirement_value, pattern, is_generic
        FROM requirement_patterns
        ORDER BY requirement_type, priority
        """
    )
    patterns = [
        RequirementPattern(kind, value, re.compile(pattern, re.IGNORECASE), generic)
        for kind, value, pattern, generic in cursor.fetchall()
    ]
    if {pattern.requirement_type for pattern in patterns} != {"language", "education"}:
        raise RuntimeError(
            "The requirement catalog is incomplete; apply migration 004."
        )
    return patterns


def _clauses(text: str) -> List[str]:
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


def _clauses_with_headings(
    text: str,
) -> Iterator[Tuple[str, Optional[str], Optional[str]]]:
    sections: List[Tuple[int, Optional[str], Optional[str]]] = []
    for raw_line in text.splitlines():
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


def _status_for_match(
    clause: str,
    match_start: int,
    match_end: int,
) -> str:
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
                tie_priority = 0 if status == "preferred" else 1
                cues.append((distance, tie_priority, status))

    if not cues:
        return "unclear"
    return min(cues)[2]


def _education_matches(
    clause: str, patterns: Sequence[RequirementPattern]
) -> List[Tuple[int, int, str]]:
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
    if not text:
        return []

    requirements: Dict[Tuple[str, str], JobRequirement] = {}
    for clause, heading_status, heading in _clauses_with_headings(text):
        matches: List[Tuple[int, int, str, str]] = []
        for rule in patterns:
            if rule.requirement_type != "language":
                continue
            matches.extend(
                (match.start(), match.end(), "language", rule.value)
                for match in rule.pattern.finditer(clause)
            )
        matches.extend(
            (start, end, "education", value)
            for start, end, value in _education_matches(clause, patterns)
        )

        for start, end, requirement_type, value in matches:
            status = _status_for_match(clause, start, end)
            evidence = clause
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


CREATE_REQUIREMENTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.job_requirements (
    job_id BIGINT NOT NULL
        REFERENCES public.jobs(job_id) ON DELETE CASCADE,
    requirement_type VARCHAR(20) NOT NULL
        CHECK (requirement_type IN ('language', 'education')),
    requirement_value VARCHAR(100) NOT NULL,
    requirement_status VARCHAR(20) NOT NULL
        CHECK (requirement_status IN ('required', 'preferred', 'unclear')),
    evidence TEXT NOT NULL,
    CONSTRAINT job_requirements_pkey
        PRIMARY KEY (job_id, requirement_type, requirement_value)
)
"""

CREATE_REQUIREMENTS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_job_requirements_lookup
ON public.job_requirements (requirement_type, requirement_value, requirement_status)
"""


def extract_job_requirements() -> int:
    conn = get_db_connection()
    job_count = 0
    requirements: List[Tuple[int, str, str, str, str]] = []
    try:
        with conn:
            with conn.cursor() as cursor:
                patterns = load_requirement_patterns(cursor)
                cursor.execute(CREATE_REQUIREMENTS_TABLE_SQL)
                cursor.execute(CREATE_REQUIREMENTS_INDEX_SQL)
                cursor.execute("SELECT job_id, description FROM jobs")
                jobs = cursor.fetchall()
                job_count = len(jobs)

                for job_id, description in jobs:
                    requirements.extend(
                        (
                            job_id,
                            item.requirement_type,
                            item.requirement_value,
                            item.requirement_status,
                            item.evidence,
                        )
                        for item in extract_requirements_from_text(description, patterns)
                    )

                cursor.execute("DELETE FROM public.job_requirements")
                if requirements:
                    cursor.executemany(
                        """
                        INSERT INTO public.job_requirements (
                            job_id,
                            requirement_type,
                            requirement_value,
                            requirement_status,
                            evidence
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        requirements,
                    )
    finally:
        conn.close()

    logger.info(
        f"Extracted {len(requirements)} language and education requirement "
        f"records from {job_count} jobs."
    )
    return len(requirements)


if __name__ == "__main__":
    extract_job_requirements()
