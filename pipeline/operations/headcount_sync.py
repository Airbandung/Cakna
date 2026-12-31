"""Poll Headcount updates for the configured Malaysian job titles."""

import argparse
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional, TypeVar

import requests

from database.connection import get_db_connection
from ingestion.sources.headcount_source import (
    HeadcountIncompleteExtraction,
    PAGE_SIZE,
    REQUESTED_TITLE_PATTERN,
    SOURCE_NAME,
    TITLE_QUERY,
    count_headcount_jobs,
    extract_headcount_jobs,
)
from main import positive_int, run_pipeline
from utils.logger import get_logger

logger = get_logger(__name__)
OVERLAP = timedelta(hours=1)
DEFAULT_MAX_RECORDS = 100
MIN_WINDOW_STEP = timedelta(minutes=1)
# Waits between attempts when the network drops, e.g. just after the Mac wakes.
NETWORK_RETRY_DELAYS = (15, 60, 180, 300)
NETWORK_ERRORS = (
    requests.ConnectionError,
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
)
T = TypeVar("T")
SYNC_SCOPE = f"MY|{TITLE_QUERY}|{REQUESTED_TITLE_PATTERN.pattern}"


def parse_timestamp(value: str) -> datetime:
    """Read a date and time from the command line. It must include a timezone."""
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use an ISO timestamp with a timezone.") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise argparse.ArgumentTypeError("Timestamp must include a timezone.")
    return timestamp.astimezone(timezone.utc)


def with_network_retries(request: Callable[[], T]) -> T:
    """Try a request again after a wait if the connection fails."""
    for delay in NETWORK_RETRY_DELAYS:
        try:
            return request()
        except NETWORK_ERRORS as exc:
            logger.warning(
                "Headcount connection failed (%s); retrying in %s seconds.",
                type(exc).__name__, delay,
            )
            time.sleep(delay)
    return request()


def choose_window(
    since: datetime, checkpoint: datetime, until: datetime, max_records: int
) -> tuple[datetime, datetime]:
    """Shorten a backlog window so one run can finish it within its budget.

    The API lists newest jobs first, so a window that exceeds the budget cannot be
    checkpointed. Ending the window earlier takes the oldest changes first and
    leaves the rest for later runs.
    """
    page_size = min(PAGE_SIZE, max_records)
    capacity = max_records // page_size * page_size

    def fits(start: datetime, end: datetime) -> bool:
        # Stay below capacity: a full last page may still return another cursor.
        return with_network_retries(lambda: count_headcount_jobs(start, end)) < capacity

    if fits(since, until):
        return since, until
    # Drop the overlap only if the window cannot move past the checkpoint with it.
    for start in dict.fromkeys((since, checkpoint)):
        low, high = checkpoint, until
        while high - low > MIN_WINDOW_STEP:
            middle = low + (high - low) / 2
            if fits(start, middle):
                low = middle
            else:
                high = middle
        if low > checkpoint:
            return start, low
    raise RuntimeError(
        f"More than {max_records} Headcount records changed within one minute of "
        f"{checkpoint.isoformat()}; run a manual sync with a higher --max-records."
    )


def sync(
    initial_since: Optional[datetime] = None,
    max_records: int = DEFAULT_MAX_RECORDS,
) -> None:
    """Fetch and load the jobs that changed since the last successful run."""
    if max_records < 1:
        raise ValueError("max_records must be greater than zero")
    if initial_since is not None and (
        initial_since.tzinfo is None or initial_since.utcoffset() is None
    ):
        raise ValueError("Initial timestamp must include a timezone.")
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT pg_try_advisory_lock(hashtext(%s), hashtext(%s))",
                ("headcount_sync", SOURCE_NAME),
            )
            lock_result = cursor.fetchone()
            if lock_result is None:
                raise RuntimeError("Could not check the Headcount advisory lock.")
            if not lock_result[0]:
                raise RuntimeError("Another Headcount sync is already running.")
            cursor.execute(
                """
                SELECT query, last_successful_until
                FROM headcount_sync_state
                WHERE scope = %s
                """,
                (SOURCE_NAME,),
            )
            state = cursor.fetchone()
            cursor.execute("SELECT CURRENT_TIMESTAMP")
            time_result = cursor.fetchone()
            if time_result is None:
                raise RuntimeError("Could not determine the Headcount sync end time.")
            until = time_result[0]
        conn.commit()

        if state is None:
            if initial_since is None:
                raise ValueError("The first sync requires --since with a timezone.")
            since = checkpoint = initial_since
        else:
            saved_query, previous_until = state
            if initial_since is not None:
                raise ValueError("--since is only allowed when no checkpoint exists.")
            if saved_query != SYNC_SCOPE:
                raise RuntimeError(
                    "Headcount sync scope changed; establish a new baseline before resuming."
                )
            checkpoint = previous_until
            # Go back a little, so late updates are not missed.
            since = checkpoint - OVERLAP

        if since >= until:
            raise ValueError("Sync start must be before the current database time.")

        now = until
        since, until = choose_window(since, checkpoint, now, max_records)
        logger.info("Headcount sync window: %s to %s", since, until)
        if until < now:
            logger.warning(
                "Headcount backlog exceeds %s records; syncing the oldest changes "
                "first. Later runs continue from %s.",
                max_records, until,
            )
        try:
            jobs = with_network_retries(
                lambda: extract_headcount_jobs(
                    updated_since=since,
                    updated_until=until,
                    max_api_records=max_records,
                )
            )
        except HeadcountIncompleteExtraction as exc:
            if not exc.jobs.empty:
                logger.warning(
                    "Processing %s fetched jobs from an incomplete window.",
                    len(exc.jobs),
                )
                run_pipeline(exc.jobs, source=SOURCE_NAME, tech_only=True)
            raise
        if not jobs.empty:
            run_pipeline(jobs, source=SOURCE_NAME, tech_only=True)

        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO headcount_sync_state
                    (scope, query, last_successful_until)
                VALUES (%s, %s, %s)
                ON CONFLICT (scope) DO UPDATE
                SET query = EXCLUDED.query,
                    last_successful_until = EXCLUDED.last_successful_until
                """,
                (SOURCE_NAME, SYNC_SCOPE, until),
            )
        conn.commit()
        logger.info("Headcount sync completed with %s accepted jobs.", len(jobs))
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--since",
        type=parse_timestamp,
        help="Starting timestamp for the first sync, including a timezone.",
    )
    parser.add_argument(
        "--max-records",
        type=positive_int,
        default=DEFAULT_MAX_RECORDS,
        help="Maximum fresh-job records requested per run (default: 100).",
    )
    args = parser.parse_args()
    sync(args.since, max_records=args.max_records)


if __name__ == "__main__":
    main()
