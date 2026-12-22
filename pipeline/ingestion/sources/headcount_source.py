import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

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
    r"(?<!\w)(?:" + "|".join(re.escape(title) for title in REQUESTED_TITLES) + r")(?!\w)",
    re.IGNORECASE,
)

load_dotenv(PIPELINE_DIR / ".env")

_session = requests.Session()
_session.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(
            total=REQUEST_RETRIES,
            connect=0,
            read=0,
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


def _known_value(value: Any) -> Any:
    if isinstance(value, dict) and "state" in value:
        if value["state"] not in {"known", "derived"}:
            return None
        return value.get("value")
    return value


def _job_location(job: dict[str, Any]) -> Optional[str]:
    locations = job.get("locations")
    if not isinstance(locations, list):
        return None

    malaysia_without_city = False
    for location in locations:
        value = _known_value(location)
        if not isinstance(value, dict):
            continue
        if value.get("country") != "MY":
            continue
        city = value.get("city")
        if isinstance(city, str) and city.strip():
            region = value.get("region") or value.get("state")
            return f"{city.strip()}, {region}" if region else city.strip()
        malaysia_without_city = True
    return "Malaysia" if malaysia_without_city else None


def _normalize_job(job: dict[str, Any]) -> dict[str, Any]:
    external_id = job.get("job_id")
    company = _known_value(job.get("employer_name"))
    title = _known_value(job.get("title"))
    description = _known_value(job.get("description"))

    if not isinstance(external_id, str) or not external_id.strip():
        raise ValueError("Headcount job is missing a string job_id")
    if not isinstance(company, str) or not company.strip():
        raise ValueError(f"Headcount job {external_id} is missing employer_name")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"Headcount job {external_id} is missing title")

    postings = job.get("postings")
    postings = (
        [posting for posting in postings if isinstance(posting, dict)]
        if isinstance(postings, list)
        else []
    )
    active_postings = [
        posting for posting in postings if posting.get("posting_status") == "listed"
    ] or postings
    pay = next(
        (
            value
            for posting in active_postings
            if isinstance((value := _known_value(posting.get("pay"))), str)
            and value.strip()
        ),
        None,
    )
    posting_dates = [
        date
        for posting in active_postings
        if isinstance((date := posting.get("source_posted_at")), str)
        and date.strip()
    ]
    posted_at = max(posting_dates, default=None) or job.get("job_first_seen_at")
    posting_url = next(
        (
            value
            for posting in active_postings
            for value in (
                _known_value(posting.get("application_url")),
                _known_value(posting.get("posting_url")),
            )
            if isinstance(value, str) and value.strip()
        ),
        None,
    )
    work_arrangement = _known_value(job.get("work_arrangement"))
    if isinstance(work_arrangement, str):
        work_arrangement = {
            "in_person": "On-site",
            "remote": "Remote",
            "hybrid": "Hybrid",
        }.get(work_arrangement.casefold())

    return {
        "job_id": external_id.strip(),
        "company": company.strip(),
        "job_title": title.strip(),
        "descriptions": description if isinstance(description, str) else None,
        "type": _known_value(job.get("employment_type")),
        "work_arrangement": work_arrangement,
        "location": _job_location(job),
        "salary": pay if isinstance(pay, str) else None,
        "listingDate": posted_at,
        "url": posting_url if isinstance(posting_url, str) else None,
        "is_active": (
            not bool(job.get("stale"))
            and job.get("currentness") != "stale"
            and (
                not any(posting.get("posting_status") for posting in postings)
                or any(
                    posting.get("posting_status") == "listed"
                    for posting in postings
                )
            )
        ),
        "headcount_payload": job,
    }


def _raise_for_headcount_status(response: requests.Response) -> None:
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        try:
            payload = response.json()
        except ValueError:
            raise exc
        error = payload.get("error") if isinstance(payload, dict) else None
        if (
            isinstance(error, dict)
            and isinstance(error.get("code"), str)
            and isinstance(error.get("message"), str)
        ):
            raise requests.HTTPError(
                f"{exc} (Headcount API {error['code']}: {error['message']})",
                response=response,
            ) from exc
        raise


def _format_headcount_timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def request_headcount_page(
    page_size: int,
    cursor: Optional[str] = None,
    updated_since: Optional[datetime] = None,
    updated_until: Optional[datetime] = None,
    sort: Optional[str] = None,
) -> dict[str, Any]:
    api_key = os.getenv("HEADCOUNTLABS_API_KEY")
    if not api_key:
        raise ValueError("HEADCOUNTLABS_API_KEY is missing from pipeline/.env")
    params = {
        "country": "MY",
        "title_advanced": TITLE_QUERY,
        "limit": page_size,
    }
    if updated_since is not None:
        params["updated_since"] = _format_headcount_timestamp(updated_since)
    if updated_until is not None:
        params["updated_until"] = _format_headcount_timestamp(updated_until)
    if sort is not None or updated_since is not None or updated_until is not None:
        params["sort"] = sort or "updated"
    if cursor:
        params["cursor"] = cursor
    response = _session.get(
        f"{BASE_URL}/v1/jobs",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        params=params,
        timeout=REQUEST_TIMEOUT,
    )
    _raise_for_headcount_status(response)
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Headcount API response must contain a data list")
    logger.info("Headcount page returned %s records", len(payload["data"]))
    return payload


def request_headcount_changes_page(
    limit: int,
    since: Optional[datetime] = None,
    after: Optional[str] = None,
) -> dict[str, Any]:
    if limit < 1 or limit > 1000:
        raise ValueError("Headcount changes page limit must be between 1 and 1000")
    if since is not None and (since.tzinfo is None or since.utcoffset() is None):
        raise ValueError("since must include a timezone")
    if after is not None and not after:
        raise ValueError("after must not be empty")
    if since is not None and after is not None:
        raise ValueError("since and after cannot both be provided")

    api_key = os.getenv("HEADCOUNTLABS_API_KEY")
    if not api_key:
        raise ValueError("HEADCOUNTLABS_API_KEY is missing from pipeline/.env")
    params: dict[str, Any] = {"limit": limit, "types": "expired"}
    if after is not None:
        params["after"] = after
    elif since is not None:
        params["since"] = _format_headcount_timestamp(since)

    response = _session.get(
        f"{BASE_URL}/v1/jobs/changes",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        params=params,
        timeout=REQUEST_TIMEOUT,
    )
    _raise_for_headcount_status(response)
    payload = response.json()
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("data"), list)
        or not isinstance(payload.get("resume_cursor"), str)
        or not payload["resume_cursor"]
        or not isinstance(payload.get("has_more"), bool)
    ):
        raise ValueError(
            "Headcount changes response must contain data, resume_cursor, and has_more"
        )
    for event in payload["data"]:
        if (
            not isinstance(event, dict)
            or event.get("type") != "expired"
            or not isinstance(event.get("job_id"), str)
            or not isinstance(event.get("occurred_at"), str)
        ):
            raise ValueError("Headcount expired events must contain job_id and occurred_at")
    logger.info(
        "Headcount changes page returned %s expired events (has_more=%s)",
        len(payload["data"]),
        payload["has_more"],
    )
    return payload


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
    for name, value in (("updated_since", updated_since), ("updated_until", updated_until)):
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
                        pd.DataFrame(records, columns=CANONICAL_COLUMNS), max_api_records
                    )
                remaining_budget -= page_size
            payload = request_headcount_page(
                page_size, cursor, updated_since, updated_until
            )
            fetched_total += len(payload["data"])
            if max_api_records is not None and len(payload["data"]) > page_size:
                raise RuntimeError("Headcount API returned more records than requested")

            normalization_errors = []
            for job in payload["data"]:
                if not isinstance(job, dict):
                    raise ValueError("Headcount API data entries must be objects")
                title = _known_value(job.get("title"))
                if not isinstance(title, str) or not REQUESTED_TITLE_PATTERN.search(title):
                    continue
                try:
                    records.append(_normalize_job(job))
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
        yield_pct = f"{100 * len(records) / fetched_total:.2f}%" if fetched_total else "n/a"
        logger.info(
            "Headcount extraction fetched_total=%s accepted_total=%s yield_pct=%s",
            fetched_total, len(records), yield_pct,
        )

    logger.info("Extracted %s Headcount job records", len(records))
    return pd.DataFrame(records, columns=CANONICAL_COLUMNS)
