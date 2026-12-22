"""Poll Headcount updates for the configured Malaysian job titles."""

import argparse
from datetime import datetime, timedelta, timezone
from typing import Optional

from database.connection import get_db_connection
from ingestion.sources.headcount_source import (
    HeadcountIncompleteExtraction,
    REQUESTED_TITLE_PATTERN,
    SOURCE_NAME,
    TITLE_QUERY,
    extract_headcount_jobs,
)
from main import positive_int, run_pipeline
from utils.logger import get_logger

logger = get_logger(__name__)
OVERLAP = timedelta(hours=1)
DEFAULT_MAX_RECORDS = 100
SYNC_SCOPE = f"MY|{TITLE_QUERY}|{REQUESTED_TITLE_PATTERN.pattern}"


def parse_timestamp(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use an ISO timestamp with a timezone.") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise argparse.ArgumentTypeError("Timestamp must include a timezone.")
    return timestamp.astimezone(timezone.utc)


def sync(
    initial_since: Optional[datetime] = None,
    max_records: int = DEFAULT_MAX_RECORDS,
) -> None:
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
            since = initial_since
        else:
            saved_query, previous_until = state
            if initial_since is not None:
                raise ValueError("--since is only allowed when no checkpoint exists.")
            if saved_query != SYNC_SCOPE:
                raise RuntimeError(
                    "Headcount sync scope changed; establish a new baseline before resuming."
                )
            since = previous_until - OVERLAP

        if since >= until:
            raise ValueError("Sync start must be before the current database time.")

        logger.info("Headcount sync window: %s to %s", since, until)
        try:
            jobs = extract_headcount_jobs(
                updated_since=since,
                updated_until=until,
                max_api_records=max_records,
            )
        except HeadcountIncompleteExtraction as exc:
            if not exc.jobs.empty:
                logger.warning(
                    "Processing %s fetched jobs from an incomplete window.",
                    len(exc.jobs),
                )
                run_pipeline(exc.jobs, source=SOURCE_NAME)
            raise
        if not jobs.empty:
            run_pipeline(jobs, source=SOURCE_NAME)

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
