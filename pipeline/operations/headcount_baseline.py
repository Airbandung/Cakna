"""Collect a resumable, budgeted Headcount baseline."""

import argparse
from typing import Any

import pandas as pd
from psycopg2.extensions import connection as Connection
from psycopg2.extras import Json

from database.connection import get_db_connection
from ingestion.load_raw_jobs import strip_unstorable
from ingestion.sources.headcount_source import (
    CANONICAL_COLUMNS,
    PAGE_SIZE,
    SOURCE_NAME,
    _known_value,
    _normalize_job,
    has_requested_title,
    request_headcount_page,
)
from main import positive_int, run_pipeline, validate_enrichment_catalogs
from operations.headcount_sync import SYNC_SCOPE
from utils.logger import get_logger

logger = get_logger(__name__)
DEFAULT_MAX_RECORDS = 100
BASELINE_SCOPE = f"{SYNC_SCOPE}|sort=updated"


def process_saved_pages(conn: Connection) -> None:
    """Load the saved pages that are still waiting, and note any bad records."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT page_id, payload FROM headcount_baseline_pages
            WHERE scope = %s AND processed_at IS NULL ORDER BY page_id
            """,
            (SOURCE_NAME,),
        )
        pages = cursor.fetchall()
    if not pages:
        return

    records: dict[str, dict[str, Any]] = {}
    reviews = []
    for page_id, payload in pages:
        review = []
        for index, job in enumerate(payload["data"]):
            if not isinstance(job, dict):
                review.append({"index": index, "error": "Job is not an object"})
                continue
            title = _known_value(job.get("title"))
            if not isinstance(title, str) or not title.strip():
                review.append({"index": index, "error": "Job has no usable title"})
                continue
            if not has_requested_title(job):
                continue
            try:
                record = _normalize_job(job)
            except ValueError as exc:
                review.append({"index": index, "error": str(exc)})
                continue
            records[record["job_id"]] = record
        reviews.append((page_id, review))

    if records:
        run_pipeline(
            pd.DataFrame(list(records.values()), columns=CANONICAL_COLUMNS),
            source=SOURCE_NAME,
        )
    with conn.cursor() as cursor:
        for page_id, review in reviews:
            cursor.execute(
                """
                UPDATE headcount_baseline_pages
                SET review = %s, processed_at = CURRENT_TIMESTAMP
                WHERE page_id = %s
                """,
                (Json(review), page_id),
            )
    conn.commit()
    review_count = sum(len(review) for _, review in reviews)
    logger.info(
        "Processed %s saved pages, %s valid jobs, %s records requiring review.",
        len(pages), len(records), review_count,
    )


def baseline(max_records: int = DEFAULT_MAX_RECORDS, process_only: bool = False) -> bool:
    """Download the next pages and load them. Return True once all is done."""
    if not process_only and max_records < PAGE_SIZE:
        raise ValueError(f"max_records must be at least {PAGE_SIZE} for a fixed page size")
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
                raise RuntimeError("Another Headcount baseline or sync is already running.")
            if not process_only:
                cursor.execute(
                    """
                    INSERT INTO headcount_baseline_state (scope, query, page_size)
                    VALUES (%s, %s, %s) ON CONFLICT (scope) DO NOTHING
                    """,
                    (SOURCE_NAME, BASELINE_SCOPE, PAGE_SIZE),
                )
            cursor.execute(
                """
                SELECT query, page_size, started_at, next_cursor, complete, blocked_reason
                FROM headcount_baseline_state WHERE scope = %s
                """,
                (SOURCE_NAME,),
            )
            state = cursor.fetchone()
        conn.commit()
        if state is None:
            raise RuntimeError("No Headcount baseline exists.")
        query, page_size, started_at, next_cursor, complete, blocked_reason = state
        if query != BASELINE_SCOPE or page_size != PAGE_SIZE:
            raise RuntimeError("Headcount baseline scope or page size changed; cannot resume.")

        process_saved_pages(conn)
        if blocked_reason:
            raise RuntimeError(f"Headcount baseline is blocked: {blocked_reason}")
        if not process_only and not complete:
            validate_enrichment_catalogs()
            remaining = max_records
            while remaining >= page_size and not complete:
                remaining -= page_size
                payload = request_headcount_page(page_size, next_cursor, sort="updated")
                new_cursor = payload.get("next_cursor")
                reason = None
                if len(payload["data"]) > page_size:
                    reason = "API returned more records than requested"
                elif "next_cursor" not in payload or (
                    new_cursor is not None
                    and (not isinstance(new_cursor, str) or not new_cursor)
                ):
                    reason = "API returned an invalid next_cursor"
                with conn.cursor() as cursor:
                    if reason is None and new_cursor is not None:
                        cursor.execute(
                            """
                            SELECT 1 FROM headcount_baseline_pages
                            WHERE scope = %s AND (request_cursor = %s OR next_cursor = %s)
                            LIMIT 1
                            """,
                            (SOURCE_NAME, new_cursor, new_cursor),
                        )
                        if new_cursor == next_cursor or cursor.fetchone():
                            reason = "API returned a repeated pagination cursor"
                    cursor.execute(
                        """
                        INSERT INTO headcount_baseline_pages
                            (scope, request_cursor, next_cursor, payload)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            SOURCE_NAME,
                            next_cursor,
                            new_cursor if isinstance(new_cursor, str) else None,
                            Json(strip_unstorable(payload)),
                        ),
                    )
                    # No next page means we have reached the end.
                    complete = reason is None and new_cursor is None
                    cursor.execute(
                        """
                        UPDATE headcount_baseline_state
                        SET next_cursor = %s, complete = %s, blocked_reason = %s
                        WHERE scope = %s
                        """,
                        (next_cursor if reason else new_cursor, complete, reason, SOURCE_NAME),
                    )
                conn.commit()
                if reason:
                    blocked_reason = reason
                    break
                next_cursor = new_cursor

            process_saved_pages(conn)
        if blocked_reason:
            raise RuntimeError(f"Headcount baseline is blocked: {blocked_reason}")
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(sum(jsonb_array_length(review)), 0)
                FROM headcount_baseline_pages WHERE scope = %s
                """,
                (SOURCE_NAME,),
            )
            review_result = cursor.fetchone()
            if review_result is None:
                raise RuntimeError("Could not count Headcount baseline review records.")
            review_count = review_result[0]
        logger.info(
            "Baseline started %s; collection %s; %s records require review.",
            started_at, "complete" if complete else "incomplete", review_count,
        )
        if not complete:
            logger.warning("Baseline is incomplete; resume from the saved cursor.")
        if review_count:
            logger.warning("Review retained records before treating the baseline as complete.")
        return complete and not review_count
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-records", type=positive_int, default=DEFAULT_MAX_RECORDS,
        help="Maximum API records requested in this run (default: 100).",
    )
    parser.add_argument(
        "--process-only", action="store_true",
        help="Process saved pages without making API requests.",
    )
    args = parser.parse_args()
    if not baseline(args.max_records, args.process_only):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
