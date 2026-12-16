import json
from typing import List, Optional

from database.connection import get_db_connection
from transformation.location_resolver import resolve_location
from utils.logger import get_logger
from transformation.salary_parser import (
    detect_salary_currency,
    parse_salary,
    parse_salary_from_description,
)
from transformation.work_arrangement import parse_work_arrangement

logger = get_logger(__name__)


def get_pending_jobs(
    external_job_ids: Optional[List[str]] = None
):
    if external_job_ids == []:
        return []

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            if external_job_ids is None:
                cursor.execute(
                    """
                    SELECT raw_job_id, external_job_id, raw_data
                    FROM raw_jobs
                    WHERE processing_status = 'pending'
                    """
                )
            else:
                cursor.execute(
                    """
                    SELECT raw_job_id, external_job_id, raw_data
                    FROM raw_jobs
                    WHERE processing_status = 'pending'
                      AND source = 'jobstreet_kaggle'
                      AND external_job_id = ANY(%s)
                    """,
                    (external_job_ids,),
                )
            jobs = cursor.fetchall()
    finally:
        conn.close()

    return jobs


def mark_raw_jobs_pending(external_job_ids: List[str]) -> None:
    unique_ids = list(dict.fromkeys(external_job_ids))
    if not unique_ids:
        return

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE raw_jobs
                    SET
                        processing_status = 'pending',
                        processed_at = NULL,
                        error_message = NULL
                    WHERE source = 'jobstreet_kaggle'
                      AND external_job_id = ANY(%s)
                    """,
                    (unique_ids,),
                )
                if cursor.rowcount != len(unique_ids):
                    raise RuntimeError(
                        "Could not reset every requested job for reprocessing: "
                        f"expected {len(unique_ids)}, updated {cursor.rowcount}"
                    )
    finally:
        conn.close()

def get_or_create_company(cursor, company_name):

    cursor.execute(
        """
        SELECT company_id
        FROM companies
        WHERE name = %s
        """,
        (company_name,)
    )

    result = cursor.fetchone()

    if result:
        return result[0]


    cursor.execute(
        """
        INSERT INTO companies(name)
        VALUES(%s)
        RETURNING company_id
        """,
        (company_name,)
    )

    company_id = cursor.fetchone()[0]

    return company_id

def get_or_create_location(cursor, location):

    cursor.execute(
        """
        SELECT location_id
        FROM locations
        WHERE
            city IS NOT DISTINCT FROM %s
        AND district IS NOT DISTINCT FROM %s
        AND locality IS NOT DISTINCT FROM %s
        AND state IS NOT DISTINCT FROM %s
        AND country = %s
        """,
        (
            location["city"],
            location["district"],
            location["locality"],
            location["state"],
            location["country"]
        )
    )


    result = cursor.fetchone()

    if result:
        return result[0]


    cursor.execute(
        """
        INSERT INTO locations(
            city,
            district,
            locality,
            state,
            country
        )
        VALUES(%s,%s,%s,%s,%s)
        RETURNING location_id
        """,
        (
            location["city"],
            location["district"],
            location["locality"],
            location["state"],
            location["country"]
        )
    )


    return cursor.fetchone()[0]
    
def insert_job(
    cursor,
    raw_job_id,
    external_job_id,
    raw_data,
    company_id,
    location_id,
    salary_min,
    salary_max,
    salary_currency,
    work_arrangement,
    salary_period,
):

    cursor.execute(
        """
        INSERT INTO jobs (
            raw_job_id,
            source,
            external_job_id,
            company_id,
            location_id,
            title,
            description,
            employment_type,
            salary_min,
            salary_max,
            salary_currency,
            salary_period,
            work_arrangement,
            posted_at,
            metadata
        )
        VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s
        )
        ON CONFLICT (source, external_job_id)
        DO UPDATE SET
            raw_job_id = EXCLUDED.raw_job_id,
            company_id = EXCLUDED.company_id,
            location_id = EXCLUDED.location_id,
            title = EXCLUDED.title,
            description = EXCLUDED.description,
            employment_type = EXCLUDED.employment_type,
            salary_min = EXCLUDED.salary_min,
            salary_max = EXCLUDED.salary_max,
            salary_currency = EXCLUDED.salary_currency,
            salary_period = EXCLUDED.salary_period,
            work_arrangement = EXCLUDED.work_arrangement,
            posted_at = EXCLUDED.posted_at,
            metadata = EXCLUDED.metadata,
            updated_at = CURRENT_TIMESTAMP
        RETURNING job_id
        """,
        (
            raw_job_id,
            "jobstreet_kaggle",
            external_job_id,
            company_id,
            location_id,
            raw_data.get("job_title"),
            raw_data.get("descriptions"),
            raw_data.get("type"),
            salary_min,
            salary_max,
            salary_currency,
            salary_period,
            work_arrangement,
            raw_data.get("listingDate"),
            json.dumps(raw_data),
        )
    )

    result = cursor.fetchone()

    if result:
        return result[0]

    return None

# 5. Mark raw job as completed  <-- ADD HERE
def mark_raw_job_processed(cursor, raw_job_id):

    cursor.execute(
        """
        UPDATE raw_jobs
        SET
            processing_status = 'processed',
            processed_at = CURRENT_TIMESTAMP,
            error_message = NULL
        WHERE raw_job_id = %s
        """,
        (raw_job_id,)
    )


def transform_jobs(
    external_job_ids: Optional[List[str]] = None
) -> None:

    jobs = get_pending_jobs(external_job_ids)

    logger.info(f"Processing {len(jobs)} jobs")

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                for raw_job in jobs:
                    raw_job_id = raw_job[0]
                    external_job_id = raw_job[1]
                    raw_data = raw_job[2]

                    raw_location = raw_data.get("location")

                    if isinstance(raw_location, str) and raw_location.strip():
                        location = resolve_location(cursor, raw_location)
                        location_id = get_or_create_location(cursor, location)
                    else:
                        location_id = None
                        logger.warning(
                            f"Job {external_job_id} has no usable location; "
                            "storing it without a location"
                        )

                    company_id = get_or_create_company(
                        cursor,
                        raw_data["company"]
                    )
                    work_arrangement = parse_work_arrangement(
                        raw_data.get("descriptions")
                    )
                    salary_text = raw_data.get("salary")
                    salary_min, salary_max, salary_period = parse_salary(
                        salary_text
                    )
                    salary_currency = detect_salary_currency(salary_text)
                    if salary_min is None and salary_max is None:
                        (
                            salary_min,
                            salary_max,
                            salary_period,
                            salary_currency,
                        ) = parse_salary_from_description(
                            raw_data.get("descriptions")
                        )

                    cursor.execute(
                        """
                        DELETE FROM job_skills js
                        USING jobs j
                        WHERE js.job_id = j.job_id
                          AND js.skill_type = 'technical'
                          AND j.source = %s
                          AND j.external_job_id = %s
                          AND j.description IS DISTINCT FROM %s
                        """,
                        (
                            "jobstreet_kaggle",
                            external_job_id,
                            raw_data.get("descriptions"),
                        ),
                    )

                    cursor.execute(
                        """
                        DELETE FROM job_benefits jb
                        USING jobs j
                        WHERE jb.job_id = j.job_id
                          AND j.source = %s
                          AND j.external_job_id = %s
                          AND j.description IS DISTINCT FROM %s
                        """,
                        (
                            "jobstreet_kaggle",
                            external_job_id,
                            raw_data.get("descriptions"),
                        ),
                    )

                    insert_job(
                        cursor,
                        raw_job_id,
                        external_job_id,
                        raw_data,
                        company_id,
                        location_id,
                        salary_min,
                        salary_max,
                        salary_currency,
                        work_arrangement,
                        salary_period
                    )
                    mark_raw_job_processed(cursor, raw_job_id)
    finally:
        conn.close()

    logger.info("Transformation complete")
    
if __name__ == "__main__":
    transform_jobs()