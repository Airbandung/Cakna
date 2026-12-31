"""Send requests to the Headcount API and check its replies."""

import os
from datetime import datetime, timezone
from typing import Any, Optional

import requests


def format_timestamp(value: datetime) -> str:
    """Write a time in UTC, the way the API expects it."""
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def raise_for_status(response: requests.Response) -> None:
    """Raise an error for a failed request, adding Headcount's own explanation."""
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
    """Read the API key, with a clear error if it is missing."""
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
    fields: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch one page of Malaysian jobs whose titles match the search."""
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
    if fields:
        params["fields"] = fields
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
    timeout: int,
    params: dict[str, str],
) -> int:
    """Count matching jobs. The API returns no records and does not bill for this."""
    response = session.get(
        f"{base_url}/v1/jobs/count",
        headers={"Authorization": f"Bearer {api_key()}", "Accept": "application/json"},
        params=params,
        timeout=timeout,
    )
    raise_for_status(response)
    payload = response.json()
    count = payload.get("count") if isinstance(payload, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError("Headcount count response must contain a nonnegative count")
    return count
