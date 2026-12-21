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
API_TIMEOUT_SECONDS = 10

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


@st.cache_data(ttl=300)
def load_dashboard_data() -> Tuple[
    int,
    int,
    Dict[str, int],
    int,
    List[Tuple[str, int]],
    List[Tuple[str, int]],
    List[str],
]:
    data = _request_api("/api/dashboard")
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
def load_dashboard_statistics(
    state: Optional[str],
) -> Tuple[
    List[Tuple[str, int]],
    List[Tuple[str, int]],
    List[Tuple[str, str, int, int, int]],
    List[Tuple[str, int]],
    List[Tuple[Any, Optional[int]]],
]:
    data = _request_api("/api/statistics", {"state": state})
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
        "Search job title or company",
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
    total, _ = load_state_job_listings(
        state, search_query, 1, page_size, freshness_filter
    )
    page_count = max(1, (total + page_size - 1) // page_size)
    current_page = min(st.session_state.get(page_key, 1), page_count)
    st.session_state[page_key] = current_page
    if page_count > 1:
        current_page = st.sidebar.number_input(
            "Page",
            min_value=1,
            max_value=page_count,
            step=1,
            key=page_key,
        )

    total, listings = load_state_job_listings(
        state,
        search_query,
        int(current_page),
        page_size,
        freshness_filter,
    )
    st.sidebar.caption(f"Showing {len(listings):,} of {total:,} matches")
    if not listings:
        st.sidebar.info("No matching job listings in this state.")
        return

    for listing in listings:
        title = listing["title"]
        with st.sidebar.container(border=True):
            st.markdown(f"**{title}**")
            if listing["company"]:
                st.caption(listing["company"])
            if listing.get("url"):
                st.link_button("View job", listing["url"])

            st.badge(_source_badge(listing), color="gray")
            freshness_label, freshness_color = FRESHNESS_LABELS[
                listing["freshness_category"]
            ]
            st.badge(freshness_label, color=freshness_color)
            tags = [
                (f"{skill} · mentioned", "blue")
                for skill in list(
                    dict.fromkeys(listing["skill_names"] or [])
                )[:6]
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

            metadata = [
                value
                for value in (
                    listing["city"] or state,
                    (
                        listing["posted_at"].strftime("%Y-%m-%d")
                        if listing["posted_at"]
                        else None
                    ),
                    ", ".join(
                        _normalize_employment_types(
                            listing["employment_type"]
                        )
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
            marker_color=color,
            hovertemplate="%{y}<br>%{x:,} jobs<extra></extra>",
        )
    )
    figure.update_layout(
        height=max(250, 34 * len(values)),
        margin={"l": 5, "r": 15, "t": 5, "b": 5},
        xaxis_title="Job listings",
        yaxis_title=None,
    )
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
            line={"color": "#356c9a"},
            marker={"color": "#0b7a5c", "size": 6},
            hovertemplate="%{x|%b %Y}<br>%{y:,} listings<extra></extra>",
        )
    )
    figure.update_layout(
        height=300,
        margin={"l": 5, "r": 15, "t": 5, "b": 5},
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
    st.title("CAKNA - By & For Local Developers")
    st.caption(
        "Job counts by state and the most frequently listed skills."
    )
    db_name = os.getenv("DB_NAME", "from pipeline/.env")
    render_environment_switch(db_name)

    geojson = load_state_geojson()
    (
        total_listings,
        tech_jobs,
        state_counts,
        unlocated_jobs,
        top_skills,
        role_counts,
        tech_role_names,
    ) = load_dashboard_data()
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

    generated_at = datetime.fromtimestamp(
        GEOJSON_PATH.stat().st_mtime
    ).strftime("%Y-%m-%d %H:%M")
    st.caption(
        f"Database: `{db_name}` · Map data generated: {generated_at}"
    )
    st.caption(
        "First-pass, title-only filter. Listings that do not match are "
        "unclassified, not confirmed non-tech; description-only matches "
        "are excluded."
    )
    st.caption(
        "Headcount listings older than 30 days or without a date are hidden; "
        "age does not confirm whether a job is closed."
    )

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
    ) = load_dashboard_statistics(selected_state)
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


if __name__ == "__main__":
    main()
