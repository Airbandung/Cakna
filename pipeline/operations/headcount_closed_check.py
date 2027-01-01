"""Mark saved Headcount jobs closed once Headcount no longer lists them."""

import random

from database.connection import get_db_connection
from ingestion.sources.headcount_source import (
    SOURCE_NAME,
    is_headcount_job_listed,
    request_headcount_page,
)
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
            return ids
    raise RuntimeError(f"Headcount lists more than {MAX_LISTED_IDS} jobs.")


def find_closed_jobs() -> list[str]:
    """Return our open jobs that Headcount no longer lists."""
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
    if not open_ids:
        return []

    listed = listed_job_ids()
    if not listed:
        raise RuntimeError("Headcount listed no jobs. Nothing was changed.")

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


if __name__ == "__main__":
    close_jobs(find_closed_jobs())
