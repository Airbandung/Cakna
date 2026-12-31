"""Turn raw jobs into clean records with a company, location and salary."""

from typing import Any, Dict, List, Optional

import psycopg2
from psycopg2.extensions import cursor as Cursor

from database.connection import get_db_connection
from transformation.location_resolver import resolve_location
from transformation.job_transform_repository import (
    delete_stale_benefits,
    delete_stale_technical_skills,
    get_or_create_company,
    get_or_create_location,
    get_pending_jobs,
    insert_job,
    mark_raw_job_failed,
    mark_raw_job_processed,
    mark_raw_jobs_pending,  # noqa: F401
)
from transformation.salary_parser import (
    detect_salary_currency,
    parse_salary,
    parse_salary_from_description,
)
from transformation.job_details_parser import (
    parse_employment_type,
    parse_required_experience_years,
    parse_seniority_level,
)
from transformation.work_arrangement import parse_work_arrangement
from utils.logger import get_logger

logger = get_logger(__name__)


def _parse_job_fields(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Read the salary, job type, level and similar details of one job."""
    work_arrangement = parse_work_arrangement(
        raw_data.get("descriptions"),
        title=raw_data.get("job_title"),
    )
    # Trust the source's own value over our guess from the text.
    source_work_arrangement = raw_data.get("work_arrangement")
    if (
        isinstance(source_work_arrangement, str)
        and source_work_arrangement.strip().casefold()
        not in {"", "unknown", "none", "null", "n/a"}
    ):
        work_arrangement = source_work_arrangement.strip()

    salary_text = raw_data.get("salary")
    salary_min, salary_max, salary_period = parse_salary(salary_text)
    salary_currency = detect_salary_currency(salary_text)
    if salary_min is None and salary_max is None:
        (
            salary_min,
            salary_max,
            salary_period,
            salary_currency,
        ) = parse_salary_from_description(raw_data.get("descriptions"))

    return {
        "work_arrangement": work_arrangement,
        "employment_type": parse_employment_type(
            raw_data.get("job_title"),
            raw_data.get("descriptions"),
            raw_data.get("type"),
        ),
        "seniority_level": parse_seniority_level(raw_data.get("job_title")),
        "required_experience_years": parse_required_experience_years(
            raw_data.get("descriptions")
        ),
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_period": salary_period,
        "salary_currency": salary_currency,
    }


def _transform_job(
    cursor: Cursor,
    raw_job_id: int,
    external_job_id: str,
    raw_data: Dict[str, Any],
    job_source: str,
) -> None:
    """Clean and save one job. A missing company or location is allowed."""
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

    raw_company = raw_data.get("company")
    if isinstance(raw_company, str) and raw_company.strip():
        company_id = get_or_create_company(
            cursor,
            raw_company.strip(),
        )
    else:
        company_id = None
        logger.warning(
            f"Job {external_job_id} has no usable company name; "
            "storing it without a company"
        )
    fields = _parse_job_fields(raw_data)
    description = raw_data.get("descriptions")

    delete_stale_technical_skills(
        cursor,
        job_source,
        external_job_id,
        description,
    )
    delete_stale_benefits(
        cursor,
        job_source,
        external_job_id,
        description,
    )

    insert_job(
        cursor,
        raw_job_id,
        external_job_id,
        raw_data,
        company_id,
        location_id,
        fields["salary_min"],
        fields["salary_max"],
        fields["salary_currency"],
        fields["work_arrangement"],
        fields["salary_period"],
        fields["employment_type"],
        fields["seniority_level"],
        fields["required_experience_years"],
        source=job_source,
    )
    mark_raw_job_processed(cursor, raw_job_id)


def transform_jobs(
    external_job_ids: Optional[List[str]] = None,
    source: Optional[str] = None,
) -> None:
    """Clean all waiting jobs. One bad job does not stop the others."""
    jobs = get_pending_jobs(external_job_ids, source)
    logger.info(f"Processing {len(jobs)} jobs")

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                for raw_job_id, external_job_id, raw_data, job_source in jobs:
                    # Lets us undo just this job if it fails.
                    cursor.execute("SAVEPOINT transform_job")
                    try:
                        _transform_job(
                            cursor, raw_job_id, external_job_id, raw_data, job_source
                        )
                    except (psycopg2.DataError, psycopg2.IntegrityError) as exc:
                        # The job stays pending, which the nightly report flags.
                        cursor.execute("ROLLBACK TO SAVEPOINT transform_job")
                        mark_raw_job_failed(cursor, raw_job_id, str(exc))
                        logger.error(f"Job {external_job_id} was skipped: {exc}")
                    cursor.execute("RELEASE SAVEPOINT transform_job")
    finally:
        conn.close()

    logger.info("Transformation complete")


if __name__ == "__main__":
    transform_jobs()
