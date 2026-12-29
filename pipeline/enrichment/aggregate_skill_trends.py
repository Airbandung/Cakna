from api.query_helpers import load_tech_role_names
from api.sql import TECH_JOBS_CTE
from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)


def generate_skill_trends():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cursor.execute("DELETE FROM skill_trends")
            cursor.execute(
                TECH_JOBS_CTE
                + """
                INSERT INTO skill_trends
                (
                    skill_id,
                    month,
                    demand_count
                )
                SELECT
                    js.skill_id,
                    DATE_TRUNC('month', j.posted_at)::date AS month,
                    COUNT(DISTINCT tech_jobs.job_id)::integer AS demand_count
                FROM tech_jobs
                JOIN jobs j
                    ON j.job_id = tech_jobs.job_id
                JOIN job_skills js
                    ON js.job_id = tech_jobs.job_id
                WHERE j.posted_at IS NOT NULL
                GROUP BY
                    js.skill_id,
                    DATE_TRUNC('month', j.posted_at)::date
                ON CONFLICT (skill_id, month)
                DO UPDATE SET
                    demand_count = EXCLUDED.demand_count
                """,
                (role_names,),
            )
        conn.commit()
    finally:
        conn.close()

    logger.info("Skill trends generated (deduplicated tech roles only)")


if __name__ == "__main__":
    generate_skill_trends()