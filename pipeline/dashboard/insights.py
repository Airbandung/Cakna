"""Market-insights and skill-match Streamlit views."""

from typing import List, Optional

import streamlit as st

from dashboard.api_client import (
    load_dashboard_insights,
    load_filter_options,
    load_skill_matches,
)
from dashboard.charts import (
    _render_horizontal_bar,
    _render_salary_range_chart,
    _render_skill_premium_chart,
    _render_skill_trend_lines,
)
from dashboard.formatters import _work_arrangement_label

def render_skill_match_tab(
    *,
    source_filter: Optional[str],
    time_window: str,
) -> None:
    """Show the jobs that fit the user's skills, and which skills to learn next."""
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
                    "% of target jobs": float(item["share_pct"]),
                }
                for item in gaps
            ]
            st.dataframe(
                gap_df,
                hide_index=True,
                width="stretch",
                column_config={
                    "% of target jobs": st.column_config.ProgressColumn(
                        "% of target jobs",
                        format="%.1f%%",
                        min_value=0.0,
                        max_value=100.0,
                    ),
                },
            )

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
                        _work_arrangement_label(item.get("work_arrangement")),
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
    """Show salaries, skill trends, work arrangements and benefits."""
    st.subheader(
        f"Market insights & salary — {selected_state}"
        if selected_state
        else "Market insights & salary — Malaysia"
    )
    st.caption(
        "Outlier-guarded salary percentiles, skill demand trends, co-occurrence, "
        "work arrangements, and benefits."
    )

    try:
        available_skills = load_filter_options().get("skills", [])
    except RuntimeError:
        available_skills = []

    filter_cols = st.columns([1.4, 1.4, 1])
    with filter_cols[0]:
        role_choice = st.selectbox(
            "Focus role (optional)",
            options=["All tech roles", *available_roles],
            key="insights_role",
        )
    role_filter = None if role_choice == "All tech roles" else role_choice
    with filter_cols[1]:
        skill_choice = st.selectbox(
            "Focus skill for co-occurrence & trend",
            options=["All skills", *available_skills],
            key="insights_skill_select",
        )
    skill_filter = None if skill_choice == "All skills" else skill_choice
    with filter_cols[2]:
        min_samples = int(
            st.slider(
                "Min salary sample size",
                min_value=20,
                max_value=50,
                value=20,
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
    st.caption(
        "Rising and declining skills compare each skill's "
        "**% share of tech job postings** in the second half vs first half of "
        "observed months (reducing archive-burst skew)."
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
                        "Prior share": f"{item.get('prior_share_pct', 0):.1f}%",
                        "Recent share": f"{item.get('recent_share_pct', 0):.1f}%",
                        "Δ pp": f"{item.get('share_change_pp', 0):+.2f} pp",
                        "Mentions": item["total"],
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
                        "Prior share": f"{item.get('prior_share_pct', 0):.1f}%",
                        "Recent share": f"{item.get('recent_share_pct', 0):.1f}%",
                        "Δ pp": f"{item.get('share_change_pp', 0):+.2f} pp",
                        "Mentions": item["total"],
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
        "without it (primary currency/period in the selected scope). A skill needs "
        "at least 20 salaried jobs with it and 20 without it, each from 5 or more "
        "employers with none over half, to appear. Differences "
        "can come from the type of job rather than the skill."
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


