"""Read requirement patterns from the database and save what each job needs."""

import re
from typing import List, Optional, Tuple

from psycopg2.extensions import cursor as Cursor
from psycopg2.extras import execute_values

from enrichment.requirement_parser import RequirementPattern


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


def load_requirement_patterns(cursor: Cursor) -> List[RequirementPattern]:
    """Read the patterns. Both languages and education must be present."""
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


def create_requirements_schema(cursor: Cursor) -> None:
    """Create the requirements table if it does not exist yet."""
    cursor.execute(CREATE_REQUIREMENTS_TABLE_SQL)
    cursor.execute(CREATE_REQUIREMENTS_INDEX_SQL)


def replace_job_requirements(
    cursor: Cursor,
    requirements: List[Tuple[int, str, str, str, str]],
    job_ids: Optional[List[int]] = None,
) -> None:
    """Replace requirements for job_ids, or for every job when it is None."""
    if job_ids is None:
        cursor.execute("DELETE FROM public.job_requirements")
    else:
        cursor.execute(
            "DELETE FROM public.job_requirements WHERE job_id = ANY(%s)",
            (job_ids,),
        )
    if requirements:
        execute_values(
            cursor,
            """
            INSERT INTO public.job_requirements (
                job_id,
                requirement_type,
                requirement_value,
                requirement_status,
                evidence
            )
            VALUES %s
            """,
            requirements,
            page_size=1000,
        )
