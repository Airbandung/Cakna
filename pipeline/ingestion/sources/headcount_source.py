import os
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests
from dotenv import load_dotenv

from utils.logger import get_logger

logger = get_logger(__name__)

PIPELINE_DIR = Path(__file__).resolve().parents[2]
BASE_URL = "https://api.headcountlabs.com"
SOURCE_NAME = "headcountlabs"
PAGE_SIZE = 5
REQUEST_TIMEOUT = 30

load_dotenv(PIPELINE_DIR / ".env")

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
    "headcount_payload",
)


def _known_value(value: Any) -> Any:
    if isinstance(value, dict) and "state" in value:
        if value["state"] != "known":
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
    posting = postings[0] if isinstance(postings, list) and postings else {}
    if not isinstance(posting, dict):
        posting = {}

    pay = _known_value(posting.get("pay"))
    posted_at = posting.get("source_posted_at") or job.get("job_first_seen_at")
    posting_url = _known_value(posting.get("application_url"))
    if not isinstance(posting_url, str) or not posting_url:
        posting_url = _known_value(posting.get("posting_url"))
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
        "headcount_payload": job,
    }


def extract_headcount_jobs(limit: Optional[int] = None) -> pd.DataFrame:
    if limit is not None and limit < 1:
        raise ValueError("limit must be greater than zero")

    api_key = os.getenv("HEADCOUNTLABS_API_KEY")
    if not api_key:
        raise ValueError("HEADCOUNTLABS_API_KEY is missing from pipeline/.env")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    records = []
    cursor = None
    seen_cursors = set()

    while limit is None or len(records) < limit:
        remaining = limit - len(records) if limit is not None else PAGE_SIZE
        params = {"country": "MY", "title_advanced":(
            '"data engineer" OR '
            '"software engineer" OR '
            '"backend developer"'
            ),"limit": min(PAGE_SIZE, remaining)}
        if cursor:
            params["cursor"] = cursor

        response = requests.get(
            f"{BASE_URL}/v1/jobs",
            headers=headers,
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError("Headcount API response must contain a data list")

        for job in payload["data"]:
            if not isinstance(job, dict):
                raise ValueError("Headcount API data entries must be objects")
            records.append(_normalize_job(job))
            if limit is not None and len(records) >= limit:
                break

        next_cursor = payload.get("next_cursor")
        if not next_cursor or (limit is not None and len(records) >= limit):
            break
        if not isinstance(next_cursor, str):
            raise ValueError("Headcount API next_cursor must be a string or null")
        if next_cursor in seen_cursors:
            raise RuntimeError("Headcount API returned a repeated pagination cursor")
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    logger.info("Extracted %s Headcount job records", len(records))
    return pd.DataFrame(records, columns=CANONICAL_COLUMNS)
