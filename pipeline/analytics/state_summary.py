from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)


def generate_state_summary() -> int:
    conn = get_db_connection()

    try:
        with conn:
            with conn.cursor() as cursor:
                logger.info("Generating state summary...")

                cursor.execute("DELETE FROM state_job_summary")

                cursor.execute(
                    """
                    INSERT INTO state_job_summary (state, total_jobs)
                    SELECT
                        state_geo.name,
                        COUNT(j.job_id)::integer
                    FROM malaysia_geo_reference state_geo
                    LEFT JOIN locations l
                        ON LOWER(l.state) = LOWER(state_geo.name)
                    LEFT JOIN jobs j
                        ON j.location_id = l.location_id
                    WHERE state_geo.type = 'STATE'
                      AND state_geo.country = 'Malaysia'
                    GROUP BY state_geo.geo_id, state_geo.name
                    ORDER BY state_geo.name
                    """
                )

                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM jobs j
                    WHERE NOT EXISTS (
                        SELECT 1
                        FROM locations l
                        JOIN malaysia_geo_reference state_geo
                            ON LOWER(state_geo.name) = LOWER(l.state)
                           AND state_geo.type = 'STATE'
                           AND state_geo.country = 'Malaysia'
                        WHERE l.location_id = j.location_id
                    )
                    """
                )
                result = cursor.fetchone()
                if result is None:
                    raise RuntimeError("Could not count jobs without a state.")
                unlocated_jobs = result[0]
    finally:
        conn.close()

    logger.info(
        "State summary generated; "
        f"{unlocated_jobs} jobs have no matching state boundary."
    )
    return unlocated_jobs


if __name__ == "__main__":
    generate_state_summary()