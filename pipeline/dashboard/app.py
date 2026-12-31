"""The main page of the CAKNA dashboard.

Some imports below look unused, but are kept so other code can import them from
here. Most of the display code is in the other files in this folder.
"""

import json
import os
from datetime import datetime
from typing import Any, Dict, Optional

import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit_folium import st_folium

from dashboard.constants import (
    GEOJSON_PATH,
    SOURCE_OPTIONS,
    TIME_WINDOW_OPTIONS,
)
from dashboard.formatters import (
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
    """Add the page's colours, spacing and animations."""
    st.markdown(
        """
        <style>
        @keyframes caknaFadeUp {
            from {
                opacity: 0;
                transform: translateY(10px);
            }
            to {
                opacity: 1;
                transform: translateY(0);
            }
        }
        @keyframes caknaHeroShift {
            0% { background-position: 0% 50%; }
            50% { background-position: 0% 100%; }
            100% { background-position: 0% 50%; }
        }
        @keyframes caknaFadeIn {
            from { opacity: 0; }
            to { opacity: 1; }
        }
        @keyframes caknaShimmer {
            0% { background-position: -200% 0; }
            100% { background-position: 200% 0; }
        }
        .cakna-skeleton-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 1rem;
            margin: 0.5rem 0 1rem 0;
        }
        .cakna-skeleton-card {
            height: 92px;
            border-radius: 12px;
            border: 1px solid rgba(148, 163, 184, 0.18);
            background: linear-gradient(
                90deg,
                rgba(148, 163, 184, 0.08) 25%,
                rgba(148, 163, 184, 0.22) 50%,
                rgba(148, 163, 184, 0.08) 75%
            );
            background-size: 200% 100%;
            animation: caknaShimmer 1.4s ease-in-out infinite;
        }

        .block-container { padding-top: 1.5rem; padding-bottom: 2.5rem; }

        /* Hero bar with animated emerald-to-blue accent */
        .cakna-hero-bar {
            position: relative;
            padding-left: 1rem;
            margin-bottom: 0.45rem;
            animation: caknaFadeUp 0.45s cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        .cakna-hero-bar::before {
            content: "";
            position: absolute;
            left: 0;
            top: 0.15rem;
            bottom: 0.15rem;
            width: 4px;
            border-radius: 999px;
            background: linear-gradient(180deg, #0b7a5c, #10b981, #2563eb, #0b7a5c);
            background-size: 100% 300%;
            animation: caknaHeroShift 6s ease-in-out infinite;
            box-shadow: 0 0 12px rgba(16, 185, 129, 0.35);
        }

        /* KPI metric cards: fade-up + hover lift/glow */
        div[data-testid="stMetric"] {
            background: rgba(148, 163, 184, 0.08);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 12px;
            padding: 0.85rem 1rem;
            animation: caknaFadeUp 0.45s cubic-bezier(0.22, 1, 0.36, 1) both;
            transition: transform 0.22s ease, border-color 0.22s ease, box-shadow 0.22s ease;
        }
        div[data-testid="stMetric"]:hover {
            transform: translateY(-2px);
            border-color: rgba(16, 185, 129, 0.55);
            box-shadow: 0 8px 20px rgba(11, 122, 92, 0.14);
        }
        div[data-testid="stMetric"] label {
            font-size: 0.82rem;
            opacity: 0.8;
        }

        /* Job listing cards (bordered containers): fade-up + hover lift */
        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 12px;
            animation: caknaFadeUp 0.35s cubic-bezier(0.22, 1, 0.36, 1) both;
            transition: transform 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
        }
        div[data-testid="stVerticalBlockBorderWrapper"]:hover {
            transform: translateY(-2px);
            border-color: rgba(16, 185, 129, 0.48);
            box-shadow: 0 6px 18px rgba(11, 122, 92, 0.12);
        }

        /* Tabs: animated underline indicator + smooth panel fade */
        div[data-testid="stTabs"] button[role="tab"] {
            position: relative;
            font-weight: 600;
            padding: 0.55rem 1rem;
            transition: color 0.2s ease;
        }
        div[data-testid="stTabs"] button[role="tab"]::after {
            content: "";
            position: absolute;
            left: 1rem;
            right: 1rem;
            bottom: 0;
            height: 2px;
            border-radius: 999px;
            background: linear-gradient(90deg, #0b7a5c, #2563eb);
            transform: scaleX(0);
            transform-origin: center;
            transition: transform 0.25s cubic-bezier(0.22, 1, 0.36, 1);
        }
        div[data-testid="stTabs"] button[role="tab"]:hover::after,
        div[data-testid="stTabs"] button[role="tab"][aria-selected="true"]::after {
            transform: scaleX(1);
        }
        div[data-testid="stTabs"] div[role="tabpanel"] {
            animation: caknaFadeIn 0.28s ease both;
        }

        /* Badges / pills smooth hover transition */
        span[data-testid="stBadge"] {
            transition: transform 0.15s ease, filter 0.15s ease;
        }
        span[data-testid="stBadge"]:hover {
            transform: translateY(-1px);
            filter: brightness(1.06);
        }

        /* Footer */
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
            transition: opacity 0.2s ease;
        }
        .cakna-footer a:hover {
            opacity: 0.75;
        }

        /* Accessibility: respect reduced-motion preference */
        @media (prefers-reduced-motion: reduce) {
            .cakna-hero-bar,
            .cakna-hero-bar::before,
            .cakna-skeleton-card,
            div[data-testid="stMetric"],
            div[data-testid="stVerticalBlockBorderWrapper"],
            div[data-testid="stTabs"] div[role="tabpanel"],
            div[data-testid="stTabs"] button[role="tab"]::after,
            span[data-testid="stBadge"] {
                animation: none !important;
                transition: none !important;
                transform: none !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_animated_kpi_cards(
    total_listings: int,
    tech_jobs: int,
    mapped_jobs: int,
    unlocated_jobs: int,
    coverage: float,
) -> None:
    """Render 4 KPI cards with smooth count-up animations."""
    cards = [
        {
            "label": "All listings",
            "value": int(total_listings),
            "sub": "",
        },
        {
            "label": "Title-matched tech roles",
            "value": int(tech_jobs),
            "sub": (
                f"{tech_jobs / total_listings * 100:.1f}% of listings"
                if total_listings
                else ""
            ),
        },
        {
            "label": "Tech roles mapped to a state",
            "value": int(mapped_jobs),
            "sub": f"{coverage:.1f}% of title-matched roles",
        },
        {
            "label": "Tech roles without a state",
            "value": int(unlocated_jobs),
            "sub": "",
        },
    ]
    cards_json = json.dumps(cards)
    html = f"""
    <!doctype html>
    <html>
    <head>
      <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          background: transparent;
          color: inherit;
          padding: 4px 2px 6px 2px;
        }}
        .grid {{
          display: grid;
          grid-template-columns: repeat(4, minmax(0, 1fr));
          gap: 14px;
        }}
        @media (max-width: 780px) {{
          .grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
        }}
        .card {{
          background: rgba(148, 163, 184, 0.10);
          border: 1px solid rgba(148, 163, 184, 0.24);
          border-radius: 12px;
          padding: 14px 16px;
          transition: transform 0.22s ease, border-color 0.22s ease, box-shadow 0.22s ease;
          animation: fadeUp 0.42s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}
        .card:nth-child(2) {{ animation-delay: 0.05s; }}
        .card:nth-child(3) {{ animation-delay: 0.10s; }}
        .card:nth-child(4) {{ animation-delay: 0.15s; }}
        .card:hover {{
          transform: translateY(-2px);
          border-color: rgba(16, 185, 129, 0.58);
          box-shadow: 0 8px 20px rgba(11, 122, 92, 0.16);
        }}
        .label {{
          font-size: 12.5px;
          font-weight: 500;
          color: rgba(100, 116, 139, 0.95);
          margin-bottom: 6px;
        }}
        .value {{
          font-size: 28px;
          font-weight: 700;
          letter-spacing: -0.02em;
          font-variant-numeric: tabular-nums;
          line-height: 1.15;
          color: rgba(15, 23, 42, 0.92);
        }}
        .sub {{
          margin-top: 6px;
          display: inline-block;
          font-size: 11.5px;
          font-weight: 600;
          color: #0b7a5c;
          background: rgba(16, 185, 129, 0.12);
          padding: 2px 8px;
          border-radius: 999px;
          min-height: 18px;
        }}
        .sub:empty {{ visibility: hidden; }}
        @media (prefers-color-scheme: dark) {{
          .label {{ color: rgba(203, 213, 225, 0.85); }}
          .value {{ color: rgba(248, 250, 252, 0.96); }}
          .sub {{
            color: #34d399;
            background: rgba(16, 185, 129, 0.18);
          }}
        }}
        @keyframes fadeUp {{
          from {{ opacity: 0; transform: translateY(10px); }}
          to {{ opacity: 1; transform: translateY(0); }}
        }}
        @media (prefers-reduced-motion: reduce) {{
          .card {{ animation: none !important; transition: none !important; }}
        }}
      </style>
    </head>
    <body>
      <div class="grid" id="kpi-grid"></div>
      <script>
        const cards = {cards_json};
        const grid = document.getElementById("kpi-grid");
        const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const duration = 900;

        cards.forEach((card) => {{
          const el = document.createElement("div");
          el.className = "card";
          el.innerHTML = `
            <div class="label">${{card.label}}</div>
            <div class="value" data-target="${{card.value}}">0</div>
            <div class="sub">${{card.sub}}</div>
          `;
          grid.appendChild(el);
        }});

        const values = grid.querySelectorAll(".value");
        if (reduceMotion) {{
          values.forEach((el) => {{
            el.textContent = Number(el.dataset.target).toLocaleString();
          }});
        }} else {{
          const start = performance.now();
          const tick = (now) => {{
            const t = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - t, 3);
            values.forEach((el) => {{
              const target = Number(el.dataset.target);
              el.textContent = Math.round(target * eased).toLocaleString();
            }});
            if (t < 1) requestAnimationFrame(tick);
          }};
          requestAnimationFrame(tick);
        }}
      </script>
    </body>
    </html>
    """
    st.iframe(html, height=122)


def render_environment_switch(db_name: str) -> None:
    """Show which database is in use, with a link to the other dashboard."""
    if db_name == "job_market":
        st.caption("Environment: **Production**")
        # No default: production is public, and a local link would be broken there.
        developer_url = os.getenv("DEVELOPER_DASHBOARD_URL")
        if developer_url:
            st.link_button("Switch to Developer", developer_url)
    elif db_name == "job_market_smoke":
        st.caption("Environment: **Developer (smoke)**")
        st.link_button(
            "Switch to Production",
            os.getenv("PRODUCTION_DASHBOARD_URL", "http://127.0.0.1:8501"),
        )


def render_footer() -> None:
    """Show the credits and data licences at the bottom of the page."""
    st.markdown(
        """
        <footer class="cakna-footer">
            <div><strong>CAKNA</strong> — Malaysian tech job intelligence for local developers</div>
            <div>
                Contains information from <a href="https://headcountlabs.com" target="_blank" rel="noopener noreferrer">Headcount Labs</a>,
                available under the <a href="https://opendatacommons.org/licenses/odbl/1-0/" target="_blank" rel="noopener noreferrer">Open Database License (ODbL) 1.0</a>.
                Job descriptions belong to their employers.
            </div>
            <div>
                Job locations: <a href="https://www.geonames.org/" target="_blank" rel="noopener noreferrer">GeoNames</a>
                (<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>).
                Company details: © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a>
                and <a href="https://overturemaps.org/" target="_blank" rel="noopener noreferrer">Overture Maps</a>.
                State boundaries: <a href="https://data.humdata.org/dataset/cod-ab-mys" target="_blank" rel="noopener noreferrer">UNHCR via HDX</a>
                (<a href="https://creativecommons.org/licenses/by/3.0/igo/" target="_blank" rel="noopener noreferrer">CC BY-IGO</a>).
            </div>
            <div>
                <a href="https://github.com/Airbandung/Cakna" target="_blank" rel="noopener noreferrer">GitHub</a>
                · <a href="https://www.linkedin.com/in/masaki-james-39347b2b5/" target="_blank" rel="noopener noreferrer">LinkedIn</a>
            </div>
        </footer>
        """,
        unsafe_allow_html=True,
    )


def _render_header() -> None:
    """Show the title and a short description."""
    st.markdown('<div class="cakna-hero-bar">', unsafe_allow_html=True)
    st.title("CAKNA - By & For Local Developers")
    st.caption(
        "Malaysian tech job intelligence: market map, multi-facet job search, "
        "salary benchmarks, and skill trends."
    )
    st.markdown(
        "Want a full release of CAKNA? "
        "[Tell us in 1 minute →](https://forms.gle/NoM37TdpW7NQkfXh6)"
    )
    st.markdown("</div>", unsafe_allow_html=True)


def _load_source_keys() -> list[str]:
    """Return the job sources to offer, with a warning if old demo jobs are included."""
    try:
        available_sources = load_filter_options().get("sources", [])
    except RuntimeError:
        available_sources = []
    if "jobstreet_kaggle" in available_sources:
        st.warning(
            "**Demo mode:** includes archived 2023-2025 job ads. "
            "Not current market data. Do not share or publish."
        )
    source_keys = (
        ["all", *[src for src in available_sources if src in SOURCE_OPTIONS]]
        if len(available_sources) > 1
        else available_sources or ["headcountlabs"]
    )
    if not source_keys:
        source_keys = ["headcountlabs"]
    return source_keys


def _render_scope_filters() -> tuple[Optional[str], str]:
    """Show the source and time menus, and return what was chosen."""
    source_keys = _load_source_keys()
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
    with scope_right:
        st.caption(
            "Use **Time window** to filter by posting date."
        )
    source = None if selected_source_key == "all" else selected_source_key
    return source, selected_window


def _show_loading_cards(placeholder: DeltaGenerator) -> None:
    """Show empty cards while the numbers load."""
    placeholder.markdown(
        '<div class="cakna-skeleton-grid">'
        '<div class="cakna-skeleton-card"></div>'
        '<div class="cakna-skeleton-card"></div>'
        '<div class="cakna-skeleton-card"></div>'
        '<div class="cakna-skeleton-card"></div>'
        "</div>",
        unsafe_allow_html=True,
    )


def _warn_about_counts(
    total_listings: int,
    tech_jobs: int,
    mapped_jobs: int,
    unlocated_jobs: int,
) -> None:
    """Warn if the totals do not add up or no job has a role yet."""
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


def _sync_state_from_dropdown() -> None:
    """Remember the state picked in the menu."""
    st.session_state["selected_state"] = st.session_state["state_quick_select"]


def _render_map(
    geojson: Dict[str, Any],
    state_counts: Dict[str, int],
    selected_state: Optional[str],
    available_states: list[str],
) -> None:
    """Show the map, with a menu and a button to change the selected state."""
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


def _render_state_statistics(
    state: Optional[str],
    source: Optional[str],
    time_window: str,
) -> None:
    """Show role, skill, requirement and posting charts for one state or all."""
    st.subheader(
        f"Statistics for {state}" if state else "State statistics"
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
        state,
        source=source,
        time_window=time_window,
    )
    role_column, skill_column, requirement_column = st.columns([1, 1, 1.35])
    with role_column:
        st.markdown("**Top job roles**")
        _render_horizontal_bar(
            state_roles,
            "#356c9a",
            f"role-stats-{state or 'all'}",
        )
    with skill_column:
        st.markdown("**Top skills mentioned**")
        _render_horizontal_bar(
            state_skills,
            "#0b7a5c",
            f"skill-stats-{state or 'all'}",
        )
    with requirement_column:
        st.markdown("**Language and education requirements**")
        _render_requirements_chart(
            state_requirements,
            f"req-stats-{state or 'all'}",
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
            "Listings with multiple types are counted once in each category. "
            "Most live listings don't state a type, so they show as Not listed."
        )
        _render_horizontal_bar(
            job_type_counts,
            "#0b7a5c",
            f"job-type-stats-{state or 'all'}",
        )
    with posting_column:
        st.markdown("**Observed monthly postings**")
        st.caption(
            "Shows dated listings in this dataset, not overall market growth "
            "or a forecast. Months with no records are left as gaps."
        )
        _render_posting_trend(
            posting_trend,
            f"posting-trend-{state or 'all'}",
        )


def _render_role_filter_help(
    tech_role_names: list[str],
    role_counts: list[tuple[str, int]],
) -> None:
    """Explain which jobs count as tech jobs."""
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


def main() -> None:
    """Draw the whole page: the filters at the top, then the four tabs."""
    _inject_theme_css()
    _render_header()
    db_name = os.getenv("DB_NAME", "from pipeline/.env")
    render_environment_switch(db_name)
    source_filter, selected_window = _render_scope_filters()
    generated_at = datetime.fromtimestamp(
        GEOJSON_PATH.stat().st_mtime
    ).strftime("%Y-%m-%d %H:%M")

    kpi_placeholder = st.empty()
    _show_loading_cards(kpi_placeholder)
    geojson = load_state_geojson()
    (
        total_listings,
        tech_jobs,
        state_counts,
        unlocated_jobs,
        _top_skills,
        role_counts,
        tech_role_names,
    ) = load_dashboard_data(source=source_filter, time_window=selected_window)
    kpi_placeholder.empty()
    states = [
        {
            "state": feature["properties"]["state"],
            "jobs": state_counts.get(feature["properties"]["state"], 0),
        }
        for feature in geojson["features"]
    ]
    mapped_jobs = sum(state["jobs"] for state in states)
    coverage = mapped_jobs / tech_jobs * 100 if tech_jobs else 0

    _warn_about_counts(total_listings, tech_jobs, mapped_jobs, unlocated_jobs)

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
        _render_map(geojson, state_counts, selected_state, available_states)
        render_state_job_browser(
            selected_state,
            state_counts.get(selected_state, 0) if selected_state else 0,
        )

        st.subheader("Malaysia-wide overview")
        _render_animated_kpi_cards(
            total_listings=total_listings,
            tech_jobs=tech_jobs,
            mapped_jobs=mapped_jobs,
            unlocated_jobs=unlocated_jobs,
            coverage=coverage,
        )

        _render_state_statistics(selected_state, source_filter, selected_window)
        _render_role_filter_help(tech_role_names, role_counts)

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