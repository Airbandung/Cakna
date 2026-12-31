"""Streamlit views for listing cards and job search."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import streamlit as st

from dashboard.api_client import (
    load_filter_options,
    load_job_detail,
    load_state_job_listings,
    search_job_listings,
)
from dashboard.constants import (
    FRESHNESS_LABELS,
    LISTING_STATUS_LABELS,
    UNCONFIRMED_AFTER_DAYS,
)
from dashboard.formatters import (
    _extract_experience_tag,
    _format_job_description,
    _format_salary,
    _normalize_employment_types,
    _source_badge,
)

def _load_job_detail_into_state(detail_key: str, job_id: int) -> None:
    st.session_state[detail_key] = load_job_detail(job_id)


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
            status_badge = _listing_status_badge(listing)
            if status_badge:
                st.badge(status_badge[0], color=status_badge[1])
            freshness_label, freshness_color = FRESHNESS_LABELS[
                listing["freshness_category"]
            ]
            st.badge(freshness_label, color=freshness_color)
            if listing.get("role"):
                st.badge(listing["role"], color="violet")

        tags = [
            (skill, "blue")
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
            strict=True,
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
        preview_text = listing.get("description_preview") or ""
        full_description = listing.get("description") or ""
        if full_description:
            with st.expander("Description"):
                st.markdown(_format_job_description(full_description))
            with st.expander("Original description"):
                st.text(
                    listing["original_description"]
                    or "No original description available."
                )
        else:
            if preview_text:
                st.caption(preview_text)
            detail_key = f"job_detail_{listing['job_id']}"
            cached_detail = st.session_state.get(detail_key)
            if cached_detail:
                with st.expander("Description", expanded=True):
                    st.markdown(
                        _format_job_description(cached_detail.get("description") or "")
                    )
                with st.expander("Original description"):
                    st.text(
                        cached_detail.get("original_description")
                        or "No original description available."
                    )
            elif st.button(
                "Load full description",
                key=f"load_detail_{listing['job_id']}_{fallback_state or 'all'}",
                on_click=_load_job_detail_into_state,
                args=(detail_key, listing["job_id"]),
            ):
                pass


def render_state_job_browser(
    state: Optional[str],
    state_job_count: int,
) -> None:
    if state is None:
        st.sidebar.info("Click a state on the map to browse its job listings.")
        return

    st.sidebar.subheader(state)
    st.sidebar.caption(
        f"{state_job_count:,} recognized tech-role listings · "
        "Skill badges indicate mentions."
    )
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


def _listing_status_badge(listing: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    status = listing.get("listing_status")
    if status not in LISTING_STATUS_LABELS:
        return None
    label, color = LISTING_STATUS_LABELS[status]
    confirmed = listing.get("last_confirmed_at")
    if status == "open" and not confirmed:
        label = f"{label}, check date unknown"
    elif status == "open":
        confirmed_at = datetime.fromisoformat(confirmed.replace("Z", "+00:00"))
        age = datetime.now(timezone.utc) - confirmed_at
        if age > timedelta(days=UNCONFIRMED_AFTER_DAYS):
            label, color = "Not confirmed recently", "orange"
        label = f"{label}, last confirmed {confirmed[:10]}"
    return label, color


def _reset_job_search_filters() -> None:
    defaults = {
        "global_search_query": "",
        "global_search_sort": "relevance",
        "global_search_states": [],
        "global_search_roles": [],
        "global_search_skills": [],
        "global_search_skill_match": "all",
        "global_search_work": [],
        "global_search_employment": [],
        "global_search_freshness": "all",
        "global_search_include_archived": False,
        "global_search_salary_listed": False,
        "global_search_salary_min": 0,
        "global_search_salary_max": 0,
        "global_search_sources": [],
        "global_search_exp_min": 0,
        "global_search_exp_max": 0,
        "global_search_education": [],
        "global_search_language": [],
        "global_search_page": 1,
    }
    for key, value in defaults.items():
        st.session_state[key] = value


def render_job_search_tab() -> None:
    st.subheader("Nationwide tech job search")
    st.caption(
        "Full-text and fuzzy search across job titles, descriptions, and "
        "companies. Leave states empty to search across all of Malaysia. "
        "Uses the filters below (independent of the top Data source / Time "
        "window selectors). Skill badges indicate mentions."
    )
    options = load_filter_options()

    top_cols = st.columns([3, 1, 0.8])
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
    with top_cols[2]:
        st.markdown("<div style='height: 1.7rem;'></div>", unsafe_allow_html=True)
        st.button(
            "Reset filters",
            key="global_search_reset",
            on_click=_reset_job_search_filters,
            use_container_width=True,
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

    include_archived = st.toggle(
        "Include archived and closed jobs",
        key="global_search_include_archived",
        help=(
            "Archived jobs come from the fixed Kaggle dataset and can't be "
            "rechecked. Open means Headcount listed the job when it was last "
            "fetched; it may have closed since."
        ),
    )
    status_filter = None if include_archived else "open"

    active_more_filters = sum(
        bool(st.session_state.get(key))
        for key in (
            "global_search_work",
            "global_search_employment",
            "global_search_salary_listed",
            "global_search_salary_min",
            "global_search_salary_max",
            "global_search_sources",
            "global_search_exp_min",
            "global_search_exp_max",
            "global_search_education",
            "global_search_language",
        )
    ) + (1 if st.session_state.get("global_search_freshness", "all") != "all" else 0)
    more_filters_label = (
        f"More filters ({active_more_filters} active)"
        if active_more_filters
        else "More filters"
    )
    # The key keeps the section open when its label changes.
    with st.expander(more_filters_label, expanded=False, key="global_search_more_filters"):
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
                "Min salary per month",
                min_value=0,
                value=0,
                step=500,
                key="global_search_salary_min",
            )
        with row3[2]:
            salary_max_raw = st.number_input(
                "Max salary per month (0 = no limit)",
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
                }.get(src, str(src)),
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
        status_filter,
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
        status=status_filter,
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
            status=status_filter,
            sort=sort_label,
            page_number=requested_page,
            page_size=page_size,
        )

    header_left, prev_col, page_col, next_col = st.columns([3.0, 0.7, 0.9, 0.7])
    with header_left:
        st.caption(
            f"Showing {len(listings):,} of {total:,} matching tech-role "
            f"listings (page {requested_page} of {page_count})"
        )
    if page_count > 1:
        with prev_col:
            st.button(
                "← Prev",
                key="global_search_prev",
                disabled=requested_page <= 1,
                on_click=lambda: st.session_state.update(
                    global_search_page=max(1, requested_page - 1)
                ),
                use_container_width=True,
            )
        with page_col:
            st.number_input(
                "Page",
                min_value=1,
                max_value=page_count,
                value=requested_page,
                step=1,
                key="global_search_page",
                label_visibility="collapsed",
            )
        with next_col:
            st.button(
                "Next →",
                key="global_search_next",
                disabled=requested_page >= page_count,
                on_click=lambda: st.session_state.update(
                    global_search_page=min(page_count, requested_page + 1)
                ),
                use_container_width=True,
            )

    if not listings:
        hint = (
            "Try relaxing your filters."
            if include_archived
            else "Try relaxing your filters or including archived and closed jobs."
        )
        st.info(f"No matching job listings found. {hint}")
        return

    for listing in listings:
        _render_listing_card(listing)


