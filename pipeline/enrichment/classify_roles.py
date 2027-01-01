"""Give each job a role, such as Data Engineer, based mostly on its title."""

from typing import List

from database.connection import get_db_connection
from enrichment.role_classifier import (
    IT_TECHNICIAN_DESCRIPTION_PATTERNS as IT_TECHNICIAN_DESCRIPTION_PATTERNS,
    IT_TECHNICIAN_TITLE_PATTERNS as IT_TECHNICIAN_TITLE_PATTERNS,
    QA_QC_PATTERN as QA_QC_PATTERN,
    QA_QC_TECH_CONTEXT_PATTERNS as QA_QC_TECH_CONTEXT_PATTERNS,
    QA_SOFTWARE_DESCRIPTION_PATTERNS as QA_SOFTWARE_DESCRIPTION_PATTERNS,
    QA_SOFTWARE_TITLE_PATTERNS as QA_SOFTWARE_TITLE_PATTERNS,
    RoleRule as RoleRule,
    _compile_keywords as _compile_keywords,
    classify_role as classify_role,
)
from enrichment.role_repository import (
    RoleMapping,
    delete_catalog_primary_mappings,
    insert_primary_mappings,
    load_jobs_to_classify,
    load_role_catalog as load_role_catalog,
)
from utils.logger import get_logger

logger = get_logger(__name__)


def classify_jobs() -> int:
    """Work out the role of every job again and save the results."""
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                rules = load_role_catalog(cursor)
                role_ids = {rule.name: rule.role_id for rule in rules}
                delete_catalog_primary_mappings(cursor, list(role_ids))
                jobs = load_jobs_to_classify(cursor)

                mappings: List[RoleMapping] = []
                for job_id, title, description in jobs:
                    role, confidence = classify_role(title, rules, description)
                    if role is not None:
                        mappings.append(
                            (job_id, role_ids[role], "primary", confidence)
                        )

                insert_primary_mappings(cursor, mappings)
    finally:
        conn.close()

    logger.info(f"Classified {len(mappings)} jobs from title matches.")
    return len(mappings)


if __name__ == "__main__":
    classify_jobs()
