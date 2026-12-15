import re
from typing import Dict, List, Optional, Tuple

from database.connection import get_db_connection
from enrichment.constant import (
    ROLE_CONTEXT_REQUIRED,
    ROLE_EXCLUSIONS,
    ROLE_RULES,
)
from utils.logger import get_logger

logger = get_logger(__name__)

ROLE_PATTERNS = {
    role: [
        re.compile(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", re.IGNORECASE)
        for keyword in keywords
    ]
    for role, keywords in ROLE_RULES.items()
}
ROLE_EXCLUSION_PATTERNS = {
    role: [
        re.compile(
            r"(?<!\w)" + re.escape(keyword) + r"(?!\w)",
            re.IGNORECASE,
        )
        for keyword in keywords
    ]
    for role, keywords in ROLE_EXCLUSIONS.items()
}
ROLE_CONTEXT_PATTERNS = {
    role: [
        re.compile(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", re.IGNORECASE)
        for keyword in keywords
    ]
    for role, keywords in ROLE_CONTEXT_REQUIRED.items()
}
QA_QC_PATTERN = re.compile(r"(?<!\w)qa/qc(?!\w)", re.IGNORECASE)
QA_QC_TECH_CONTEXT_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in ("software", "automation", "test", "testing", "selenium")
]


def classify_role(title: Optional[str]) -> Tuple[Optional[str], float]:
    if not title:
        return None, 0.0

    if QA_QC_PATTERN.search(title) and any(
        pattern.search(title) for pattern in QA_QC_TECH_CONTEXT_PATTERNS
    ):
        return "QA Engineer", 1.0

    for role, patterns in ROLE_PATTERNS.items():
        if not any(pattern.search(title) for pattern in patterns):
            continue
        context_patterns = ROLE_CONTEXT_PATTERNS.get(role, [])
        if context_patterns and not any(
            pattern.search(title) for pattern in context_patterns
        ):
            continue
        if any(
            pattern.search(title)
            for pattern in ROLE_EXCLUSION_PATTERNS.get(role, [])
        ):
            continue
        return role, 1.0

    return None, 0.0


def get_or_create_role(cursor, role: str) -> int:
    cursor.execute(
        """
        INSERT INTO job_roles(name)
        VALUES(%s)
        ON CONFLICT(name)
        DO UPDATE SET name = EXCLUDED.name
        RETURNING role_id
        """,
        (role,),
    )
    return cursor.fetchone()[0]


def classify_jobs() -> int:
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM job_role_mapping mapping
                    USING job_roles roles
                    WHERE mapping.role_id = roles.role_id
                      AND mapping.role_type = 'primary'
                      AND roles.name = ANY(%s)
                    """,
                    (list(ROLE_RULES),),
                )
                cursor.execute("SELECT job_id, title FROM jobs ORDER BY job_id")
                jobs = cursor.fetchall()

                role_ids: Dict[str, int] = {}
                mappings: List[Tuple[int, int, str, float]] = []
                for job_id, title in jobs:
                    role, confidence = classify_role(title)
                    if role is None:
                        continue

                    if role not in role_ids:
                        role_ids[role] = get_or_create_role(cursor, role)
                    mappings.append(
                        (job_id, role_ids[role], "primary", confidence)
                    )

                cursor.executemany(
                    """
                    INSERT INTO job_role_mapping
                        (job_id, role_id, role_type, confidence)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (job_id) WHERE role_type = 'primary'
                    DO UPDATE SET
                        role_id = EXCLUDED.role_id,
                        confidence = EXCLUDED.confidence
                    """,
                    mappings,
                )
    finally:
        conn.close()

    logger.info(f"Classified {len(mappings)} jobs from title matches.")
    return len(mappings)


if __name__ == "__main__":
    classify_jobs()