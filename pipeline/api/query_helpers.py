"""Query-building and result-formatting helpers for Cakna API endpoints."""

from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from api.sql import (
    DEDUP_JOB_KEY_SQL, DEDUP_URL_KEY_SQL, FRESHNESS_BOOST_SQL,
    FRESHNESS_CATEGORY_SQL, LISTING_STATUS_SQL, MONTHLY_SALARY_DIVISOR_SQL,
    NORMALIZED_EMPLOYMENT_TYPES_SQL,
    TIME_WINDOW_DAYS, TimeWindow,
)

def _build_scope_filters(
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
) -> Tuple[List[str], List[Any]]:
    clauses: List[str] = ["TRUE"]
    params: List[Any] = []
    if source and source.strip():
        clauses.append("LOWER(COALESCE(j.source, '')) = LOWER(%s)")
        params.append(source.strip())
    days = TIME_WINDOW_DAYS.get(time_window)
    if days is not None:
        clauses.append(
            "j.posted_at IS NOT NULL "
            "AND (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date "
            "- j.posted_at::date <= %s"
        )
        params.append(days)
    return clauses, params


def _has_mv_tech_jobs(cursor) -> bool:
    cursor.execute(
        """
        SELECT to_regclass('public.mv_tech_jobs') IS NOT NULL
           AND to_regclass('pg_temp.jobs') IS NULL
        """
    )
    row = cursor.fetchone()
    return bool(row and row[0])


def _build_tech_jobs_cte(
    role_names: List[str],
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
    *,
    use_materialized_view: bool = False,
) -> Tuple[str, List[Any]]:
    scope_clauses, scope_params = _build_scope_filters(source, time_window)
    # The view is deduplicated across sources, so source filters must run
    # against jobs before deduplication to retain source-specific matches.
    if use_materialized_view and not (source and source.strip()):
        mv_cte_sql = (
            """
            WITH tech_jobs AS (
                SELECT j.job_id, j.location_id
                FROM public.mv_tech_jobs j
                WHERE j.role_name = ANY(%s)
                  AND """
            + " AND ".join(scope_clauses)
            + """
            )
            """
        )
        return mv_cte_sql, [role_names, *scope_params]

    cte_sql = (
        f"""
        WITH url_deduped_tech_jobs AS (
            SELECT
                j.job_id,
                j.title,
                j.company_id,
                j.location_id,
                j.posted_at,
                ROW_NUMBER() OVER (
                    PARTITION BY {DEDUP_URL_KEY_SQL}
                    ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC
                ) AS url_row_num
            FROM jobs j
            JOIN job_role_mapping mapping ON mapping.job_id = j.job_id
            JOIN job_roles roles ON roles.role_id = mapping.role_id
            WHERE mapping.role_type = 'primary'
              AND mapping.confidence = 1.0
              AND roles.name = ANY(%s)
              AND """
        + " AND ".join(scope_clauses)
        + f"""
        ),
        composite_deduped_tech_jobs AS (
            SELECT
                j.job_id,
                j.location_id,
                ROW_NUMBER() OVER (
                    PARTITION BY {DEDUP_JOB_KEY_SQL}
                    ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC
                ) AS job_row_num
            FROM url_deduped_tech_jobs j
            WHERE j.url_row_num = 1
        ),
        tech_jobs AS (
            SELECT job_id, location_id
            FROM composite_deduped_tech_jobs
            WHERE job_row_num = 1
        )
        """
    )
    return cte_sql, [role_names, *scope_params]


def _has_skill_trends_table(cursor) -> bool:
    cursor.execute("SELECT to_regclass('skill_trends') IS NOT NULL")
    row = cursor.fetchone()
    return bool(row and row[0])


def _format_salary_breakdown_rows(rows: List[Tuple[Any, ...]]) -> List[Dict[str, Any]]:
    return [
        {
            "label": row[0],
            "currency": row[1],
            "period": row[2],
            "sample_size": int(row[3]),
            "p25": round(float(row[4]), 2),
            "median": round(float(row[5]), 2),
            "p75": round(float(row[6]), 2),
        }
        for row in rows
    ]


def _compute_skill_trends(
    cursor,
    *,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
    source: Optional[str],
    time_window: TimeWindow,
    role: Optional[str],
    skill: Optional[str],
) -> Dict[str, Any]:
    use_materialized = (
        not state
        and not source
        and time_window == "all"
        and not role
        and _has_skill_trends_table(cursor)
    )
    if use_materialized:
        cursor.execute(
            """
            SELECT s.name, st.month, st.demand_count::integer
            FROM skill_trends st
            JOIN skills s ON s.skill_id = st.skill_id
            ORDER BY st.month, s.name
            """
        )
        rows = cursor.fetchall()
    else:
        rows = []

    extra_clauses = ["j.posted_at IS NOT NULL"]
    extra_params: List[Any] = []
    if state:
        extra_clauses.append("LOWER(l.state) = LOWER(%s)")
        extra_params.append(state)
    if role:
        extra_clauses.append("LOWER(primary_role.name) = LOWER(%s)")
        extra_params.append(role)
    scope_where_sql = " AND ".join(extra_clauses)

    if not rows:
        cursor.execute(
            cte_sql
            + f"""
            SELECT
                s.name,
                date_trunc('month', j.posted_at)::date AS month,
                COUNT(DISTINCT tech_jobs.job_id)::integer AS demand_count
            FROM tech_jobs
            JOIN jobs j ON j.job_id = tech_jobs.job_id
            JOIN job_skills js ON js.job_id = tech_jobs.job_id
            JOIN skills s ON s.skill_id = js.skill_id
            LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
            LEFT JOIN job_role_mapping primary_mapping
                ON primary_mapping.job_id = tech_jobs.job_id
               AND primary_mapping.role_type = 'primary'
               AND primary_mapping.confidence = 1.0
            LEFT JOIN job_roles primary_role
                ON primary_role.role_id = primary_mapping.role_id
            WHERE {scope_where_sql}
            GROUP BY s.name, date_trunc('month', j.posted_at)::date
            ORDER BY month, s.name
            """,
            [*cte_params, *extra_params],
        )
        rows = cursor.fetchall()

    if not rows:
        return {"rising": [], "declining": [], "series": [], "months": []}

    cursor.execute(
        cte_sql
        + f"""
        SELECT
            date_trunc('month', j.posted_at)::date AS month,
            COUNT(DISTINCT tech_jobs.job_id)::integer AS total_jobs
        FROM tech_jobs
        JOIN jobs j ON j.job_id = tech_jobs.job_id
        LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
        LEFT JOIN job_role_mapping primary_mapping
            ON primary_mapping.job_id = tech_jobs.job_id
           AND primary_mapping.role_type = 'primary'
           AND primary_mapping.confidence = 1.0
        LEFT JOIN job_roles primary_role
            ON primary_role.role_id = primary_mapping.role_id
        WHERE {scope_where_sql}
        GROUP BY date_trunc('month', j.posted_at)::date
        ORDER BY month
        """,
        [*cte_params, *extra_params],
    )
    month_totals: Dict[Any, int] = {
        month: int(total) for month, total in cursor.fetchall() if total
    }

    months = sorted({row[1] for row in rows})
    by_skill: Dict[str, Dict[Any, int]] = {}
    totals: Dict[str, int] = {}
    for skill_name, month, count in rows:
        by_skill.setdefault(skill_name, {})[month] = int(count)
        totals[skill_name] = totals.get(skill_name, 0) + int(count)

    def _share_pct(skill_name: str, month: Any) -> float:
        denom = month_totals.get(month, 0)
        if denom <= 0:
            return 0.0
        return (by_skill[skill_name].get(month, 0) / denom) * 100.0

    rising: List[Dict[str, Any]] = []
    declining: List[Dict[str, Any]] = []
    if len(months) >= 2:
        midpoint = len(months) // 2
        prior_months = months[:midpoint]
        recent_months = months[midpoint:]
        min_total = 10 if any(t >= 10 for t in totals.values()) else 1
        deltas: List[Dict[str, Any]] = []
        for skill_name, counts in by_skill.items():
            if totals[skill_name] < min_total:
                continue
            prior_avg = sum(counts.get(m, 0) for m in prior_months) / len(prior_months)
            recent_avg = sum(counts.get(m, 0) for m in recent_months) / len(recent_months)
            diff = recent_avg - prior_avg

            prior_denom = sum(month_totals.get(m, 0) for m in prior_months)
            recent_denom = sum(month_totals.get(m, 0) for m in recent_months)
            prior_share = (
                sum(counts.get(m, 0) for m in prior_months) / prior_denom * 100.0
                if prior_denom > 0
                else 0.0
            )
            recent_share = (
                sum(counts.get(m, 0) for m in recent_months) / recent_denom * 100.0
                if recent_denom > 0
                else 0.0
            )
            share_diff = recent_share - prior_share
            if prior_share == 0 and recent_share == 0:
                continue
            pct_change = (
                round((share_diff / prior_share) * 100.0, 1)
                if prior_share > 0
                else None
            )
            deltas.append(
                {
                    "skill": skill_name,
                    "prior_avg": round(prior_avg, 2),
                    "recent_avg": round(recent_avg, 2),
                    "change": round(diff, 2),
                    "prior_share_pct": round(prior_share, 2),
                    "recent_share_pct": round(recent_share, 2),
                    "share_change_pp": round(share_diff, 2),
                    "pct_change": pct_change,
                    "total": totals[skill_name],
                }
            )
        rising = sorted(
            [item for item in deltas if item["share_change_pp"] > 0],
            key=lambda item: (item["share_change_pp"], item["recent_share_pct"]),
            reverse=True,
        )[:8]
        declining = sorted(
            [item for item in deltas if item["share_change_pp"] < 0],
            key=lambda item: (item["share_change_pp"], -item["prior_share_pct"]),
        )[:8]

    top_series_skills = [
        name for name, _ in sorted(totals.items(), key=lambda x: x[1], reverse=True)[:5]
    ]
    if skill and skill in by_skill and skill not in top_series_skills:
        top_series_skills = [skill, *top_series_skills[:4]]

    series = [
        {
            "skill": name,
            "points": [
                {
                    "month": m.isoformat(),
                    "count": by_skill[name].get(m, 0),
                    "share_pct": round(_share_pct(name, m), 2),
                }
                for m in months
            ],
        }
        for name in top_series_skills
    ]
    return {
        "rising": rising,
        "declining": declining,
        "series": series,
        "months": [m.isoformat() for m in months],
        "source": "materialized" if use_materialized else "live_query",
    }


def _clean_list_param(values: Optional[Sequence[str]]) -> List[str]:
    if not values:
        return []
    cleaned: List[str] = []
    for raw in values:
        item = raw.strip()
        if item:
            cleaned.append(item)
    return cleaned


def _detect_search_capabilities(cursor) -> Tuple[bool, bool]:
    """Return (has_search_vector_column, has_pg_trgm_extension)."""
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            WHERE c.oid = to_regclass('jobs')
              AND a.attname = 'search_vector'
              AND NOT a.attisdropped
        ),
        EXISTS (
            SELECT 1
            FROM pg_extension
            WHERE extname = 'pg_trgm'
        )
        """
    )
    row = cursor.fetchone()
    if row is None:
        return False, False
    return bool(row[0]), bool(row[1])


def _build_job_search_filters(
    *,
    role_names: List[str],
    has_search_vector: bool,
    has_pg_trgm: bool,
    states: List[str],
    search: str,
    roles: List[str],
    skills: List[str],
    skill_match: Literal["all", "any"],
    salary_min: Optional[float],
    salary_max: Optional[float],
    salary_listed: bool,
    work_arrangements: List[str],
    employment_types: List[str],
    experience_min: Optional[int],
    experience_max: Optional[int],
    educations: List[str],
    languages: List[str],
    sources: List[str],
    freshness: Optional[str],
    status: Optional[str],
    sort: Literal["relevance", "newest", "salary_high"],
) -> Tuple[str, List[Any], str, List[Any], str]:
    """Build parameterized WHERE SQL, relevance SQL, and ORDER BY SQL."""
    clauses: List[str] = []
    filter_params: List[Any] = [role_names]

    if states:
        clauses.append("LOWER(l.state) = ANY(%s)")
        filter_params.append([s.lower() for s in states])

    if roles:
        clauses.append("LOWER(primary_role.name) = ANY(%s)")
        filter_params.append([r.lower() for r in roles])

    if skills:
        lowered_skills = [s.lower() for s in skills]
        if skill_match == "all":
            clauses.append(
                """
                (
                    SELECT COUNT(DISTINCT LOWER(s.name))
                    FROM job_skills js
                    JOIN skills s ON s.skill_id = js.skill_id
                    WHERE js.job_id = j.job_id
                      AND LOWER(s.name) = ANY(%s)
                ) = %s
                """
            )
            filter_params.extend([lowered_skills, len(set(lowered_skills))])
        else:
            clauses.append(
                """
                EXISTS (
                    SELECT 1
                    FROM job_skills js
                    JOIN skills s ON s.skill_id = js.skill_id
                    WHERE js.job_id = j.job_id
                      AND LOWER(s.name) = ANY(%s)
                )
                """
            )
            filter_params.append(lowered_skills)

    if salary_listed:
        clauses.append("(j.salary_min IS NOT NULL OR j.salary_max IS NOT NULL)")

    if salary_min is not None:
        clauses.append(
            "COALESCE(j.salary_max, j.salary_min) / "
            f"{MONTHLY_SALARY_DIVISOR_SQL} >= %s"
        )
        filter_params.append(salary_min)

    if salary_max is not None:
        clauses.append(
            "COALESCE(j.salary_min, j.salary_max) / "
            f"{MONTHLY_SALARY_DIVISOR_SQL} <= %s"
        )
        filter_params.append(salary_max)

    if work_arrangements:
        clauses.append("LOWER(COALESCE(j.work_arrangement, '')) = ANY(%s)")
        filter_params.append([w.lower() for w in work_arrangements])

    if employment_types:
        clauses.append(
            f"""
            EXISTS (
                SELECT 1
                FROM unnest({NORMALIZED_EMPLOYMENT_TYPES_SQL}) AS emp_type
                WHERE LOWER(emp_type) = ANY(%s)
            )
            """
        )
        filter_params.append([t.lower() for t in employment_types])

    if experience_min is not None:
        clauses.append(
            "(j.required_experience_years IS NOT NULL AND j.required_experience_years >= %s)"
        )
        filter_params.append(experience_min)

    if experience_max is not None:
        clauses.append(
            "(j.required_experience_years IS NOT NULL AND j.required_experience_years <= %s)"
        )
        filter_params.append(experience_max)

    if educations:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM job_requirements req
                WHERE req.job_id = j.job_id
                  AND req.requirement_type = 'education'
                  AND LOWER(req.requirement_value) = ANY(%s)
            )
            """
        )
        filter_params.append([e.lower() for e in educations])

    if languages:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM job_requirements req
                WHERE req.job_id = j.job_id
                  AND req.requirement_type = 'language'
                  AND LOWER(req.requirement_value) = ANY(%s)
            )
            """
        )
        filter_params.append([lang.lower() for lang in languages])

    if sources:
        clauses.append("LOWER(COALESCE(j.source, '')) = ANY(%s)")
        filter_params.append([src.lower() for src in sources])

    if freshness is not None:
        clauses.append(f"({FRESHNESS_CATEGORY_SQL}) = %s")
        filter_params.append(freshness)

    if status is not None:
        clauses.append(f"({LISTING_STATUS_SQL}) = %s")
        filter_params.append(status)

    relevance_sql = "0.0::double precision"
    relevance_params: List[Any] = []

    if search:
        search_vec_sql = (
            "j.search_vector"
            if has_search_vector
            else (
                "(setweight(to_tsvector('english', COALESCE(j.title, '')), 'A') || "
                "setweight(to_tsvector('english', COALESCE(j.description, '')), 'B'))"
            )
        )
        search_pattern = f"%{search}%"
        search_ors = [
            f"{search_vec_sql} @@ websearch_to_tsquery('english', %s)",
            "j.title ILIKE %s",
            "COALESCE(c.name, '') ILIKE %s",
        ]
        filter_params.extend([search, search_pattern, search_pattern])
        if has_pg_trgm:
            search_ors.append("similarity(COALESCE(j.title, ''), %s) >= 0.25")
            search_ors.append("similarity(COALESCE(c.name, ''), %s) >= 0.35")
            filter_params.extend([search, search])
        clauses.append("(" + " OR ".join(search_ors) + ")")

        if has_pg_trgm:
            relevance_sql = f"""(
                ts_rank_cd({search_vec_sql}, websearch_to_tsquery('english', %s)) * 2.0
                + CASE WHEN j.title ILIKE %s THEN 0.8 ELSE 0.0 END
                + CASE WHEN COALESCE(c.name, '') ILIKE %s THEN 0.4 ELSE 0.0 END
                + GREATEST(
                    similarity(COALESCE(j.title, ''), %s),
                    similarity(COALESCE(c.name, ''), %s) * 0.6
                )
                + ({FRESHNESS_BOOST_SQL})
            )::double precision"""
            relevance_params = [
                search,
                search_pattern,
                search_pattern,
                search,
                search,
            ]
        else:
            relevance_sql = f"""(
                ts_rank_cd({search_vec_sql}, websearch_to_tsquery('english', %s)) * 2.0
                + CASE WHEN j.title ILIKE %s THEN 0.8 ELSE 0.0 END
                + CASE WHEN COALESCE(c.name, '') ILIKE %s THEN 0.4 ELSE 0.0 END
                + ({FRESHNESS_BOOST_SQL})
            )::double precision"""
            relevance_params = [search, search_pattern, search_pattern]

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    if sort == "salary_high":
        order_by_sql = (
            "ORDER BY COALESCE(j.salary_max, j.salary_min) / "
            f"{MONTHLY_SALARY_DIVISOR_SQL} DESC NULLS LAST, "
            "j.posted_at DESC NULLS LAST, j.job_id DESC"
        )
    elif sort == "newest" or not search:
        order_by_sql = "ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC"
    else:
        order_by_sql = (
            "ORDER BY relevance_score DESC, "
            "j.posted_at DESC NULLS LAST, j.job_id DESC"
        )

    return where_sql, filter_params, relevance_sql, relevance_params, order_by_sql


def load_tech_role_names(cursor) -> List[str]:
    cursor.execute(
        """
        SELECT roles.name
        FROM role_catalog catalog
        JOIN job_roles roles ON roles.role_id = catalog.role_id
        WHERE catalog.is_tech
        ORDER BY catalog.priority
        """
    )
    names = [row[0] for row in cursor.fetchall()]
    if not names:
        raise RuntimeError("The technology role catalog is empty; apply migration 004.")
    return names
