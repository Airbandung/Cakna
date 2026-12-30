import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ingestion.sources.headcount_client import (
    format_timestamp,
    raise_for_status,
    request_changes_page,
    request_count,
    request_page,
)
from ingestion.sources.headcount_normalizer import (
    job_location,
    known_value,
    normalize_job,
)
from utils.logger import get_logger

logger = get_logger(__name__)

PIPELINE_DIR = Path(__file__).resolve().parents[2]
BASE_URL = "https://api.headcountlabs.com"
SOURCE_NAME = "headcountlabs"
PAGE_SIZE = 50
REQUEST_TIMEOUT = 30
REQUEST_RETRIES = 3
REQUESTED_TITLES = (
    "data engineer",
    "analytics engineer",
    "software engineer",
    "software developer",
    "backend developer",
    "back end developer",
    "back-end developer",
)
TITLE_QUERY = " OR ".join(f'"{title}"' for title in REQUESTED_TITLES)
REQUESTED_TITLE_PATTERN = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(title) for title in REQUESTED_TITLES)
    + r")(?!\w)",
    re.IGNORECASE,
)

load_dotenv(PIPELINE_DIR / ".env")

_session = requests.Session()
_session.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(
            total=REQUEST_RETRIES,
            connect=2,
            read=2,
            status_forcelist=[429, *range(500, 600)],
            allowed_methods={"GET"},
            backoff_factor=0.5,
            respect_retry_after_header=True,
            raise_on_status=False,
        )
    ),
)

CANONICAL_COLUMNS = (
    "job_id",
    "company",
    "job_title",
    "descriptions",
    "type",
    "work_arrangement",
    "location",
    "salary",
    "listingDate",
    "url",
    "is_active",
    "headcount_payload",
)


class HeadcountIncompleteExtraction(RuntimeError):
    def __init__(self, message: str, jobs: pd.DataFrame) -> None:
        super().__init__(message)
        self.jobs = jobs


class HeadcountRecordBudgetExceeded(HeadcountIncompleteExtraction):
    def __init__(self, jobs: pd.DataFrame, max_api_records: int) -> None:
        super().__init__(
            f"Headcount record budget of {max_api_records} exhausted before "
            "pagination was complete.",
            jobs,
        )


def _known_value(value):
    return known_value(value)


def _job_location(job):
    return job_location(job)


def _normalize_job(job):
    return normalize_job(job)


def _raise_for_headcount_status(response: requests.Response) -> None:
    raise_for_status(response)


def _format_headcount_timestamp(value: datetime) -> str:
    return format_timestamp(value)


def request_headcount_page(
    page_size: int,
    cursor: Optional[str] = None,
    updated_since: Optional[datetime] = None,
    updated_until: Optional[datetime] = None,
    sort: Optional[str] = None,
) -> dict:
    payload = request_page(
        _session,
        BASE_URL,
        TITLE_QUERY,
        page_size,
        REQUEST_TIMEOUT,
        cursor,
        updated_since,
        updated_until,
        sort,
    )
    logger.info("Headcount page returned %s records", len(payload["data"]))
    return payload


def count_headcount_jobs(updated_since: datetime, updated_until: datetime) -> int:
    return request_count(
        _session, BASE_URL, TITLE_QUERY, REQUEST_TIMEOUT, updated_since, updated_until
    )


def request_headcount_changes_page(
    limit: int,
    since: Optional[datetime] = None,
    after: Optional[str] = None,
) -> dict:
    payload = request_changes_page(
        _session,
        BASE_URL,
        REQUEST_TIMEOUT,
        limit,
        since,
        after,
    )
    logger.info(
        "Headcount changes page returned %s expired events (has_more=%s)",
        len(payload["data"]),
        payload["has_more"],
    )
    return payload


def has_requested_title(job: dict[str, Any]) -> bool:
    title = known_value(job.get("title"))
    return isinstance(title, str) and bool(REQUESTED_TITLE_PATTERN.search(title))


def extract_headcount_jobs(
    limit: Optional[int] = None,
    updated_since: Optional[datetime] = None,
    updated_until: Optional[datetime] = None,
    max_api_records: Optional[int] = None,
) -> pd.DataFrame:
    if limit is not None and limit < 1:
        raise ValueError("limit must be greater than zero")
    if max_api_records is not None and max_api_records < 1:
        raise ValueError("max_api_records must be greater than zero")
    for name, value in (
        ("updated_since", updated_since),
        ("updated_until", updated_until),
    ):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError(f"{name} must include a timezone")
    if updated_since and updated_until and updated_since > updated_until:
        raise ValueError("updated_since must not be after updated_until")

    records = []
    fetched_total = 0
    cursor = None
    seen_cursors = set()
    page_size = min(PAGE_SIZE, limit) if limit is not None else PAGE_SIZE
    if max_api_records is not None:
        page_size = min(page_size, max_api_records)
    remaining_budget = max_api_records if max_api_records is not None else 0

    try:
        while limit is None or len(records) < limit:
            if max_api_records is not None:
                if remaining_budget < page_size:
                    raise HeadcountRecordBudgetExceeded(
                        pd.DataFrame(records, columns=CANONICAL_COLUMNS),
                        max_api_records,
                    )
                remaining_budget -= page_size
            payload = request_headcount_page(
                page_size,
                cursor,
                updated_since,
                updated_until,
            )
            fetched_total += len(payload["data"])
            if max_api_records is not None and len(payload["data"]) > page_size:
                raise RuntimeError("Headcount API returned more records than requested")

            normalization_errors = []
            for job in payload["data"]:
                if not isinstance(job, dict):
                    raise ValueError("Headcount API data entries must be objects")
                if not has_requested_title(job):
                    continue
                try:
                    records.append(normalize_job(job))
                except ValueError as exc:
                    normalization_errors.append(str(exc))
                if limit is not None and len(records) >= limit:
                    break

            if normalization_errors:
                raise HeadcountIncompleteExtraction(
                    "Headcount records could not be normalized: "
                    + "; ".join(normalization_errors),
                    pd.DataFrame(records, columns=CANONICAL_COLUMNS),
                )

            next_cursor = payload.get("next_cursor")
            if not next_cursor or (limit is not None and len(records) >= limit):
                break
            if not isinstance(next_cursor, str):
                raise ValueError("Headcount API next_cursor must be a string or null")
            if next_cursor in seen_cursors:
                raise RuntimeError("Headcount API returned a repeated pagination cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
    finally:
        yield_pct = (
            f"{100 * len(records) / fetched_total:.2f}%"
            if fetched_total
            else "n/a"
        )
        logger.info(
            "Headcount extraction fetched_total=%s accepted_total=%s yield_pct=%s",
            fetched_total,
            len(records),
            yield_pct,
        )

    logger.info("Extracted %s Headcount job records", len(records))
    return pd.DataFrame(records, columns=CANONICAL_COLUMNS)
