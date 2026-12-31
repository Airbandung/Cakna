"""Find the languages and education each job asks for."""

import argparse
from typing import List, Tuple

from api.query_helpers import load_tech_role_names
from api.sql import ALL_TECH_JOBS_CTE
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


def extract_job_requirements(tech_only: bool = False) -> int:
    """Find and save requirements, and return how many were found."""
    conn = get_db_connection()
    job_count = 0
    requirements: List[Tuple[int, str, str, str, str]] = []
    try:
        with conn:
            with conn.cursor() as cursor:
                patterns = load_requirement_patterns(cursor)
                create_requirements_schema(cursor)
                if tech_only:
                    role_names = load_tech_role_names(cursor)
                    cursor.execute(
                        ALL_TECH_JOBS_CTE
                        + """
                        SELECT j.job_id, j.description
                        FROM jobs j
                        JOIN tech_jobs ON tech_jobs.job_id = j.job_id
                        """,
                        (role_names,),
                    )
                else:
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

                # A tech-only run must keep the requirements of other jobs.
                replace_job_requirements(
                    cursor,
                    requirements,
                    [job_id for job_id, _ in jobs] if tech_only else None,
                )
    finally:
        conn.close()

    scope_label = " (tech-only)" if tech_only else ""
    logger.info(
        f"Extracted {len(requirements)} language and education requirement "
        f"records from {job_count} jobs{scope_label}."
    )
    return len(requirements)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Extract language and education requirements from jobs."
    )
    parser.add_argument(
        "--tech-only",
        action="store_true",
        help="Process only recognized tech roles.",
    )
    args = parser.parse_args()
    extract_job_requirements(tech_only=args.tech_only)
