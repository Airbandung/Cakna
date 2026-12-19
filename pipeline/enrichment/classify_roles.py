import re
from dataclasses import dataclass
from typing import List, Optional, Pattern, Sequence, Tuple

from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

QA_QC_PATTERN = re.compile(r"(?<!\w)qa/qc(?!\w)", re.IGNORECASE)
QA_QC_TECH_CONTEXT_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in ("software", "automation", "test", "testing", "selenium")
]
IT_TECHNICIAN_TITLE_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in ("it technician", "technician")
]
IT_TECHNICIAN_DESCRIPTION_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in (
        "information technology",
        "it helpdesk",
        "it repair",
        "computer hardware",
        "network security",
    )
]
QA_SOFTWARE_TITLE_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in (
        "software",
        "automation",
        "test",
        "testing",
        "selenium",
        "playwright",
        "cypress",
        "api",
        "regression",
        "mobile app",
        "web app",
    )
]
QA_SOFTWARE_DESCRIPTION_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in (
        "software",
        "test case",
        "test cases",
        "automated testing",
        "test automation",
        "selenium",
        "playwright",
        "cypress",
        "api",
        "mobile application",
        "web application",
        "regression testing",
        "ci/cd",
    )
]


@dataclass(frozen=True)
class RoleRule:
    role_id: int
    name: str
    includes: Sequence[Pattern]
    excludes: Sequence[Pattern]
    contexts: Sequence[Pattern]


def _compile_keywords(keywords: Sequence[str]) -> List[Pattern]:
    if any(not keyword.strip() for keyword in keywords):
        raise ValueError("Role catalog keywords must not be empty.")
    return [
        re.compile(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", re.IGNORECASE)
        for keyword in keywords
    ]


def load_role_catalog(cursor) -> List[RoleRule]:
    cursor.execute(
        """
        SELECT roles.role_id, roles.name, catalog.includes,
               catalog.excludes, catalog.contexts
        FROM role_catalog catalog
        JOIN job_roles roles ON roles.role_id = catalog.role_id
        ORDER BY catalog.priority
        """
    )
    rules = [
        RoleRule(
            role_id, name, _compile_keywords(includes),
            _compile_keywords(excludes), _compile_keywords(contexts),
        )
        for role_id, name, includes, excludes, contexts in cursor.fetchall()
    ]
    if not rules:
        raise RuntimeError("The role catalog is empty; apply migration 004.")
    return rules


def classify_role(
    title: Optional[str],
    rules: Sequence[RoleRule],
    description: Optional[str] = None,
) -> Tuple[Optional[str], float]:
    if not title:
        return None, 0.0

    qa_rule = next((rule for rule in rules if rule.name == "QA Engineer"), None)
    if qa_rule is not None and any(
        pattern.search(title) for pattern in qa_rule.includes
    ):
        explicit_title_context = any(
            pattern.search(title) for pattern in QA_SOFTWARE_TITLE_PATTERNS
        )
        description_context = bool(description) and any(
            pattern.search(description) for pattern in QA_SOFTWARE_DESCRIPTION_PATTERNS
        )

        if explicit_title_context or description_context:
            return "QA Engineer", 1.0
        if description is None:
            return "QA Engineer", 1.0
        return None, 0.0

    if QA_QC_PATTERN.search(title) and any(
        pattern.search(title) for pattern in QA_QC_TECH_CONTEXT_PATTERNS
    ):
        if any(rule.name == "QA Engineer" for rule in rules):
            return "QA Engineer", 1.0

    if (
        any(rule.name == "IT Support" for rule in rules)
        and any(pattern.search(title) for pattern in IT_TECHNICIAN_TITLE_PATTERNS)
        and description
        and sum(
            bool(pattern.search(description))
            for pattern in IT_TECHNICIAN_DESCRIPTION_PATTERNS
        ) >= 2
    ):
        return "IT Support", 1.0

    for rule in rules:
        if not any(pattern.search(title) for pattern in rule.includes):
            continue
        if rule.contexts and not any(
            pattern.search(title) for pattern in rule.contexts
        ):
            continue
        if any(pattern.search(title) for pattern in rule.excludes):
            continue
        return rule.name, 1.0

    return None, 0.0


def classify_jobs() -> int:
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                rules = load_role_catalog(cursor)
                role_ids = {rule.name: rule.role_id for rule in rules}
                cursor.execute(
                    """
                    DELETE FROM job_role_mapping mapping
                    USING job_roles roles
                    WHERE mapping.role_id = roles.role_id
                      AND mapping.role_type = 'primary'
                      AND roles.name = ANY(%s)
                    """,
                    (list(role_ids),),
                )
                cursor.execute(
                    "SELECT job_id, title, description FROM jobs ORDER BY job_id"
                )
                jobs = cursor.fetchall()

                mappings: List[Tuple[int, int, str, float]] = []
                for job_id, title, description in jobs:
                    role, confidence = classify_role(title, rules, description)
                    if role is not None:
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
