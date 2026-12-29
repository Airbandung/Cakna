from typing import List, Sequence, Set, Tuple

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
):
    for start in range(0, len(pairs), chunk_size):
        chunk = pairs[start : start + chunk_size]
        yield [pair[0] for pair in chunk], [pair[1] for pair in chunk]


def load_skill_aliases(cursor) -> List[SkillAlias]:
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


def extract_skills() -> None:
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        try:
            skill_aliases = load_skill_aliases(cursor)
            compiled_aliases = compile_skill_aliases(skill_aliases)

            cursor.execute(
                """
                SELECT job_id, skill_id
                FROM job_skills
                WHERE skill_type = 'technical'
                """
            )
            existing_pairs: Set[Tuple[int, int]] = set(cursor.fetchall())

            cursor.execute("SELECT job_id, title, description FROM jobs")
            jobs = cursor.fetchall()
            logger.info(f"Processing {len(jobs)} jobs")

            desired_pairs: Set[Tuple[int, int]] = set()
            for job_id, title, description in jobs:
                matched_ids = extract_skill_ids_from_compiled(
                    f"{title or ''}\n{description or ''}",
                    compiled_aliases,
                )
                for skill_id in matched_ids:
                    desired_pairs.add((job_id, skill_id))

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
                f"Skill extraction complete "
                f"(inserted={len(new_pairs)}, deleted={len(stale_pairs)}, "
                f"unchanged={len(desired_pairs & existing_pairs)})."
            )
        finally:
            cursor.close()
    finally:
        conn.close()


if __name__ == "__main__":
    extract_skills()
