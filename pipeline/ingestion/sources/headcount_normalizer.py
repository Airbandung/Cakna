from typing import Any, Optional


def known_value(value: Any) -> Any:
    if isinstance(value, dict) and "state" in value:
        if value["state"] not in {"known", "derived"}:
            return None
        return value.get("value")
    return value


def job_location(job: dict[str, Any]) -> Optional[str]:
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
    external_id = job.get("job_id")
    company = known_value(job.get("employer_name"))
    title = known_value(job.get("title"))
    description = known_value(job.get("description"))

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
            if isinstance((value := known_value(posting.get("pay"))), str)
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
        "company": company.strip(),
        "job_title": title.strip(),
        "descriptions": description if isinstance(description, str) else None,
        "type": known_value(job.get("employment_type")),
        "work_arrangement": work_arrangement,
        "location": job_location(job),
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
