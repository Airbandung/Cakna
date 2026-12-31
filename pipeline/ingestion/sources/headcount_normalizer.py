"""Convert Headcount jobs into the same layout as jobs from other sources."""

from typing import Any, Optional


def known_value(value: Any) -> Any:
    """Unwrap a Headcount value, or return None if Headcount is not sure of it."""
    if isinstance(value, dict) and "state" in value:
        if value["state"] not in {"known", "derived"}:
            return None
        return value.get("value")
    return value


def pay_text(value: Any) -> Optional[str]:
    """Return pay as text that parse_salary reads, or None if it is unusable."""
    if isinstance(value, str):
        return value.strip() or None
    if not isinstance(value, dict):
        return None
    low, high, interval = (value.get(key) for key in ("min", "max", "interval"))
    # Without a period, the dashboard would count yearly pay as monthly.
    if interval not in {"month", "year", "day", "hour"}:
        return None
    if not low and not high:
        return None
    currency = value.get("currency") or ""
    if not low:
        return f"Up to {currency} {high} per {interval}"
    # A very wide range is more likely a typo, such as 6000 - 68000.
    if high and high > low * 5:
        return None
    return f"{currency} {low} - {high or low} per {interval}".strip()


def job_location(job: dict[str, Any]) -> Optional[str]:
    """Return the first Malaysian city, or just 'Malaysia' if no city is given."""
    locations = job.get("locations")
    if not isinstance(locations, list):
        return None

    malaysia_without_city = False
    for location in locations:
        value = known_value(location)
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


def normalize_job(job: dict[str, Any]) -> dict[str, Any]:
    """Convert one Headcount job. An ID and a title are required."""
    external_id = job.get("job_id")
    company = known_value(job.get("employer_name"))
    title = known_value(job.get("title"))
    description = known_value(job.get("description"))

    if not isinstance(external_id, str) or not external_id.strip():
        raise ValueError("Headcount job is missing a string job_id")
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
            text
            for posting in active_postings
            if (text := pay_text(known_value(posting.get("pay"))))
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
                known_value(posting.get("application_url")),
                known_value(posting.get("posting_url")),
            )
            if isinstance(value, str) and value.strip()
        ),
        None,
    )
    work_arrangement = known_value(job.get("work_arrangement"))
    if isinstance(work_arrangement, str):
        work_arrangement = {
            "in_person": "On-site",
            "remote": "Remote",
            "hybrid": "Hybrid",
        }.get(work_arrangement.casefold())

    return {
        "job_id": external_id.strip(),
        "company": (
            company.strip()
            if isinstance(company, str) and company.strip()
            else None
        ),
        "job_title": title.strip(),
        "descriptions": description if isinstance(description, str) else None,
        "type": known_value(job.get("employment_type")),
        "work_arrangement": work_arrangement,
        "location": job_location(job),
        "salary": pay,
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
