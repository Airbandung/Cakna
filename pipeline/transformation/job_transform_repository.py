"""Read raw jobs from the database and save the cleaned ones."""

import json
from typing import Any, Dict, List, Optional, Tuple

from psycopg2.extensions import cursor as Cursor

from database.connection import get_db_connection


def get_pending_jobs(
    external_job_ids: Optional[List[str]] = None,
    source: Optional[str] = None,
) -> List[Tuple[int, str, Dict[str, Any], str]]:
    """Return jobs waiting to be cleaned, for one source or a list of IDs."""
    if external_job_ids == []:
        return []

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            if external_job_ids is None and source is None:
                cursor.execute(
                    """
                    SELECT raw_job_id, external_job_id, raw_data, source
                    FROM raw_jobs
                    WHERE processing_status = 'pending'
                    """
                )
            elif external_job_ids is None:
                cursor.execute(
                    """
                    SELECT raw_job_id, external_job_id, raw_data, source
                    FROM raw_jobs
                    WHERE processing_status = 'pending'
                      AND source = %s
                    """,
                    (source,),
                )
            else:
                cursor.execute(
                    """
                    SELECT raw_job_id, external_job_id, raw_data, source
                    FROM raw_jobs
                    WHERE processing_status = 'pending'
                      AND source = %s
                      AND external_job_id = ANY(%s)
                    """,
                    (source or "jobstreet_kaggle", external_job_ids),
                )
            return cursor.fetchall()
    finally:
        conn.close()


def mark_raw_jobs_pending(
    external_job_ids: List[str],
    source: str = "jobstreet_kaggle",
) -> None:
    """Mark jobs to be cleaned again."""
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
                    WHERE source = %s
                      AND external_job_id = ANY(%s)
                    """,
                    (source, unique_ids),
                )
                if cursor.rowcount != len(unique_ids):
                    raise RuntimeError(
                        "Could not reset every requested job for reprocessing: "
                        f"expected {len(unique_ids)}, updated {cursor.rowcount}"
                    )
    finally:
        conn.close()


def get_or_create_company(cursor: Cursor, company_name: str) -> int:
    """Return the company's ID, adding the company if it is new."""
    cursor.execute(
        "SELECT company_id FROM companies WHERE name = %s",
        (company_name,),
    )
    result = cursor.fetchone()
    if result:
        return result[0]

    cursor.execute(
        "INSERT INTO companies(name) VALUES(%s) RETURNING company_id",
        (company_name,),
    )
    return cursor.fetchone()[0]


def get_or_create_location(cursor: Cursor, location: Dict[str, Any]) -> int:
    """Return the location's ID, adding the location if it is new."""
    city = location["city"]
    district = location["district"]
    locality = location["locality"]
    state = location["state"]
    country = location["country"]
    cursor.execute(
        """
        SELECT location_id
        FROM locations
        WHERE city IS NOT DISTINCT FROM %s
          AND district IS NOT DISTINCT FROM %s
          AND locality IS NOT DISTINCT FROM %s
          AND state IS NOT DISTINCT FROM %s
          AND country IS NOT DISTINCT FROM %s
        """,
        (city, district, locality, state, country),
    )
    result = cursor.fetchone()
    if result:
        return result[0]

    cursor.execute(
        """
        INSERT INTO locations(city, district, locality, state, country)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING location_id
        """,
        (city, district, locality, state, country),
    )
    result = cursor.fetchone()
    if result:
        return result[0]

    cursor.execute(
        """
        SELECT location_id
        FROM locations
        WHERE city IS NOT DISTINCT FROM %s
          AND state IS NOT DISTINCT FROM %s
          AND country IS NOT DISTINCT FROM %s
        ORDER BY
            (district IS NOT DISTINCT FROM %s) DESC,
            (locality IS NOT DISTINCT FROM %s) DESC
        LIMIT 1
        """,
        (city, state, country, district, locality),
    )
    result = cursor.fetchone()
    if result:
        return result[0]

    raise RuntimeError("Location insert conflicted but no matching row was found")


def insert_job(
    cursor: Cursor,
    raw_job_id: int,
    external_job_id: str,
    raw_data: Dict[str, Any],
    company_id: Optional[int],
    location_id: Optional[int],
    salary_min: Optional[float],
    salary_max: Optional[float],
    salary_currency: Optional[str],
    work_arrangement: str,
    salary_period: Optional[str],
    employment_type: Optional[str],
    seniority_level: Optional[str],
    required_experience_years: Optional[int],
    source: str = "jobstreet_kaggle",
) -> Optional[int]:
    """Save a cleaned job, or update it if we already have it."""
    cursor.execute(
        """
        INSERT INTO jobs (
            raw_job_id, source, external_job_id, company_id, location_id,
            title, url, description, employment_type, salary_min, salary_max,
            salary_currency, salary_period, work_arrangement, seniority_level,
            required_experience_years, is_active, posted_at, metadata
        )
        VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (source, external_job_id)
        DO UPDATE SET
            raw_job_id = EXCLUDED.raw_job_id,
            company_id = EXCLUDED.company_id,
            location_id = EXCLUDED.location_id,
            title = EXCLUDED.title,
            url = EXCLUDED.url,
            description = EXCLUDED.description,
            employment_type = EXCLUDED.employment_type,
            salary_min = EXCLUDED.salary_min,
            salary_max = EXCLUDED.salary_max,
            salary_currency = EXCLUDED.salary_currency,
            salary_period = EXCLUDED.salary_period,
            work_arrangement = COALESCE(
                NULLIF(EXCLUDED.work_arrangement, 'Unknown'),
                jobs.work_arrangement
            ),
            seniority_level = EXCLUDED.seniority_level,
            required_experience_years = EXCLUDED.required_experience_years,
            is_active = EXCLUDED.is_active,
            expired_at = CASE
                WHEN EXCLUDED.is_active THEN NULL
                ELSE jobs.expired_at
            END,
            posted_at = EXCLUDED.posted_at,
            metadata = EXCLUDED.metadata,
            updated_at = CURRENT_TIMESTAMP
        RETURNING job_id
        """,
        (
            raw_job_id,
            source,
            external_job_id,
            company_id,
            location_id,
            raw_data.get("job_title"),
            raw_data.get("url"),
            raw_data.get("descriptions"),
            employment_type,
            salary_min,
            salary_max,
            salary_currency,
            salary_period,
            work_arrangement,
            seniority_level,
            required_experience_years,
            raw_data.get("is_active", True),
            raw_data.get("listingDate"),
            json.dumps(raw_data),
        ),
    )
    result = cursor.fetchone()
    return result[0] if result else None


def mark_raw_job_processed(cursor: Cursor, raw_job_id: int) -> None:
    """Record that the job was cleaned successfully."""
    cursor.execute(
        """
        UPDATE raw_jobs
        SET
            processing_status = 'processed',
            processed_at = CURRENT_TIMESTAMP,
            error_message = NULL
        WHERE raw_job_id = %s
        """,
        (raw_job_id,),
    )


def mark_raw_job_failed(cursor: Cursor, raw_job_id: int, error_message: str) -> None:
    """Save the error. The job keeps waiting, so it is tried again next time."""
    cursor.execute(
        "UPDATE raw_jobs SET error_message = %s WHERE raw_job_id = %s",
        (error_message, raw_job_id),
    )


def delete_stale_technical_skills(
    cursor: Cursor,
    source: str,
    external_job_id: str,
    description: Optional[str],
) -> None:
    """Remove a job's old skills if its description has changed."""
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
        (source, external_job_id, description),
    )


def delete_stale_benefits(
    cursor: Cursor,
    source: str,
    external_job_id: str,
    description: Optional[str],
) -> None:
    """Remove a job's old benefits if its description has changed."""
    cursor.execute(
        """
        DELETE FROM job_benefits jb
        USING jobs j
        WHERE jb.job_id = j.job_id
          AND j.source = %s
          AND j.external_job_id = %s
          AND j.description IS DISTINCT FROM %s
        """,
        (source, external_job_id, description),
    )
