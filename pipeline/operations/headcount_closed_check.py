"""Mark saved Headcount jobs closed or open, to match what Headcount lists now."""

import random

from database.connection import get_db_connection
from ingestion.sources.headcount_source import (
    SOURCE_NAME,
    is_headcount_job_listed,
    request_headcount_page,
)
from main import pipeline_lock
from operations.headcount_sync import with_network_retries
from utils.logger import get_logger

logger = get_logger(__name__)
# The API allows pages this large only when job_id is the only field.
ID_PAGE_SIZE = 1000
MAX_LISTED_IDS = 10_000
# The free plan allows 1,000 requests a day, and each confirmation uses one.
MAX_CONFIRMATIONS = 500


def listed_job_ids() -> set[str]:
    """Fetch the IDs of all jobs that Headcount lists now."""
    ids: set[str] = set()
    cursor = None
    for _ in range(MAX_LISTED_IDS // ID_PAGE_SIZE):
        payload = with_network_retries(
            lambda: request_headcount_page(
                ID_PAGE_SIZE, cursor, sort="updated", fields="job_id"
            )
        )
        ids.update(job["job_id"] for job in payload["data"])
        # A missing key is an error, not the last page.
        cursor = payload["next_cursor"]
        if cursor is None:
            if not ids:
                raise RuntimeError("Headcount listed no jobs. Nothing was changed.")
            return ids
    raise RuntimeError(f"Headcount lists more than {MAX_LISTED_IDS} jobs.")


def find_closed_jobs(listed: set[str]) -> list[str]:
    """Return our open jobs that are not listed and that Headcount confirms are gone."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT external_job_id FROM jobs "
                "WHERE source = %s AND is_active IS NOT FALSE",
                (SOURCE_NAME,),
            )
            open_ids = {row[0] for row in cursor.fetchall()}
    finally:
        conn.close()

    # Jobs can leave the search without closing, so confirm each missing one.
    missing = sorted(open_ids - listed)
    # A random pick, so jobs that are still current cannot block the rest every week.
    checked = random.sample(missing, min(len(missing), MAX_CONFIRMATIONS))
    closed = [
        job_id
        for job_id in checked
        if not with_network_retries(lambda: is_headcount_job_listed(job_id))
    ]
    logger.info(
        "Headcount closed-job check: %s open, %s missing from the list, "
        "%s checked, %s closed.",
        len(open_ids), len(missing), len(checked), len(closed),
    )
    return closed


def close_jobs(job_ids: list[str]) -> None:
    """Mark these jobs as closed in the database."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE jobs SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP "
                "WHERE source = %s AND external_job_id = ANY(%s)",
                (SOURCE_NAME, job_ids),
            )
        conn.commit()
    finally:
        conn.close()


def reopen_jobs(listed: set[str]) -> None:
    """Reopen jobs this check closed earlier that Headcount lists again."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Jobs whose own saved data says they are inactive stay closed.
            cursor.execute(
                "UPDATE jobs SET is_active = TRUE, updated_at = CURRENT_TIMESTAMP "
                "WHERE source = %s AND external_job_id = ANY(%s) "
                "AND is_active IS FALSE AND metadata->>'is_active' = 'true'",
                (SOURCE_NAME, list(listed)),
            )
            logger.info("Headcount closed-job check: %s reopened.", cursor.rowcount)
        conn.commit()
    finally:
        conn.close()


# Locked from the first request to the last update, so no import can run in between.
@pipeline_lock()
def main() -> None:
    listed = listed_job_ids()
    # Finish every request first, so a failed one changes nothing.
    closed = find_closed_jobs(listed)
    reopen_jobs(listed)
    close_jobs(closed)


if __name__ == "__main__":
    main()
