"""Get data from the Cakna API, keeping each result for five minutes."""

from datetime import datetime
from decimal import Decimal
import json
from typing import Any, Dict, List, Optional, Tuple

import requests
import streamlit as st

from dashboard.constants import (
    API_BASE_URL,
    API_TIMEOUT_SECONDS,
    FRESHNESS_LABELS,
    GEOJSON_PATH,
)


def _request_api(
    path: str,
    params: Optional[Dict[str, Any]] = None,
) -> Any:
    """Ask the API for data, with a clear error if it fails."""
    url = f"{API_BASE_URL}{path}"
    request_params = {
        key: value
        for key, value in (params or {}).items()
        if value is not None
    }
    try:
        response = requests.get(
            url,
            params=request_params,
            timeout=API_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Dashboard API request failed for {url}: {exc}"
        ) from exc


@st.cache_data(ttl=300)
def load_state_geojson() -> Dict[str, Any]:
    """Read the state shapes used to draw the map."""
    if not GEOJSON_PATH.is_file():
        raise FileNotFoundError(
            "The state heatmap file is missing. From the pipeline directory, "
            "run `venv/bin/python -m analytics.state_geojson` first."
        )

    data = json.loads(GEOJSON_PATH.read_text(encoding="utf-8"))
    if data.get("type") != "FeatureCollection" or not data.get("features"):
        raise ValueError(f"Invalid or empty state GeoJSON: {GEOJSON_PATH}")

    for feature in data["features"]:
        properties = feature.get("properties", {})
        if not properties.get("state") or feature.get("geometry") is None:
            raise ValueError("A state feature is missing its name or geometry.")

    return data


def _parse_api_listings(data: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]]]:
    """Turn salaries and dates from text back into numbers and dates."""
    listings = []
    for listing in data["listings"]:
        if listing.get("freshness_category") not in FRESHNESS_LABELS:
            raise RuntimeError(
                f"The dashboard API at {API_BASE_URL} is outdated or returned "
                "an invalid freshness category. Restart the API."
            )
        for field in ("salary_min", "salary_max"):
            if listing[field] is not None:
                listing[field] = Decimal(str(listing[field]))
        posted_at = listing["posted_at"]
        listings.append(
            {
                **listing,
                "posted_at": (
                    datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
                    if posted_at
                    else None
                ),
            }
        )
    return data["total"], listings


@st.cache_data(ttl=300)
def load_dashboard_data(
    source: Optional[str] = None,
    time_window: str = "all",
) -> Tuple[
    int,
    int,
    Dict[str, int],
    int,
    List[Tuple[str, int]],
    List[Tuple[str, int]],
    List[str],
]:
    """Get the main totals and the job count for each state."""
    params: Dict[str, Any] = {}
    if source:
        params["source"] = source
    if time_window and time_window != "all":
        params["time_window"] = time_window
    data = (
        _request_api("/api/dashboard", params)
        if params
        else _request_api("/api/dashboard")
    )
    if "tech_role_names" not in data:
        raise RuntimeError(
            f"The dashboard API at {API_BASE_URL} is outdated: "
            "its response is missing tech_role_names. Restart the API "
            "using the current project version."
        )

    return (
        data["total_listings"],
        data["tech_jobs"],
        data["state_counts"],
        data["unlocated_jobs"],
        [tuple(row) for row in data["top_skills"]],
        [tuple(row) for row in data["role_counts"]],
        data["tech_role_names"],
    )


@st.cache_data(ttl=300)
def load_filter_options() -> Dict[str, List[str]]:
    """Get the choices shown in the filter menus."""
    return _request_api("/api/filters")


@st.cache_data(ttl=300)
def search_job_listings(
    *,
    search_query: str = "",
    states: Tuple[str, ...] = (),
    roles: Tuple[str, ...] = (),
    skills: Tuple[str, ...] = (),
    skill_match: str = "all",
    salary_min: Optional[float] = None,
    salary_max: Optional[float] = None,
    salary_listed: bool = False,
    work_arrangements: Tuple[str, ...] = (),
    employment_types: Tuple[str, ...] = (),
    experience_min: Optional[int] = None,
    experience_max: Optional[int] = None,
    educations: Tuple[str, ...] = (),
    languages: Tuple[str, ...] = (),
    sources: Tuple[str, ...] = (),
    freshness: Optional[str] = None,
    status: Optional[str] = None,
    sort: str = "relevance",
    page_number: int = 1,
    page_size: int = 15,
) -> Tuple[int, List[Dict[str, Any]]]:
    """Search jobs in all states using the chosen filters."""
    if page_number < 1:
        raise ValueError("page_number must be at least 1.")
    if page_size < 1:
        raise ValueError("page_size must be greater than zero.")

    params: Dict[str, Any] = {
        "search": search_query.strip(),
        "skill_match": skill_match,
        "salary_listed": salary_listed if salary_listed else None,
        "salary_min": salary_min,
        "salary_max": salary_max,
        "experience_min": experience_min,
        "experience_max": experience_max,
        "freshness": freshness,
        "status": status,
        "sort": sort,
        "page": page_number,
        "page_size": page_size,
    }
    for param_name, values in (
        ("state", states),
        ("role", roles),
        ("skill", skills),
        ("work_arrangement", work_arrangements),
        ("employment_type", employment_types),
        ("education", educations),
        ("language", languages),
        ("source", sources),
    ):
        if values:
            params[param_name] = list(values)

    data = _request_api("/api/jobs", params)
    return _parse_api_listings(data)


@st.cache_data(ttl=300)
def load_state_job_listings(
    state: str,
    search_query: str,
    page_number: int,
    page_size: int = 10,
    freshness: Optional[str] = None,
) -> Tuple[int, List[Dict[str, Any]]]:
    """Get one page of jobs in a single state."""
    if page_number < 1:
        raise ValueError("page_number must be at least 1.")
    if page_size < 1:
        raise ValueError("page_size must be greater than zero.")

    data = _request_api(
        "/api/jobs",
        {
            "state": state,
            "search": search_query.strip(),
            "page": page_number,
            "page_size": page_size,
            "freshness": freshness,
        },
    )
    return _parse_api_listings(data)


@st.cache_data(ttl=300)
def load_dashboard_statistics(
    state: Optional[str],
    source: Optional[str] = None,
    time_window: str = "all",
    role: Optional[str] = None,
) -> Tuple[
    List[Tuple[str, int]],
    List[Tuple[str, int]],
    List[Tuple[str, str, int, int, int]],
    List[Tuple[str, int]],
    List[Tuple[Any, Optional[int]]],
]:
    """Get the role, skill, requirement and posting counts."""
    params: Dict[str, Any] = {"state": state}
    if source:
        params["source"] = source
    if time_window and time_window != "all":
        params["time_window"] = time_window
    if role:
        params["role"] = role
    data = _request_api("/api/statistics", params)
    return (
        [tuple(row) for row in data["role_counts"]],
        [tuple(row) for row in data["skill_counts"]],
        [tuple(row) for row in data["requirement_counts"]],
        [tuple(row) for row in data["job_type_counts"]],
        [
            (datetime.fromisoformat(month), count)
            for month, count in data["posting_trend"]
        ],
    )


@st.cache_data(ttl=300)
def load_skill_matches(
    *,
    skills: Tuple[str, ...],
    states: Tuple[str, ...] = (),
    roles: Tuple[str, ...] = (),
    source: Optional[str] = None,
    time_window: str = "all",
    min_match_pct: float = 0.0,
    page_number: int = 1,
    page_size: int = 15,
) -> Dict[str, Any]:
    """Get the jobs that best fit the chosen skills."""
    params: Dict[str, Any] = {
        "skill": list(skills),
        "source": source,
        "time_window": time_window,
        "min_match_pct": min_match_pct,
        "page": page_number,
        "page_size": page_size,
    }
    if states:
        params["state"] = list(states)
    if roles:
        params["role"] = list(roles)
    return _request_api("/api/match", params)


@st.cache_data(ttl=300)
def load_dashboard_insights(
    *,
    state: Optional[str] = None,
    source: Optional[str] = None,
    time_window: str = "all",
    role: Optional[str] = None,
    skill: Optional[str] = None,
    min_samples: int = 20,
) -> Dict[str, Any]:
    """Get salary figures, skill trends and similar insights."""
    params: Dict[str, Any] = {
        "state": state,
        "source": source,
        "time_window": time_window,
        "role": role,
        "skill": skill,
        "min_samples": min_samples,
    }
    return _request_api("/api/insights", params)
