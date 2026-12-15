import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

LANGUAGE_ALIASES = {
    "arabic": "Arabic",
    "cantonese": "Cantonese",
    "chinese": "Chinese",
    "english": "English",
    "french": "French",
    "german": "German",
    "hakka": "Hakka",
    "hindi": "Hindi",
    "hokkien": "Hokkien",
    "indonesian": "Indonesian",
    "japanese": "Japanese",
    "korean": "Korean",
    "malay": "Malay",
    "bahasa malaysia": "Malay",
    "bahasa melayu": "Malay",
    "mandarin": "Mandarin",
    "spanish": "Spanish",
    "tamil": "Tamil",
    "thai": "Thai",
    "vietnamese": "Vietnamese",
}

LANGUAGE_PATTERNS = [
    (re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", re.IGNORECASE), name)
    for alias, name in sorted(
        LANGUAGE_ALIASES.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    )
]

EDUCATION_PATTERNS = [
    (
        re.compile(
            r"(?<!\w)(?:ph\.?\s*d\.?|doctorate|doctoral)(?!\w)",
            re.IGNORECASE,
        ),
        "Doctorate",
    ),
    (
        re.compile(
            r"(?<!\w)masters?(?:['’]s)?(?:\s+degree)?(?!\w)",
            re.IGNORECASE,
        ),
        "Master's degree",
    ),
    (
        re.compile(
            r"(?<!\w)bachelors?(?:['’]s)?(?:\s+degree)?(?!\w)",
            re.IGNORECASE,
        ),
        "Bachelor's degree",
    ),
    (
        re.compile(
            r"(?<!\w)associate(?:['’]s)?\s+degree(?!\w)",
            re.IGNORECASE,
        ),
        "Associate degree",
    ),
    (
        re.compile(r"(?<!\w)diploma(?!\w)", re.IGNORECASE),
        "Diploma",
    ),
    (
        re.compile(r"(?<!\w)spm(?!\w)", re.IGNORECASE),
        "SPM",
    ),
    (
        re.compile(r"(?<!\w)stpm(?!\w)", re.IGNORECASE),
        "STPM",
    ),
    (
        re.compile(r"(?<!\w)a[- ]levels?(?!\w)", re.IGNORECASE),
        "A-level",
    ),
    (
        re.compile(r"(?<!\w)degree(?!\s+of)(?!\w)", re.IGNORECASE),
        "Degree",
    ),
]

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


@dataclass(frozen=True)
class JobRequirement:
    requirement_type: str
    requirement_value: str
    requirement_status: str
    evidence: str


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


def _education_matches(clause: str) -> List[Tuple[int, int, str]]:
    specific_matches: List[Tuple[int, int, str]] = []
    generic_degree_matches: List[Tuple[int, int, str]] = []

    for pattern, value in EDUCATION_PATTERNS:
        for match in pattern.finditer(clause):
            item = (match.start(), match.end(), value)
            if value == "Degree":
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
) -> List[JobRequirement]:
    if not text:
        return []

    requirements: Dict[Tuple[str, str], JobRequirement] = {}
    for clause in _clauses(text):
        matches: List[Tuple[int, int, str, str]] = []
        for pattern, value in LANGUAGE_PATTERNS:
            matches.extend(
                (match.start(), match.end(), "language", value)
                for match in pattern.finditer(clause)
            )
        matches.extend(
            (start, end, "education", value)
            for start, end, value in _education_matches(clause)
        )

        for start, end, requirement_type, value in matches:
            status = _status_for_match(clause, start, end)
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
                    evidence=clause[:300],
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
                        for item in extract_requirements_from_text(description)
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
