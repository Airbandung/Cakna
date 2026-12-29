"""CAKNA dashboard composition root.

API and cache loaders remain in this module for backwards-compatible imports.
Presentation concerns live in focused dashboard modules.
"""

import os
from datetime import datetime

import streamlit as st
from streamlit_folium import st_folium

from dashboard.constants import (
    GEOJSON_PATH,
    SOURCE_OPTIONS,
    TIME_WINDOW_OPTIONS,
)
from dashboard.formatters import (
    _extract_experience_tag,  # noqa: F401
    _format_job_description,  # noqa: F401
    _format_salary,  # noqa: F401
    _normalize_employment_types,  # noqa: F401
    _source_badge,  # noqa: F401
)
from dashboard.map_view import build_state_map, state_from_map_click
from dashboard.listings import (
    render_job_search_tab,
    render_state_job_browser,
)
from dashboard.api_client import (
    _parse_api_listings,  # noqa: F401
    _request_api,  # noqa: F401
    load_dashboard_data,
    load_dashboard_insights,  # noqa: F401
    load_dashboard_statistics,
    load_filter_options,
    load_job_detail,  # noqa: F401
    load_skill_matches,  # noqa: F401
    load_state_geojson,
    load_state_job_listings,  # noqa: F401
    search_job_listings,  # noqa: F401
)
from dashboard.charts import (
    _render_horizontal_bar,
    _render_posting_trend,
    _render_requirements_chart,
)
from dashboard.insights import render_insights_tab, render_skill_match_tab

st.set_page_config(
    page_title="CAKNA - for & by Local Developers",
    page_icon="🇲🇾",
    layout="wide",
)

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
        .cakna-footer {
            margin-top: 2.5rem;
            padding: 1.25rem 0 0.5rem 0;
            border-top: 1px solid rgba(148, 163, 184, 0.28);
            text-align: center;
            opacity: 0.78;
            font-size: 0.82rem;
        }
        .cakna-footer a {
            color: #0b7a5c;
            text-decoration: none;
            font-weight: 600;
        }
        </style>
        """,
        unsafe_allow_html=True,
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


def render_footer() -> None:
    st.markdown(
        """
        <footer class="cakna-footer">
            <div><strong>CAKNA</strong> — Malaysian tech job intelligence for local developers</div>
            <div>
                Data from Headcount and Kaggle
                · <a href="https://github.com/Airbandung/Cakna" target="_blank" rel="noopener noreferrer">GitHub</a>
                · <a href="https://www.linkedin.com/in/masaki-james-39347b2b5/" target="_blank" rel="noopener noreferrer">LinkedIn</a>
            </div>
        </footer>
        """,
        unsafe_allow_html=True,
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

    try:
        available_sources = load_filter_options().get("sources", [])
    except RuntimeError:
        available_sources = []
    source_keys = (
        ["all", *[src for src in available_sources if src in SOURCE_OPTIONS]]
        if len(available_sources) > 1
        else available_sources or list(SOURCE_OPTIONS.keys())
    )
    if not source_keys:
        source_keys = list(SOURCE_OPTIONS.keys())

    scope_left, scope_mid, scope_right = st.columns([1.15, 1.15, 2.1])
    with scope_left:
        selected_source_key = st.selectbox(
            "Data source",
            options=source_keys,
            format_func=lambda k: SOURCE_OPTIONS.get(k, str(k)),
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
    generated_at = datetime.fromtimestamp(
        GEOJSON_PATH.stat().st_mtime
    ).strftime("%Y-%m-%d %H:%M")
    with scope_right:
        st.caption(
            "Use **Time window** to filter by posting date across sources."
            if len(source_keys) == 1
            else "Separate **Headcount (live)** from **Kaggle (archive)** to "
            "avoid mixing current demand with historical listings."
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
        map_heading, map_select, map_action = st.columns([2.6, 1.8, 1.2])
        with map_heading:
            heading = (
                f"Jobs by state: {selected_state}"
                if selected_state
                else "Jobs by state"
            )
            st.subheader(heading)
            if selected_state:
                st.caption(
                    f"{state_counts.get(selected_state, 0):,} tech-role listings "
                    "· Open the sidebar to browse listings."
                )
        state_choices = [None, *sorted(available_states)]
        if st.session_state.get("state_quick_select") not in state_choices or (
            st.session_state.get("state_quick_select") != selected_state
        ):
            st.session_state["state_quick_select"] = (
                selected_state if selected_state in state_choices else None
            )

        def _sync_state_from_dropdown() -> None:
            st.session_state["selected_state"] = st.session_state[
                "state_quick_select"
            ]

        with map_select:
            st.selectbox(
                "Jump to state",
                options=state_choices,
                format_func=lambda s: (
                    "All Malaysia"
                    if s is None
                    else f"{s} ({state_counts.get(s, 0):,})"
                ),
                label_visibility="collapsed",
                key="state_quick_select",
                on_change=_sync_state_from_dropdown,
            )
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
            _render_requirements_chart(
                state_requirements,
                f"req-stats-{selected_state or 'all'}",
            )
            if state_requirements:
                with st.expander("View requirement counts table"):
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

    st.caption(f"Database: `{db_name}` · Map data: {generated_at}")
    render_footer()


if __name__ == "__main__":
    main()