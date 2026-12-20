"""Poll Headcount updates for the configured Malaysian job titles."""

import argparse
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import requests

from database.connection import get_db_connection
from ingestion.sources.headcount_source import (
    HeadcountIncompleteExtraction,
    REQUESTED_TITLE_PATTERN,
    SOURCE_NAME,
    TITLE_QUERY,
    extract_headcount_jobs,
    request_headcount_changes_page,
)
from main import positive_int, run_pipeline
from utils.logger import get_logger

logger = get_logger(__name__)
OVERLAP = timedelta(hours=1)
DEFAULT_MAX_RECORDS = 100
SYNC_SCOPE = f"MY|{TITLE_QUERY}|{REQUESTED_TITLE_PATTERN.pattern}"
CHANGES_QUERY = "types=expired"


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
            if not cursor.fetchone()[0]:
                raise RuntimeError("Another Headcount sync is already running.")
            cursor.execute(
                """
                SELECT query, last_successful_until, changes_cursor, changes_query,
                       changes_last_event_at
                FROM headcount_sync_state
                WHERE scope = %s
                """,
                (SOURCE_NAME,),
            )
            state = cursor.fetchone()
            cursor.execute("SELECT CURRENT_TIMESTAMP")
            until = cursor.fetchone()[0]
        conn.commit()

        if state is None:
            if initial_since is None:
                raise ValueError("The first sync requires --since with a timezone.")
            since = initial_since
            changes_cursor = None
            changes_last_event_at = None
        else:
            (
                saved_query,
                previous_until,
                changes_cursor,
                saved_changes_query,
                changes_last_event_at,
            ) = state
            if initial_since is not None:
                raise ValueError("--since is only allowed when no checkpoint exists.")
            if saved_query != SYNC_SCOPE:
                raise RuntimeError(
                    "Headcount sync scope changed; establish a new baseline before resuming."
                )
            if saved_changes_query not in (None, CHANGES_QUERY):
                raise RuntimeError(
                    "Headcount changes scope changed; reset its cursor before resuming."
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
        run_pipeline(jobs, source=SOURCE_NAME)

        try:
            changes = request_headcount_changes_page(
                limit=min(max_records, 1000),
                since=since if changes_cursor is None else None,
                after=changes_cursor,
            )
        except requests.HTTPError as exc:
            if (
                changes_cursor is None
                or exc.response is None
                or exc.response.status_code != 400
            ):
                raise
            fallback_since = (changes_last_event_at or since) - OVERLAP
            logger.warning(
                "Headcount changes cursor was rejected; resuming from %s.",
                fallback_since,
            )
            changes_cursor = None
            changes = request_headcount_changes_page(
                limit=min(max_records, 1000),
                since=fallback_since,
            )

        if changes["has_more"] and changes["resume_cursor"] == changes_cursor:
            raise RuntimeError("Headcount changes API returned a repeated cursor")
        expired_count = mark_jobs_expired(conn, changes["data"])
        event_times = [
            parse_expired_event_time(event)
            for event in changes["data"]
        ]
        if event_times:
            changes_last_event_at = max(
                event_times
                + (
                    [changes_last_event_at]
                    if changes_last_event_at is not None
                    else []
                )
            )

        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO headcount_sync_state
                    (scope, query, last_successful_until, changes_cursor, changes_query,
                     changes_last_event_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (scope) DO UPDATE
                SET query = EXCLUDED.query,
                    last_successful_until = EXCLUDED.last_successful_until,
                    changes_cursor = EXCLUDED.changes_cursor,
                    changes_query = EXCLUDED.changes_query,
                    changes_last_event_at = EXCLUDED.changes_last_event_at
                """,
                (
                    SOURCE_NAME,
                    SYNC_SCOPE,
                    until,
                    changes["resume_cursor"],
                    CHANGES_QUERY,
                    changes_last_event_at,
                ),
            )
        conn.commit()
        logger.info(
            "Headcount sync completed with %s accepted jobs and %s expired jobs "
            "updated; more expired events pending=%s.",
            len(jobs),
            expired_count,
            changes["has_more"],
        )
    finally:
        conn.close()


def mark_jobs_expired(conn, events: list[dict[str, Any]]) -> int:
    latest_by_job: dict[str, datetime] = {}
    for event in events:
        job_id = event.get("job_id")
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("Headcount expired event is missing a job_id")
        event_time = parse_expired_event_time(event)
        normalized_id = job_id.strip()
        latest_by_job[normalized_id] = max(
            event_time, latest_by_job.get(normalized_id, event_time)
        )

    updated = 0
    with conn.cursor() as cursor:
        for job_id, event_time in latest_by_job.items():
            cursor.execute(
                """
                UPDATE jobs
                SET is_active = FALSE,
                    expired_at = CASE
                    WHEN expired_at IS NULL OR expired_at < (
                        %s AT TIME ZONE current_setting('TimeZone')
                    ) THEN %s AT TIME ZONE current_setting('TimeZone')
                        ELSE expired_at
                    END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE source = %s
                  AND external_job_id = %s
                  AND (
                  is_active IS NOT TRUE
                  OR updated_at AT TIME ZONE current_setting('TimeZone') <= %s
                  )
                """,
                (event_time, event_time, SOURCE_NAME, job_id, event_time),
            )
            updated += cursor.rowcount
    return updated


def parse_expired_event_time(event: dict[str, Any]) -> datetime:
    job_id = event.get("job_id")
    occurred_at = event.get("occurred_at")
    if not isinstance(occurred_at, str):
        raise ValueError(f"Headcount expired event {job_id} is missing occurred_at")
    try:
        event_time = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"Headcount expired event {job_id} has an invalid occurred_at"
        ) from exc
    if event_time.tzinfo is None or event_time.utcoffset() is None:
        raise ValueError(
            f"Headcount expired event {job_id} occurred_at must include a timezone"
        )
    return event_time.astimezone(timezone.utc)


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
        help=(
            "Maximum fresh-job records and expired events per run "
            "(default: 100; changes-feed page capped at 1000)."
        ),
    )
    args = parser.parse_args()
    sync(args.since, max_records=args.max_records)


if __name__ == "__main__":
    main()
