from typing import List

from database.connection import get_db_connection
from enrichment.skill_extractor import SkillAlias, extract_skills_from_text
from utils.logger import get_logger

logger = get_logger(__name__)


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
            skill_ids = {
                alias.skill_name: alias.skill_id for alias in skill_aliases
            }

            cursor.execute("SELECT job_id, title, description FROM jobs")
            jobs = cursor.fetchall()
            logger.info(f"Processing {len(jobs)} jobs")

            for count, (job_id, title, description) in enumerate(jobs, start=1):
                matched_names = extract_skills_from_text(
                    f"{title or ''}\n{description or ''}",
                    skill_aliases,
                )
                matched_ids = [
                    skill_ids[skill_name] for skill_name in matched_names
                ]

                if matched_ids:
                    cursor.execute(
                        """
                        DELETE FROM job_skills
                        WHERE job_id = %s
                          AND skill_type = 'technical'
                          AND skill_id <> ALL(%s::bigint[])
                        """,
                        (job_id, matched_ids),
                    )
                else:
                    cursor.execute(
                        """
                        DELETE FROM job_skills
                        WHERE job_id = %s
                          AND skill_type = 'technical'
                        """,
                        (job_id,),
                    )

                for skill_id in matched_ids:
                    cursor.execute(
                        """
                        INSERT INTO job_skills(job_id, skill_id, skill_type)
                        VALUES(%s, %s, 'technical')
                        ON CONFLICT(job_id, skill_id) DO NOTHING
                        """,
                        (job_id, skill_id),
                    )

                if count % 1000 == 0:
                    conn.commit()

            conn.commit()
        finally:
            cursor.close()
    finally:
        conn.close()

    logger.info("Skill extraction complete.")


if __name__ == "__main__":
    extract_skills()
