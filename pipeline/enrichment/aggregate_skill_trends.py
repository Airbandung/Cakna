from api.query_helpers import _build_tech_jobs_cte, load_tech_role_names
from api.sql import POSTED_AT_SQL
from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)


def generate_skill_trends():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cte_sql, cte_params = _build_tech_jobs_cte(load_tech_role_names(cursor))
            cursor.execute("DELETE FROM skill_trends")
            cursor.execute(
                cte_sql
                + f"""
                INSERT INTO skill_trends
                (
                    skill_id,
                    month,
                    demand_count
                )
                SELECT
                    js.skill_id,
                    DATE_TRUNC('month', {POSTED_AT_SQL})::date AS month,
                    COUNT(DISTINCT tech_jobs.job_id)::integer AS demand_count
                FROM tech_jobs
                JOIN jobs j
                    ON j.job_id = tech_jobs.job_id
                JOIN job_skills js
                    ON js.job_id = tech_jobs.job_id
                WHERE j.posted_at IS NOT NULL
                GROUP BY
                    js.skill_id,
                    DATE_TRUNC('month', {POSTED_AT_SQL})::date
                ON CONFLICT (skill_id, month)
                DO UPDATE SET
                    demand_count = EXCLUDED.demand_count
                """,
                cte_params,
            )
        conn.commit()
    finally:
        conn.close()

    logger.info("Skill trends generated (deduplicated tech roles only)")


if __name__ == "__main__":
    generate_skill_trends()