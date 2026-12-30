import os
from datetime import datetime, timezone
from typing import Any, Optional

import requests


def format_timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def raise_for_status(response: requests.Response) -> None:
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        try:
            payload = response.json()
        except ValueError:
            raise exc from None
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


def api_key() -> str:
    value = os.getenv("HEADCOUNTLABS_API_KEY")
    if not value:
        raise ValueError("HEADCOUNTLABS_API_KEY is missing from pipeline/.env")
    return value


def request_page(
    session: requests.Session,
    base_url: str,
    title_query: str,
    page_size: int,
    timeout: int,
    cursor: Optional[str] = None,
    updated_since: Optional[datetime] = None,
    updated_until: Optional[datetime] = None,
    sort: Optional[str] = None,
) -> dict[str, Any]:
    params = {
        "country": "MY",
        "title_advanced": title_query,
        "limit": page_size,
    }
    if updated_since is not None:
        params["updated_since"] = format_timestamp(updated_since)
    if updated_until is not None:
        params["updated_until"] = format_timestamp(updated_until)
    if sort is not None or updated_since is not None or updated_until is not None:
        params["sort"] = sort or "updated"
    if cursor:
        params["cursor"] = cursor
    response = session.get(
        f"{base_url}/v1/jobs",
        headers={"Authorization": f"Bearer {api_key()}", "Accept": "application/json"},
        params=params,
        timeout=timeout,
    )
    raise_for_status(response)
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Headcount API response must contain a data list")
    return payload


def request_count(
    session: requests.Session,
    base_url: str,
    title_query: str,
    timeout: int,
    updated_since: datetime,
    updated_until: datetime,
) -> int:
    """Count matching jobs. The API returns no records and does not bill for this."""
    response = session.get(
        f"{base_url}/v1/jobs/count",
        headers={"Authorization": f"Bearer {api_key()}", "Accept": "application/json"},
        params={
            "country": "MY",
            "title_advanced": title_query,
            "updated_since": format_timestamp(updated_since),
            "updated_until": format_timestamp(updated_until),
        },
        timeout=timeout,
    )
    raise_for_status(response)
    payload = response.json()
    count = payload.get("count") if isinstance(payload, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError("Headcount count response must contain a nonnegative count")
    return count


def request_changes_page(
    session: requests.Session,
    base_url: str,
    timeout: int,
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

    params: dict[str, Any] = {"limit": limit, "types": "expired"}
    if after is not None:
        params["after"] = after
    elif since is not None:
        params["since"] = format_timestamp(since)

    response = session.get(
        f"{base_url}/v1/jobs/changes",
        headers={"Authorization": f"Bearer {api_key()}", "Accept": "application/json"},
        params=params,
        timeout=timeout,
    )
    raise_for_status(response)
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
    return payload
