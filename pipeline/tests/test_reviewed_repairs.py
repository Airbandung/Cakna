import os

import pytest
from psycopg2.extras import Json

from database.apply_reviewed_repairs import _review_location_repairs
from database.connection import get_db_connection


@pytest.mark.parametrize("other_location", [None, "Another source location"])
def test_location_repair_rejects_shared_location(other_location):
    assert os.getenv("DB_NAME") == "job_market_smoke"
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO malaysia_geo_reference (name, type, country)
                VALUES ('Review test state', 'STATE', 'Malaysia')
                """
            )
            cursor.execute(
                "INSERT INTO locations (city) VALUES (%s) RETURNING location_id",
                ("Review test city",),
            )
            location_id = cursor.fetchone()[0]
            for external_id, raw_location in (
                ("review-1", "Reviewed source location"),
                ("review-2", other_location),
            ):
                cursor.execute(
                    """
                    INSERT INTO raw_jobs (source, external_job_id, raw_data)
                    VALUES (%s, %s, %s) RETURNING raw_job_id
                    """,
                    ("review-test", external_id, Json({"location": raw_location})),
                )
                raw_job_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO jobs
                        (raw_job_id, source, external_job_id, location_id, title)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (raw_job_id, "review-test", external_id, location_id, "Test"),
                )

            review = {
                "review_decision": "APPROVE",
                "raw_location": "Reviewed source location",
                "proposed_state": "Review test state",
                "job_count": "1",
                "location_ids": "1",
                "current_states": "[missing]",
            }
            with pytest.raises(RuntimeError, match="shared with other source locations"):
                _review_location_repairs(cursor, [review])
            cursor.execute(
                "SELECT state FROM locations WHERE location_id = %s",
                (location_id,),
            )
            assert cursor.fetchone()[0] is None
    finally:
        conn.rollback()
        conn.close()
