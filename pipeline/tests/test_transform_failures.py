import os

from psycopg2.extras import Json

from database.connection import get_db_connection
from transformation.transform_jobs import transform_jobs

SOURCE = "transform_failure_test"


def test_bad_job_stays_pending_without_blocking_others():
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            for job_id, title in (("bad", "x" * 256), ("good", "Data Engineer")):
                cursor.execute(
                    "INSERT INTO raw_jobs (source, external_job_id, raw_data) "
                    "VALUES (%s, %s, %s)",
                    (SOURCE, job_id, Json({"job_title": title})),
                )

        transform_jobs(source=SOURCE)

        with conn, conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT r.external_job_id, r.processing_status,
                       r.error_message IS NOT NULL, j.job_id IS NOT NULL
                FROM raw_jobs r LEFT JOIN jobs j ON j.raw_job_id = r.raw_job_id
                WHERE r.source = %s ORDER BY r.external_job_id
                """,
                (SOURCE,),
            )
            assert cursor.fetchall() == [
                ("bad", "pending", True, False),
                ("good", "processed", False, True),
            ]
    finally:
        with conn, conn.cursor() as cursor:
            cursor.execute("DELETE FROM jobs WHERE source = %s", (SOURCE,))
            cursor.execute("DELETE FROM raw_jobs WHERE source = %s", (SOURCE,))
        conn.close()
