from typing import List, Tuple

from database.connection import get_db_connection
from enrichment.requirement_parser import (
    JobRequirement,  # noqa: F401
    RequirementPattern,  # noqa: F401
    extract_requirements_from_text,
)
from enrichment.requirement_repository import (
    load_requirement_patterns,
    create_requirements_schema,
    replace_job_requirements,
)
from utils.logger import get_logger

logger = get_logger(__name__)


def extract_job_requirements() -> int:
    conn = get_db_connection()
    job_count = 0
    requirements: List[Tuple[int, str, str, str, str]] = []
    try:
        with conn:
            with conn.cursor() as cursor:
                patterns = load_requirement_patterns(cursor)
                create_requirements_schema(cursor)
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

                replace_job_requirements(cursor, requirements)
    finally:
        conn.close()

    logger.info(
        f"Extracted {len(requirements)} language and education requirement "
        f"records from {job_count} jobs."
    )
    return len(requirements)


if __name__ == "__main__":
    extract_job_requirements()
