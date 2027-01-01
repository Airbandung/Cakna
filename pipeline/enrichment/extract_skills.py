"""Find the technical skills each job mentions."""

import argparse
from typing import Iterator, List, Sequence, Set, Tuple

from psycopg2.extensions import cursor as Cursor

from api.query_helpers import load_tech_role_names
from api.sql import ALL_TECH_JOBS_CTE
from database.connection import get_db_connection
from enrichment.skill_extractor import (
    SkillAlias,
    compile_skill_aliases,
    extract_skill_ids_from_compiled,
)
from utils.logger import get_logger

logger = get_logger(__name__)

BATCH_SIZE = 10_000


def _chunk_pairs(
    pairs: Sequence[Tuple[int, int]],
    chunk_size: int = BATCH_SIZE,
) -> Iterator[Tuple[List[int], List[int]]]:
    """Split a long list into smaller groups for the database."""
    for start in range(0, len(pairs), chunk_size):
        chunk = pairs[start : start + chunk_size]
        yield [pair[0] for pair in chunk], [pair[1] for pair in chunk]


def load_skill_aliases(cursor: Cursor) -> List[SkillAlias]:
    """Read the skills and the different ways each one can be written."""
    cursor.execute(
        """
        SELECT sa.skill_id, sa.alias, s.name, sa.match_type
        FROM skill_aliases sa
        JOIN skills s ON s.skill_id = sa.skill_id
        ORDER BY s.name, sa.alias
        """
    )
    skill_aliases = [SkillAlias(*row) for row in cursor.fetchall()]
    if not skill_aliases:
        raise RuntimeError(
            "The skill catalog is empty. Apply migration "
            "002_add_skill_alias_catalog.sql before extracting skills."
        )
    return skill_aliases


def extract_skills(tech_only: bool = False) -> None:
    """Compare the skills found now with those saved, then save only the changes."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        try:
            skill_aliases = load_skill_aliases(cursor)
            compiled_aliases = compile_skill_aliases(skill_aliases)

            if tech_only:
                role_names = load_tech_role_names(cursor)
                cursor.execute(
                    ALL_TECH_JOBS_CTE
                    + """
                    SELECT js.job_id, js.skill_id
                    FROM job_skills js
                    JOIN tech_jobs ON tech_jobs.job_id = js.job_id
                    WHERE js.skill_type = 'technical'
                    """,
                    (role_names,),
                )
                existing_pairs: Set[Tuple[int, int]] = set(cursor.fetchall())
                cursor.execute(
                    ALL_TECH_JOBS_CTE
                    + """
                    SELECT j.job_id, j.title, j.description
                    FROM jobs j
                    JOIN tech_jobs ON tech_jobs.job_id = j.job_id
                    """,
                    (role_names,),
                )
            else:
                cursor.execute(
                    """
                    SELECT job_id, skill_id
                    FROM job_skills
                    WHERE skill_type = 'technical'
                    """
                )
                existing_pairs = set(cursor.fetchall())
                cursor.execute("SELECT job_id, title, description FROM jobs")

            jobs = cursor.fetchall()
            scope_label = " (tech-only)" if tech_only else ""
            logger.info(f"Processing {len(jobs)} jobs{scope_label}")

            desired_pairs: Set[Tuple[int, int]] = set()
            for job_id, title, description in jobs:
                matched_ids = extract_skill_ids_from_compiled(
                    f"{title or ''}\n{description or ''}",
                    compiled_aliases,
                )
                for skill_id in matched_ids:
                    desired_pairs.add((job_id, skill_id))

            # Saved before but no longer found, and found now but not yet saved.
            stale_pairs = sorted(existing_pairs - desired_pairs)
            new_pairs = sorted(desired_pairs - existing_pairs)

            for job_ids, skill_ids in _chunk_pairs(stale_pairs):
                cursor.execute(
                    """
                    DELETE FROM job_skills AS js
                    USING unnest(%s::bigint[], %s::bigint[]) AS stale(job_id, skill_id)
                    WHERE js.job_id = stale.job_id
                      AND js.skill_id = stale.skill_id
                      AND js.skill_type = 'technical'
                    """,
                    (job_ids, skill_ids),
                )

            for job_ids, skill_ids in _chunk_pairs(new_pairs):
                cursor.execute(
                    """
                    INSERT INTO job_skills (job_id, skill_id, skill_type)
                    SELECT job_id, skill_id, 'technical'
                    FROM unnest(%s::bigint[], %s::bigint[]) AS new_row(job_id, skill_id)
                    ON CONFLICT (job_id, skill_id) DO NOTHING
                    """,
                    (job_ids, skill_ids),
                )

            conn.commit()
            logger.info(
                f"Skill extraction complete{scope_label} "
                f"(inserted={len(new_pairs)}, deleted={len(stale_pairs)}, "
                f"unchanged={len(desired_pairs & existing_pairs)})."
            )
        finally:
            cursor.close()
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract technical skills from jobs.")
    parser.add_argument(
        "--tech-only",
        action="store_true",
        help="Process only recognized tech roles.",
    )
    args = parser.parse_args()
    extract_skills(tech_only=args.tech_only)
