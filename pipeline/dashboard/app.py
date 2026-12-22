import html
import json
import os
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import folium
import plotly.graph_objects as go
import requests
from plotly.colors import sample_colorscale
import streamlit as st
from shapely.geometry import Point, shape
from streamlit_folium import st_folium

st.set_page_config(
    page_title="CAKNA - for & by Local Developers",
    page_icon="🇲🇾",
    layout="wide",
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GEOJSON_PATH = (
    PROJECT_ROOT / "data" / "processed" / "malaysia_job_heatmap.geojson"
)
API_BASE_URL = os.getenv("DASHBOARD_API_URL", "http://127.0.0.1:8000")
API_TIMEOUT_SECONDS = 30

FRESHNESS_LABELS = {
    "very_fresh": ("Very fresh", "yellow"),
    "fresh": ("Fresh", "green"),
    "recent": ("Recent", "blue"),
    "aging": ("Aging", "orange"),
    "old": ("Old", "gray"),
    "unknown": ("Date unavailable", "gray"),
}


def _request_api(
    path: str,
    params: Optional[Dict[str, Any]] = None,
) -> Any:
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


EXPERIENCE_PATTERN = re.compile(
    r"\b(?P<amount>\d{1,2}\s*(?:(?:-|–|to)\s*\d{1,2}|\+)?"
    r")\s*(?:years?|yrs?)\s*(?:of\s+)?"
    r"(?:(?:relevant|professional|work)\s+)?experience\b",
    re.IGNORECASE,
)
PREFERRED_EXPERIENCE_CUE = re.compile(
    r"\b(?:preferred|preferably|desirable|ideally|nice\s+to\s+have)\b",
    re.IGNORECASE,
)
REQUIRED_EXPERIENCE_CUE = re.compile(
    r"\b(?:required|minimum|min\.?|at\s+least|must|essential)\b",
    re.IGNORECASE,
)
COMPANY_EXPERIENCE_CUE = re.compile(
    r"\b(?:company|organization|organisation|business|team|leadership)\s+"
    r"(?:has|have|brings?|holds?)\b",
    re.IGNORECASE,
)
DESCRIPTION_SECTION_HEADINGS = {
    "about the role",
    "about us",
    "benefits",
    "duties",
    "education",
    "essential criteria",
    "experience",
    "job description",
    "job descriptions",
    "job highlights",
    "job requirements",
    "key duties / responsibilities",
    "key responsibilities",
    "qualifications",
    "requirements",
    "responsibilities",
    "roles & responsibilities",
    "roles and responsibilities",
    "skills",
    "what we offer",
    "what we're looking for",
    "what you will do",
    "what you'll do",
    "who you are",
    "your role",
}
DESCRIPTION_BULLET_PATTERN = re.compile(
    r"^(?:[-*•●▪◦‣·]|\d+[.)])\s*(\S.*)$"
)


@st.cache_data(ttl=300)
def load_state_geojson() -> Dict[str, Any]:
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


SOURCE_OPTIONS = {
    "all": "All sources",
    "headcountlabs": "Headcount (live)",
    "jobstreet_kaggle": "Kaggle (archive)",
}
TIME_WINDOW_OPTIONS = {
    "all": "All time",
    "30d": "Last 30 days",
    "90d": "Last 90 days",
    "180d": "Last 6 months",
    "365d": "Last 12 months",
}
CHART_PALETTE = ["#0b7a5c", "#2563eb", "#d97706", "#7c3aed", "#0891b2", "#dc2626"]


def _inject_theme_css() -> None:
    st.markdown(
        """
        <style>
        .block-container { padding-top: 1.5rem; padding-bottom: 2.5rem; }
        div[data-testid="stMetric"] {
            background: rgba(148, 163, 184, 0.08);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 12px;
            padding: 0.85rem 1rem;
        }
        div[data-testid="stMetric"] label {
            font-size: 0.82rem;
            opacity: 0.8;
        }
        div[data-testid="stTabs"] button[role="tab"] {
            font-weight: 600;
            padding: 0.55rem 1rem;
        }
        .cakna-hero-bar {
            border-left: 4px solid #0b7a5c;
            padding-left: 0.9rem;
            margin-bottom: 0.35rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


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


def _parse_api_listings(data: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]]]:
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
def load_filter_options() -> Dict[str, List[str]]:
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
    sort: str = "relevance",
    page_number: int = 1,
    page_size: int = 15,
) -> Tuple[int, List[Dict[str, Any]]]:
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
    min_samples: int = 5,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "state": state,
        "source": source,
        "time_window": time_window,
        "role": role,
        "skill": skill,
        "min_samples": min_samples,
    }
    return _request_api("/api/insights", params)


def build_state_map(
    data: Dict[str, Any],
    state_counts: Dict[str, int],
    selected_state: Optional[str] = None,
) -> folium.Map:
    max_count = max(state_counts.values(), default=0) or 1
    scale_colors = sample_colorscale("YlGn", [0, 0.25, 0.5, 0.75, 1])

    def color_for_count(count: int) -> str:
        fraction = min(count / max_count, 1.0)
        return sample_colorscale("YlGn", [fraction])[0]

    plot_geojson = {
        **data,
        "features": [
            {
                **feature,
                "properties": {
                    **feature.get("properties", {}),
                    "tech_jobs": state_counts.get(
                        feature["properties"]["state"],
                        0,
                    ),
                },
            }
            for feature in data["features"]
        ],
    }
    def style_feature(feature: Dict[str, Any]) -> Dict[str, Any]:
        state = feature["properties"]["state"]
        return {
            "fillColor": color_for_count(feature["properties"]["tech_jobs"]),
            "color": "#0b7a5c" if state == selected_state else "#9ca3af",
            "weight": 2.2 if state == selected_state else 1.0,
            "fillOpacity": 0.9,
        }

    def highlight_feature(_feature: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "color": "#c2410c",
            "fillColor": "#ff8c00",
            "weight": 2.4,
            "fillOpacity": 1.0,
        }

    map_view = folium.Map(
        location=[4.2, 102.2],
        zoom_start=6,
        tiles=None,
        height=420,
        zoom_control=False,
        zoom_snap=0.25,
        scrollWheelZoom=False,
        dragging=True,
        doubleClickZoom=False,
        touchZoom=False,
        boxZoom=False,
        keyboard=False,
        background_color="#f8fafc",
    )

    folium.GeoJson(
        plot_geojson,
        name="Tech jobs by state",
        style_function=style_feature,
        highlight_function=highlight_feature,
        tooltip=folium.GeoJsonTooltip(
            fields=["state", "tech_jobs"],
            aliases=["State", "Recognized tech jobs"],
            localize=True,
            sticky=False,
        ),
    ).add_to(map_view)

    selected_feature = next(
        (
            feature
            for feature in plot_geojson["features"]
            if feature["properties"]["state"] == selected_state
        ),
        None,
    )
    bounds = [
        shape(feature["geometry"]).bounds
        for feature in (
            [selected_feature]
            if selected_feature is not None
            else plot_geojson["features"]
        )
    ]
    min_lon = min(bound[0] for bound in bounds)
    min_lat = min(bound[1] for bound in bounds)
    max_lon = max(bound[2] for bound in bounds)
    max_lat = max(bound[3] for bound in bounds)
    map_view.fit_bounds(
        [[min_lat, min_lon], [max_lat, max_lon]],
        padding=(24, 24),
        max_zoom=10 if selected_feature is not None else 8,
    )

    color_stops = ", ".join(
        f"{color} {index * 100 / (len(scale_colors) - 1):.0f}%"
        for index, color in enumerate(scale_colors)
    )
    legend = f"""
    <div style="
        position: fixed; top: 8px; left: 50%; transform: translateX(-50%);
        z-index: 9999; background: rgba(255,255,255,.94);
        border-radius: 5px; padding: 5px 9px; width: 250px;
        box-shadow: 0 1px 5px rgba(0,0,0,.18);
        font: 11px sans-serif; color: #333;">
      <div style="text-align:center; margin-bottom:3px;">Tech jobs</div>
      <div style="height:8px; background:linear-gradient(to right,{color_stops});"></div>
      <div style="display:flex; justify-content:space-between;">
        <span>0</span><span>{max_count:,}</span>
      </div>
    </div>
    """
    map_view.get_root().html.add_child(folium.Element(legend))
    return map_view


def state_from_map_click(
    click: Optional[Dict[str, Any]],
    data: Dict[str, Any],
) -> Optional[str]:
    if not click or "lat" not in click or "lng" not in click:
        return None

    point = Point(click["lng"], click["lat"])
    for feature in data["features"]:
        if shape(feature["geometry"]).covers(point):
            return feature["properties"]["state"]
    return None


def _format_salary(
    minimum: Any,
    maximum: Any,
    currency: Optional[str],
    period: Optional[str],
) -> Optional[str]:
    if minimum is None and maximum is None:
        return None

    amount = (
        f"{minimum:,.0f} - {maximum:,.0f}"
        if minimum is not None and maximum is not None
        else f"{minimum if minimum is not None else maximum:,.0f}"
    )
    suffix = " ".join(part for part in (currency, period) if part)
    return f"Salary: {suffix} {amount}".strip()


def _format_job_description(description: Optional[str]) -> str:
    if not description or not description.strip():
        return "No description available."

    text = re.sub(r"<br\s*/?>", "\n", description, flags=re.IGNORECASE)
    text = re.sub(r"<li\b[^>]*>", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"</(?:p|div|li|ul|ol|h[1-6])\s*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = html.unescape(re.sub(r"<[^>]*>", "", text))
    # Some source descriptions encode bullet points with this private-use glyph.
    text = text.replace("\uf0b7", "\n• ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    entries: List[Tuple[str, str]] = []
    for raw_line in text.split("\n"):
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            entries.append(("blank", ""))
            continue

        inline_heading = re.match(r"^([^:]{2,60}):\s*(.*)$", line)
        heading_key = (
            inline_heading.group(1).strip().lower()
            if inline_heading
            else line.rstrip(":").strip().lower()
        )
        if line.endswith(":") or heading_key in DESCRIPTION_SECTION_HEADINGS:
            heading_text = (
                inline_heading.group(1).strip()
                if inline_heading
                and heading_key in DESCRIPTION_SECTION_HEADINGS
                else line.rstrip(":").strip()
            )
            entries.append(("heading", heading_text))
            if (
                inline_heading
                and heading_key in DESCRIPTION_SECTION_HEADINGS
                and inline_heading.group(2).strip()
            ):
                entries.append(("text", inline_heading.group(2).strip()))
            continue

        bullet = DESCRIPTION_BULLET_PATTERN.match(line)
        if bullet:
            entries.append(("bullet", bullet.group(1).strip()))
        else:
            entries.append(("text", line))

    formatted_lines: List[str] = []
    index = 0
    while index < len(entries):
        kind, value = entries[index]
        if kind != "heading":
            formatted_lines.append(
                "" if kind == "blank" else f"- {value}" if kind == "bullet" else value
            )
            index += 1
            continue

        end = index + 1
        while end < len(entries) and entries[end][0] != "heading":
            end += 1
        section_entries = entries[index + 1 : end]
        if formatted_lines and formatted_lines[-1]:
            formatted_lines.append("")
        formatted_lines.append(f"**{value}**")
        for section_kind, section_value in section_entries:
            if section_kind == "blank":
                formatted_lines.append("")
            elif section_kind == "bullet":
                formatted_lines.append(f"- {section_value}")
            else:
                formatted_lines.append(section_value)
        index = end

    return "\n".join(formatted_lines).strip() or "No description available."


def _extract_experience_tag(
    description: Optional[str],
    required_experience_years: Any,
) -> Optional[str]:
    if required_experience_years is not None:
        return f"Required experience: {required_experience_years:g} years"
    if not description:
        return None

    for match in EXPERIENCE_PATTERN.finditer(description):
        amount = match.group("amount").strip()
        has_range = bool(re.search(r"[-–]|\bto\b", amount, re.IGNORECASE))
        is_explicit = "+" in amount or has_range
        context = description[max(0, match.start() - 70) : match.end() + 70]
        if PREFERRED_EXPERIENCE_CUE.search(context):
            status = "Preferred"
        elif REQUIRED_EXPERIENCE_CUE.search(context):
            status = "Required"
        elif is_explicit:
            if COMPANY_EXPERIENCE_CUE.search(context):
                continue
            status = None
        else:
            continue

        amount = re.sub(r"\s*(?:-|–|to)\s*", "–", amount, flags=re.IGNORECASE)
        label = f"{amount} years"
        return f"{status} experience: {label}" if status else f"Experience: {label}"

    return None


def _normalize_employment_types(value: Optional[str]) -> List[str]:
    if not value:
        return []

    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [
        item
        for part in text.split(",")
        if (item := part.strip().strip("'\""))
    ]


def _source_badge(listing: Dict[str, Any]) -> str:
    if "source" not in listing:
        return "Source unavailable: restart the dashboard API"
    source = listing["source"]
    if not source:
        return "Source: not recorded"
    label = {
        "jobstreet_kaggle": "Kaggle dataset",
        "headcountlabs": "Headcount",
    }.get(source, source)
    return f"Source: {label}"


def _render_listing_card(
    listing: Dict[str, Any],
    fallback_state: Optional[str] = None,
    container: Any = st,
) -> None:
    title = listing["title"]
    with container.container(border=True):
        st.markdown(f"**{title}**")
        if listing["company"]:
            st.caption(listing["company"])
        if listing.get("url"):
            st.link_button("View job", listing["url"])

        with st.container(horizontal=True, wrap=True):
            st.badge(_source_badge(listing), color="gray")
            freshness_label, freshness_color = FRESHNESS_LABELS[
                listing["freshness_category"]
            ]
            st.badge(freshness_label, color=freshness_color)
            if listing.get("role"):
                st.badge(listing["role"], color="violet")

        tags = [
            (f"{skill} · mentioned", "blue")
            for skill in list(dict.fromkeys(listing["skill_names"] or []))[:6]
        ]
        remaining_skills = (
            len(set(listing["skill_names"] or [])) - len(tags)
        )
        if remaining_skills > 0:
            tags.append((f"+{remaining_skills} skills", "gray"))
        education_colors = {
            "required": "violet",
            "preferred": "blue",
            "unclear": "gray",
        }
        for value, status in zip(
            listing["education_values"] or [],
            listing["education_statuses"] or [],
        ):
            normalized_status = (status or "unclear").lower()
            status_label = {
                "required": "Required",
                "preferred": "Preferred",
            }.get(normalized_status, "Status unclear")
            tags.append(
                (
                    f"{status_label}: {value}",
                    education_colors.get(normalized_status, "gray"),
                )
            )
        experience_tag = _extract_experience_tag(
            listing["description"],
            listing["required_experience_years"],
        )
        if experience_tag:
            tags.append((experience_tag, "violet"))
        tags.extend(
            (f"Benefit: {benefit}", "green")
            for benefit in listing["benefit_names"] or []
        )
        salary = _format_salary(
            listing["salary_min"],
            listing["salary_max"],
            listing["salary_currency"],
            listing["salary_period"],
        )
        if salary:
            tags.append((salary, "blue"))
        if tags:
            with st.container(horizontal=True, wrap=True):
                for label, color in tags:
                    st.badge(label, color=color)

        location_label = ", ".join(
            part
            for part in (
                listing.get("city") or "",
                listing.get("state") or fallback_state or "",
            )
            if part
        )
        metadata = [
            value
            for value in (
                location_label or None,
                (
                    listing["posted_at"].strftime("%Y-%m-%d")
                    if listing["posted_at"]
                    else None
                ),
                ", ".join(
                    _normalize_employment_types(listing["employment_type"])
                )
                or None,
                listing["work_arrangement"],
            )
            if value
        ]
        if metadata:
            st.caption(" · ".join(str(value) for value in metadata))
        with st.expander("Description"):
            st.markdown(_format_job_description(listing["description"]))
        with st.expander("Original description"):
            st.text(
                listing["original_description"]
                or "No original description available."
            )


def render_state_job_browser(
    state: Optional[str],
    state_job_count: int,
) -> None:
    if state is None:
        st.sidebar.info("Click a state on the map to browse its job listings.")
        return

    st.sidebar.subheader(state)
    st.sidebar.caption(f"{state_job_count:,} recognized tech-role listings")
    search_query = st.sidebar.text_input(
        "Search job title, skill, or company",
        key="listing_search",
    )
    freshness = st.sidebar.selectbox(
        "Listing freshness",
        options=["all", *FRESHNESS_LABELS],
        format_func=lambda value: (
            "All" if value == "all" else FRESHNESS_LABELS[value][0]
        ),
        key="listing_freshness",
    )
    freshness_filter = None if freshness == "all" else freshness
    page_key = f"listing_page_{state}"
    filters_key = f"listing_filters_{state}"
    filters = (search_query, freshness)
    if st.session_state.get(filters_key) != filters:
        st.session_state[page_key] = 1
        st.session_state[filters_key] = filters

    page_size = 10
    requested_page = max(1, int(st.session_state.get(page_key, 1)))
    total, listings = load_state_job_listings(
        state,
        search_query,
        requested_page,
        page_size,
        freshness_filter,
    )
    page_count = max(1, (total + page_size - 1) // page_size)
    if requested_page > page_count:
        requested_page = page_count
        st.session_state[page_key] = requested_page
        total, listings = load_state_job_listings(
            state,
            search_query,
            requested_page,
            page_size,
            freshness_filter,
        )
    if page_count > 1:
        selected_page = int(
            st.sidebar.number_input(
                "Page",
                min_value=1,
                max_value=page_count,
                value=requested_page,
                step=1,
                key=page_key,
            )
        )
        if selected_page != requested_page:
            total, listings = load_state_job_listings(
                state,
                search_query,
                selected_page,
                page_size,
                freshness_filter,
            )
    st.sidebar.caption(f"Showing {len(listings):,} of {total:,} matches")
    if not listings:
        st.sidebar.info("No matching job listings in this state.")
        return

    for listing in listings:
        _render_listing_card(listing, fallback_state=state, container=st.sidebar)


def render_job_search_tab() -> None:
    st.subheader("Nationwide tech job search")
    st.caption(
        "Full-text and fuzzy search across job titles, descriptions, and "
        "companies. Leave states empty to search across all of Malaysia."
    )
    options = load_filter_options()

    top_cols = st.columns([3, 1])
    with top_cols[0]:
        search_query = st.text_input(
            "Keywords (title, skill, description, or company)",
            placeholder='e.g. "backend python", kubernetes, Grab',
            key="global_search_query",
        )
    with top_cols[1]:
        sort_label = st.selectbox(
            "Sort by",
            options=["relevance", "newest", "salary_high"],
            format_func=lambda value: {
                "relevance": "Relevance",
                "newest": "Newest first",
                "salary_high": "Highest salary",
            }[value],
            key="global_search_sort",
        )

    row1 = st.columns(3)
    with row1[0]:
        selected_states = st.multiselect(
            "States",
            options=options.get("states", []),
            key="global_search_states",
        )
    with row1[1]:
        selected_roles = st.multiselect(
            "Roles",
            options=options.get("roles", []),
            key="global_search_roles",
        )
    with row1[2]:
        selected_skills = st.multiselect(
            "Skills",
            options=options.get("skills", []),
            key="global_search_skills",
        )

    with st.expander("More filters", expanded=False):
        row2 = st.columns(4)
        with row2[0]:
            skill_match = st.radio(
                "Skill matching",
                options=["all", "any"],
                format_func=lambda value: (
                    "Match all skills" if value == "all" else "Match any skill"
                ),
                horizontal=True,
                key="global_search_skill_match",
            )
        with row2[1]:
            selected_work = st.multiselect(
                "Work arrangement",
                options=options.get("work_arrangements", []),
                key="global_search_work",
            )
        with row2[2]:
            selected_employment = st.multiselect(
                "Employment type",
                options=options.get("employment_types", []),
                key="global_search_employment",
            )
        with row2[3]:
            freshness = st.selectbox(
                "Freshness",
                options=["all", *FRESHNESS_LABELS],
                format_func=lambda value: (
                    "All" if value == "all" else FRESHNESS_LABELS[value][0]
                ),
                key="global_search_freshness",
            )

        row3 = st.columns(4)
        with row3[0]:
            salary_listed = st.checkbox(
                "Only jobs with salary listed",
                key="global_search_salary_listed",
            )
        with row3[1]:
            salary_min_raw = st.number_input(
                "Min salary",
                min_value=0,
                value=0,
                step=500,
                key="global_search_salary_min",
            )
        with row3[2]:
            salary_max_raw = st.number_input(
                "Max salary (0 = no limit)",
                min_value=0,
                value=0,
                step=500,
                key="global_search_salary_max",
            )
        with row3[3]:
            selected_sources = st.multiselect(
                "Source",
                options=options.get("sources", []),
                format_func=lambda src: {
                    "jobstreet_kaggle": "Kaggle dataset",
                    "headcountlabs": "Headcount",
                }.get(src, src),
                key="global_search_sources",
            )

        row4 = st.columns(4)
        with row4[0]:
            exp_min_raw = st.number_input(
                "Min experience (years)",
                min_value=0,
                value=0,
                step=1,
                key="global_search_exp_min",
            )
        with row4[1]:
            exp_max_raw = st.number_input(
                "Max experience (0 = no limit)",
                min_value=0,
                value=0,
                step=1,
                key="global_search_exp_max",
            )
        with row4[2]:
            selected_education = st.multiselect(
                "Education requirement",
                options=options.get("education_values", []),
                key="global_search_education",
            )
        with row4[3]:
            selected_language = st.multiselect(
                "Language requirement",
                options=options.get("languages", []),
                key="global_search_language",
            )

    salary_min = float(salary_min_raw) if salary_min_raw > 0 else None
    salary_max = float(salary_max_raw) if salary_max_raw > 0 else None
    exp_min = int(exp_min_raw) if exp_min_raw > 0 else None
    exp_max = int(exp_max_raw) if exp_max_raw > 0 else None
    freshness_filter = None if freshness == "all" else freshness

    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        st.warning("Min salary cannot be greater than max salary.")
        return
    if exp_min is not None and exp_max is not None and exp_min > exp_max:
        st.warning("Min experience cannot be greater than max experience.")
        return

    current_filters = (
        search_query,
        sort_label,
        tuple(selected_states),
        tuple(selected_roles),
        tuple(selected_skills),
        skill_match,
        salary_listed,
        salary_min,
        salary_max,
        tuple(selected_work),
        tuple(selected_employment),
        freshness_filter,
        tuple(selected_sources),
        exp_min,
        exp_max,
        tuple(selected_education),
        tuple(selected_language),
    )
    if st.session_state.get("global_search_filters") != current_filters:
        st.session_state["global_search_page"] = 1
        st.session_state["global_search_filters"] = current_filters

    page_size = 15
    requested_page = max(1, int(st.session_state.get("global_search_page", 1)))
    total, listings = search_job_listings(
        search_query=search_query,
        states=tuple(selected_states),
        roles=tuple(selected_roles),
        skills=tuple(selected_skills),
        skill_match=skill_match,
        salary_min=salary_min,
        salary_max=salary_max,
        salary_listed=salary_listed,
        work_arrangements=tuple(selected_work),
        employment_types=tuple(selected_employment),
        experience_min=exp_min,
        experience_max=exp_max,
        educations=tuple(selected_education),
        languages=tuple(selected_language),
        sources=tuple(selected_sources),
        freshness=freshness_filter,
        sort=sort_label,
        page_number=requested_page,
        page_size=page_size,
    )
    page_count = max(1, (total + page_size - 1) // page_size)
    if requested_page > page_count:
        requested_page = page_count
        st.session_state["global_search_page"] = requested_page
        total, listings = search_job_listings(
            search_query=search_query,
            states=tuple(selected_states),
            roles=tuple(selected_roles),
            skills=tuple(selected_skills),
            skill_match=skill_match,
            salary_min=salary_min,
            salary_max=salary_max,
            salary_listed=salary_listed,
            work_arrangements=tuple(selected_work),
            employment_types=tuple(selected_employment),
            experience_min=exp_min,
            experience_max=exp_max,
            educations=tuple(selected_education),
            languages=tuple(selected_language),
            sources=tuple(selected_sources),
            freshness=freshness_filter,
            sort=sort_label,
            page_number=requested_page,
            page_size=page_size,
        )

    header_left, header_right = st.columns([3, 1])
    with header_left:
        st.caption(
            f"Showing {len(listings):,} of {total:,} matching tech-role "
            f"listings (page {requested_page} of {page_count})"
        )
    with header_right:
        if page_count > 1:
            st.number_input(
                "Page",
                min_value=1,
                max_value=page_count,
                value=requested_page,
                step=1,
                key="global_search_page",
            )

    if not listings:
        st.info("No matching job listings found. Try relaxing your filters.")
        return

    for listing in listings:
        _render_listing_card(listing)


def _apply_clean_layout(figure: go.Figure, height: int) -> None:
    figure.update_layout(
        height=height,
        margin={"l": 8, "r": 18, "t": 12, "b": 8},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"size": 12},
        xaxis={"gridcolor": "rgba(148,163,184,0.18)", "zeroline": False},
        yaxis={"gridcolor": "rgba(148,163,184,0.12)", "zeroline": False},
    )


def _render_horizontal_bar(
    values: List[Tuple[str, int]],
    color: str,
    key: str,
) -> None:
    if not values:
        st.info("No data available for this selection.")
        return

    figure = go.Figure(
        go.Bar(
            x=[count for _, count in reversed(values)],
            y=[name for name, _ in reversed(values)],
            orientation="h",
            marker={"color": color, "cornerradius": 4},
            hovertemplate="%{y}<br>%{x:,} jobs<extra></extra>",
        )
    )
    _apply_clean_layout(figure, max(250, 34 * len(values)))
    figure.update_layout(xaxis_title="Job listings", yaxis_title=None)
    st.plotly_chart(
        figure,
        width="stretch",
        config={"displayModeBar": False},
        key=key,
    )


def _render_posting_trend(
    values: List[Tuple[Any, Optional[int]]],
    key: str,
) -> None:
    if not values:
        st.info("No dated job listings are available for this selection.")
        return

    figure = go.Figure(
        go.Scatter(
            x=[month for month, _ in values],
            y=[count for _, count in values],
            mode="lines+markers",
            connectgaps=False,
            line={"color": "#2563eb", "width": 2.5},
            marker={"color": "#0b7a5c", "size": 6},
            fill="tozeroy",
            fillcolor="rgba(37, 99, 235, 0.08)",
            hovertemplate="%{x|%b %Y}<br>%{y:,} listings<extra></extra>",
        )
    )
    _apply_clean_layout(figure, 300)
    figure.update_layout(
        xaxis_title=None,
        yaxis_title="Listings in dataset",
        yaxis={"rangemode": "tozero"},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config={"displayModeBar": False},
        key=key,
    )


def _render_salary_range_chart(
    rows: List[Dict[str, Any]],
    key: str,
) -> None:
    if not rows:
        st.info("Not enough salary data for this selection (try lowering the minimum sample size).")
        return

    ordered = list(reversed(rows))
    labels = [
        f"{item['label']} ({item['currency']}/{item['period']}, n={item['sample_size']})"
        for item in ordered
    ]
    figure = go.Figure()
    for label, item in zip(labels, ordered):
        figure.add_trace(
            go.Scatter(
                x=[item["p25"], item["p75"]],
                y=[label, label],
                mode="lines",
                line={"color": "rgba(11, 122, 92, 0.45)", "width": 8},
                hoverinfo="skip",
                showlegend=False,
            )
        )
    figure.add_trace(
        go.Scatter(
            x=[item["p25"] for item in ordered],
            y=labels,
            mode="markers",
            name="p25",
            marker={"color": "#64748b", "size": 8},
            hovertemplate="%{y}<br>p25: %{x:,.0f}<extra></extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[item["median"] for item in ordered],
            y=labels,
            mode="markers",
            name="Median",
            marker={"color": "#0b7a5c", "size": 12, "line": {"color": "#ffffff", "width": 1.5}},
            hovertemplate="%{y}<br>Median: %{x:,.0f}<extra></extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[item["p75"] for item in ordered],
            y=labels,
            mode="markers",
            name="p75",
            marker={"color": "#2563eb", "size": 8},
            hovertemplate="%{y}<br>p75: %{x:,.0f}<extra></extra>",
        )
    )
    _apply_clean_layout(figure, max(280, 42 * len(ordered)))
    figure.update_layout(
        xaxis_title="Salary midpoint (grouped by currency & period)",
        yaxis_title=None,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config={"displayModeBar": False},
        key=key,
    )


def _render_skill_trend_lines(
    series: List[Dict[str, Any]],
    key: str,
) -> None:
    if not series:
        st.info("Not enough dated skill mentions to plot monthly trends.")
        return

    figure = go.Figure()
    for idx, item in enumerate(series):
        points = item["points"]
        figure.add_trace(
            go.Scatter(
                x=[point["month"] for point in points],
                y=[point["count"] for point in points],
                mode="lines+markers",
                name=item["skill"],
                line={"color": CHART_PALETTE[idx % len(CHART_PALETTE)], "width": 2.2},
                marker={"size": 5},
                hovertemplate=f"{item['skill']}<br>%{{x}}<br>%{{y:,}} jobs<extra></extra>",
            )
        )
    _apply_clean_layout(figure, 320)
    figure.update_layout(
        xaxis_title=None,
        yaxis_title="Listings mentioning skill",
        yaxis={"rangemode": "tozero"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config={"displayModeBar": False},
        key=key,
    )


def _render_skill_premium_chart(
    rows: List[Dict[str, Any]],
    key: str,
) -> None:
    if not rows:
        st.info("Not enough salaried listings to compute skill salary premiums.")
        return

    ordered = list(reversed(rows[:15]))
    colors = ["#0b7a5c" if item["premium_amount"] >= 0 else "#dc2626" for item in ordered]
    figure = go.Figure(
        go.Bar(
            x=[item["premium_amount"] for item in ordered],
            y=[item["skill"] for item in ordered],
            orientation="h",
            marker={"color": colors, "cornerradius": 4},
            customdata=[
                [
                    item["with_skill_median"],
                    item["without_skill_median"],
                    item["with_skill_count"],
                    item["without_skill_count"],
                    item["currency"],
                    item["period"],
                    item["premium_pct"] if item["premium_pct"] is not None else 0,
                ]
                for item in ordered
            ],
            hovertemplate=(
                "<b>%{y}</b><br>"
                "Difference: %{x:+,.0f} %{customdata[4]}/%{customdata[5]} (%{customdata[6]:+.1f}%)<br>"
                "With skill: %{customdata[0]:,.0f} (n=%{customdata[2]})<br>"
                "Without skill: %{customdata[1]:,.0f} (n=%{customdata[3]})"
                "<extra></extra>"
            ),
        )
    )
    _apply_clean_layout(figure, max(280, 34 * len(ordered)))
    currency = ordered[0]["currency"]
    period = ordered[0]["period"]
    figure.update_layout(
        xaxis_title=f"Median salary difference ({currency}/{period}, with vs without skill)",
        yaxis_title=None,
        xaxis={"zeroline": True, "zerolinecolor": "rgba(100,116,139,0.5)"},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config={"displayModeBar": False},
        key=key,
    )


def render_skill_match_tab(
    *,
    source_filter: Optional[str],
    time_window: str,
) -> None:
    st.subheader("Skill match & gap finder")
    st.caption(
        "Pick the skills you have to rank jobs by overlap percentage, inspect "
        "missing skills per listing, and see the highest-impact skills to learn next."
    )
    options = load_filter_options()

    top_cols = st.columns([2.2, 1.2, 1.2])
    with top_cols[0]:
        my_skills = st.multiselect(
            "Your skills",
            options=options.get("skills", []),
            placeholder="Select Python, SQL, Docker...",
            key="match_skills",
        )
    with top_cols[1]:
        match_roles = st.multiselect(
            "Target roles (optional)",
            options=options.get("roles", []),
            key="match_roles",
        )
    with top_cols[2]:
        match_states = st.multiselect(
            "Preferred states (optional)",
            options=options.get("states", []),
            key="match_states",
        )

    min_match_pct = float(
        st.slider(
            "Minimum match %",
            min_value=0,
            max_value=100,
            value=0,
            step=10,
            key="match_min_pct",
        )
    )

    if not my_skills:
        st.info("Select at least one skill above to rank matching tech jobs.")
        return

    match_filters = (
        tuple(my_skills),
        tuple(match_roles),
        tuple(match_states),
        min_match_pct,
        source_filter,
        time_window,
    )
    if st.session_state.get("match_filters") != match_filters:
        st.session_state["match_page"] = 1
        st.session_state["match_filters"] = match_filters

    page_size = 15
    requested_page = max(1, int(st.session_state.get("match_page", 1)))
    result = load_skill_matches(
        skills=tuple(my_skills),
        states=tuple(match_states),
        roles=tuple(match_roles),
        source=source_filter,
        time_window=time_window,
        min_match_pct=min_match_pct,
        page_number=requested_page,
        page_size=page_size,
    )
    total = result["total"]
    matches = result["matches"]
    page_count = max(1, (total + page_size - 1) // page_size)
    if requested_page > page_count:
        requested_page = page_count
        st.session_state["match_page"] = requested_page
        result = load_skill_matches(
            skills=tuple(my_skills),
            states=tuple(match_states),
            roles=tuple(match_roles),
            source=source_filter,
            time_window=time_window,
            min_match_pct=min_match_pct,
            page_number=requested_page,
            page_size=page_size,
        )
        matches = result["matches"]

    gaps = result.get("top_missing_skills", [])
    if gaps:
        with st.expander("Top skill gaps in your target jobs", expanded=True):
            gap_df = [
                {
                    "Skill to learn": item["skill"],
                    "Missing in jobs": item["missing_in_jobs"],
                    "% of target jobs": f"{item['share_pct']:.1f}%",
                }
                for item in gaps
            ]
            st.dataframe(gap_df, hide_index=True, width="stretch")

    header_left, header_right = st.columns([3, 1])
    with header_left:
        st.caption(
            f"Showing {len(matches):,} of {total:,} ranked jobs "
            f"(page {requested_page} of {page_count})"
        )
    with header_right:
        if page_count > 1:
            st.number_input(
                "Page",
                min_value=1,
                max_value=page_count,
                value=requested_page,
                step=1,
                key="match_page",
            )

    if not matches:
        st.info("No jobs meet that minimum match percentage. Try lowering it.")
        return

    for item in matches:
        with st.container(border=True):
            head_left, head_right = st.columns([4, 1])
            with head_left:
                st.markdown(f"**{item['title']}**")
                meta_parts = [
                    p
                    for p in (
                        item.get("company"),
                        item.get("city") or "",
                        item.get("state") or "",
                        item.get("role") or "",
                        item.get("work_arrangement") or "",
                    )
                    if p
                ]
                if meta_parts:
                    st.caption(" · ".join(meta_parts))
            with head_right:
                st.metric(
                    "Match",
                    f"{item['match_pct']:.0f}%",
                    f"{item['matched_count']}/{item['total_job_skills']} skills",
                )
            st.progress(min(max(item["match_pct"] / 100.0, 0.0), 1.0))
            with st.container(horizontal=True, wrap=True):
                for s_name in item.get("matched_skills", []):
                    st.badge(f"✓ {s_name}", color="green")
                for s_name in item.get("missing_skills", [])[:8]:
                    st.badge(f"Missing: {s_name}", color="orange")
                extra_missing = max(0, len(item.get("missing_skills", [])) - 8)
                if extra_missing:
                    st.badge(f"+{extra_missing} more", color="gray")
            if item.get("url"):
                st.link_button("View job", item["url"])


def render_insights_tab(
    *,
    selected_state: Optional[str],
    source_filter: Optional[str],
    time_window: str,
    available_roles: List[str],
) -> None:
    st.subheader(
        f"Market insights & salary — {selected_state}"
        if selected_state
        else "Market insights & salary — Malaysia"
    )
    st.caption(
        "Outlier-guarded salary percentiles, skill demand trends, co-occurrence, "
        "work arrangements, and benefits."
    )

    filter_cols = st.columns([1.4, 1.4, 1])
    with filter_cols[0]:
        role_choice = st.selectbox(
            "Focus role (optional)",
            options=["All tech roles", *available_roles],
            key="insights_role",
        )
    role_filter = None if role_choice == "All tech roles" else role_choice
    with filter_cols[1]:
        skill_input = st.text_input(
            "Focus skill for co-occurrence & trend",
            placeholder="e.g. Python, Docker, SQL",
            key="insights_skill",
        ).strip()
    skill_filter = skill_input or None
    with filter_cols[2]:
        min_samples = int(
            st.slider(
                "Min salary sample size",
                min_value=1,
                max_value=50,
                value=5,
                step=1,
                key="insights_min_samples",
            )
        )

    insights = load_dashboard_insights(
        state=selected_state,
        source=source_filter,
        time_window=time_window,
        role=role_filter,
        skill=skill_filter,
        min_samples=min_samples,
    )

    # 1. Salary Explorer
    st.markdown("#### Salary explorer (p25 · median · p75)")
    sal_tab_role, sal_tab_state, sal_tab_exp, sal_tab_work = st.tabs(
        ["By role", "By state", "By experience", "By work arrangement"]
    )
    with sal_tab_role:
        _render_salary_range_chart(insights["salary_by_role"], "salary-by-role")
    with sal_tab_state:
        _render_salary_range_chart(insights["salary_by_state"], "salary-by-state")
    with sal_tab_exp:
        _render_salary_range_chart(insights["salary_by_experience"], "salary-by-exp")
    with sal_tab_work:
        _render_salary_range_chart(
            insights["salary_by_work_arrangement"], "salary-by-work"
        )

    st.divider()

    # 2. Skill Trends
    st.markdown("#### Skill demand trends")
    trends = insights["skill_trends"]
    trend_source_note = (
        "Powered by materialized `skill_trends` table."
        if trends.get("source") == "materialized"
        else "Computed live for the selected filters."
    )
    st.caption(
        f"{trend_source_note} Rising and declining skills compare the second "
        "half vs first half of observed months."
    )
    _render_skill_trend_lines(trends.get("series", []), "skill-trend-lines")

    rising_col, declining_col = st.columns(2)
    with rising_col:
        st.markdown("**Rising skills**")
        rising = trends.get("rising", [])
        if rising:
            st.dataframe(
                [
                    {
                        "Skill": item["skill"],
                        "Prior avg/mo": item["prior_avg"],
                        "Recent avg/mo": item["recent_avg"],
                        "Change": f"+{item['change']}",
                        "%": (
                            f"+{item['pct_change']}%"
                            if item["pct_change"] is not None
                            else "new"
                        ),
                    }
                    for item in rising
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("Need at least two observed months with rising skills.")
    with declining_col:
        st.markdown("**Declining skills**")
        declining = trends.get("declining", [])
        if declining:
            st.dataframe(
                [
                    {
                        "Skill": item["skill"],
                        "Prior avg/mo": item["prior_avg"],
                        "Recent avg/mo": item["recent_avg"],
                        "Change": str(item["change"]),
                        "%": (
                            f"{item['pct_change']}%"
                            if item["pct_change"] is not None
                            else "—"
                        ),
                    }
                    for item in declining
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("Need at least two observed months with declining skills.")

    st.divider()

    # 3. Role-conditional skills & Co-occurrence
    st.markdown("#### Role skills & skill co-occurrence")
    rc_col, co_col = st.columns(2)
    with rc_col:
        heading = (
            f"Top skills for {role_filter}"
            if role_filter
            else "Top skills across all tech roles"
        )
        st.markdown(f"**{heading}**")
        _render_horizontal_bar(
            [tuple(row) for row in insights["top_skills_for_role"]],
            "#0b7a5c",
            "insights-role-skills",
        )
    with co_col:
        cooccurrence = insights["skill_cooccurrence"]
        if skill_filter:
            st.markdown(f"**Skills often listed with {skill_filter}**")
            if cooccurrence:
                st.dataframe(
                    [
                        {
                            "Companion skill": item["skill"],
                            "Shared jobs": item["count"],
                            "% of listings": f"{item['share_pct']:.1f}%",
                        }
                        for item in cooccurrence
                    ],
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.info(f"No co-occurring skills found for '{skill_filter}'.")
        else:
            st.markdown("**Most common skill pairs**")
            if cooccurrence:
                st.dataframe(
                    [
                        {
                            "Skill A": item["skill_a"],
                            "Skill B": item["skill_b"],
                            "Shared jobs": item["count"],
                        }
                        for item in cooccurrence
                    ],
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.info("No skill pairs available for this selection.")

    st.divider()

    # 4. Salary premium by skill
    st.markdown("#### Skill salary premium")
    st.caption(
        "Compares median salary midpoint of jobs mentioning a skill versus jobs "
        "without it (primary currency/period in the selected scope)."
    )
    _render_skill_premium_chart(
        insights["skill_salary_premium"], "skill-salary-premium"
    )

    st.divider()

    # 5. Work arrangement & benefits
    st.markdown("#### Work arrangements & benefits")
    wa_col, ben_col = st.columns(2)
    with wa_col:
        st.markdown("**Work arrangement**")
        _render_horizontal_bar(
            [tuple(row) for row in insights["work_arrangement_counts"]],
            "#2563eb",
            "insights-work-arrangement",
        )
    with ben_col:
        st.markdown("**Top benefits mentioned**")
        _render_horizontal_bar(
            [tuple(row) for row in insights["benefit_counts"]],
            "#7c3aed",
            "insights-benefits",
        )


def render_environment_switch(db_name: str) -> None:
    if db_name == "job_market":
        st.caption("Environment: **Production**")
        st.link_button(
            "Switch to Developer",
            os.getenv("DEVELOPER_DASHBOARD_URL", "http://127.0.0.1:18501"),
        )
    elif db_name == "job_market_smoke":
        st.caption("Environment: **Developer (smoke)**")
        st.link_button(
            "Switch to Production",
            os.getenv("PRODUCTION_DASHBOARD_URL", "http://127.0.0.1:8501"),
        )


def main() -> None:
    _inject_theme_css()
    st.markdown('<div class="cakna-hero-bar">', unsafe_allow_html=True)
    st.title("CAKNA - By & For Local Developers")
    st.caption(
        "Malaysian tech job intelligence: market map, multi-facet job search, "
        "salary benchmarks, and skill trends."
    )
    st.markdown("</div>", unsafe_allow_html=True)

    db_name = os.getenv("DB_NAME", "from pipeline/.env")
    render_environment_switch(db_name)

    scope_left, scope_mid, scope_right = st.columns([1.2, 1.2, 2.0])
    with scope_left:
        selected_source_key = st.selectbox(
            "Data source",
            options=list(SOURCE_OPTIONS.keys()),
            format_func=lambda k: SOURCE_OPTIONS[k],
            key="global_data_source",
        )
    with scope_mid:
        selected_window = st.selectbox(
            "Time window",
            options=list(TIME_WINDOW_OPTIONS.keys()),
            format_func=lambda k: TIME_WINDOW_OPTIONS[k],
            key="global_time_window",
        )
    source_filter = None if selected_source_key == "all" else selected_source_key
    with scope_right:
        generated_at = datetime.fromtimestamp(
            GEOJSON_PATH.stat().st_mtime
        ).strftime("%Y-%m-%d %H:%M")
        st.caption(
            f"Database: `{db_name}` · Map data: {generated_at}\n\n"
            "Separate **Headcount (live)** from **Kaggle (archive)** to avoid "
            "mixing current demand with historical listings. Headcount listings "
            "older than 30 days or undated are hidden."
        )

    geojson = load_state_geojson()
    (
        total_listings,
        tech_jobs,
        state_counts,
        unlocated_jobs,
        top_skills,
        role_counts,
        tech_role_names,
    ) = load_dashboard_data(source=source_filter, time_window=selected_window)
    states = [
        {
            "state": feature["properties"]["state"],
            "jobs": state_counts.get(feature["properties"]["state"], 0),
        }
        for feature in geojson["features"]
    ]
    mapped_jobs = sum(state["jobs"] for state in states)
    coverage = mapped_jobs / tech_jobs * 100 if tech_jobs else 0

    if mapped_jobs + unlocated_jobs != tech_jobs:
        st.warning(
            "The mapped and unmatched counts do not add up to the number of "
            "title-matched tech jobs. Check the locations and role mappings."
        )
    if total_listings and not tech_jobs:
        st.warning(
            "No recognized tech-role titles are classified yet. From the "
            "pipeline directory, run `venv/bin/python -m "
            "enrichment.classify_roles`."
        )

    available_states = [
        feature["properties"]["state"] for feature in geojson["features"]
    ]
    selected_state = st.session_state.get("selected_state")
    if selected_state not in available_states:
        selected_state = None
        st.session_state["selected_state"] = None

    overview_tab, search_tab, insights_tab, match_tab = st.tabs(
        ["Overview & Map", "Job Search", "Insights & Salary", "Skill Match"]
    )

    with overview_tab:
        map_heading, map_action = st.columns([4, 2])
        with map_heading:
            heading = (
                f"Jobs by state: {selected_state}"
                if selected_state
                else "Jobs by state"
            )
            st.subheader(heading)
        map_generation = st.session_state.get("state_map_generation", 0)
        with map_action:
            if st.button(
                "Zoom out",
                icon=":material/zoom_out:",
                key="zoom_out_state",
                use_container_width=True,
            ):
                st.session_state["selected_state"] = None
                st.session_state["state_map_generation"] = map_generation + 1
                st.session_state.pop(f"state_map_{map_generation}", None)
                st.rerun()

        map_event = st_folium(
            build_state_map(geojson, state_counts, selected_state),
            height=420,
            use_container_width=True,
            returned_objects=["last_clicked"],
            key=f"state_map_{map_generation}",
        )
        clicked_state = state_from_map_click(
            map_event.get("last_clicked"),
            geojson,
        )
        if clicked_state and clicked_state != selected_state:
            st.session_state["selected_state"] = clicked_state
            st.rerun()

        render_state_job_browser(
            selected_state,
            state_counts.get(selected_state, 0) if selected_state else 0,
        )

        st.subheader("Malaysia-wide overview")
        metric_columns = st.columns(4)
        metric_columns[0].metric("All listings", f"{total_listings:,}")
        metric_columns[1].metric(
            "Title-matched tech roles",
            f"{tech_jobs:,}",
            f"{tech_jobs / total_listings * 100:.1f}% of listings"
            if total_listings
            else None,
        )
        metric_columns[2].metric(
            "Tech roles mapped to a state",
            f"{mapped_jobs:,}",
            f"{coverage:.1f}% of title-matched roles",
        )
        metric_columns[3].metric("Tech roles without a state", f"{unlocated_jobs:,}")

        st.subheader(
            f"Statistics for {selected_state}" if selected_state else "State statistics"
        )
        st.caption(
            "Role and skill counts are listings mentioning those categories; "
            "language and education rows distinguish required, preferred, and "
            "unclear mentions."
        )
        (
            state_roles,
            state_skills,
            state_requirements,
            job_type_counts,
            posting_trend,
        ) = load_dashboard_statistics(
            selected_state,
            source=source_filter,
            time_window=selected_window,
        )
        role_column, skill_column, requirement_column = st.columns([1, 1, 1.35])
        with role_column:
            st.markdown("**Top job roles**")
            _render_horizontal_bar(
                state_roles,
                "#356c9a",
                f"role-stats-{selected_state or 'all'}",
            )
        with skill_column:
            st.markdown("**Top skills mentioned**")
            _render_horizontal_bar(
                state_skills,
                "#0b7a5c",
                f"skill-stats-{selected_state or 'all'}",
            )
        with requirement_column:
            st.markdown("**Language and education requirements**")
            if state_requirements:
                st.dataframe(
                    [
                        {
                            "Type": requirement_type.title(),
                            "Requirement": requirement_value,
                            "Required": required,
                            "Preferred": preferred,
                            "Unclear": unclear,
                        }
                        for (
                            requirement_type,
                            requirement_value,
                            required,
                            preferred,
                            unclear,
                        ) in state_requirements
                    ],
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.info("No language or education requirement mentions were found.")

        st.subheader("Employment types and posting volume")
        job_type_column, posting_column = st.columns([1, 1.4])
        with job_type_column:
            st.markdown("**Employment type**")
            st.caption(
                "Listings with multiple types are counted once in each category."
            )
            _render_horizontal_bar(
                job_type_counts,
                "#0b7a5c",
                f"job-type-stats-{selected_state or 'all'}",
            )
        with posting_column:
            st.markdown("**Observed monthly postings**")
            st.caption(
                "Shows dated listings in this dataset, not overall market growth "
                "or a forecast. Months with no records are left as gaps."
            )
            _render_posting_trend(
                posting_trend,
                f"posting-trend-{selected_state or 'all'}",
            )

        with st.expander("How the tech-role filter works"):
            st.write(
                "A listing is included only when its title matches one of these "
                "role groups. Generic Business Analyst titles are excluded; "
                "titles that explicitly mention IT, technology, software, "
                "systems, or enterprise platforms are included separately."
            )
            st.caption(", ".join(tech_role_names))
            st.dataframe(
                [{"role": role, "jobs": count} for role, count in role_counts],
                hide_index=True,
                width="stretch",
            )

    with search_tab:
        render_job_search_tab()

    with insights_tab:
        render_insights_tab(
            selected_state=selected_state,
            source_filter=source_filter,
            time_window=selected_window,
            available_roles=tech_role_names,
        )

    with match_tab:
        render_skill_match_tab(
            source_filter=source_filter,
            time_window=selected_window,
        )


if __name__ == "__main__":
    main()
