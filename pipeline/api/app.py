from contextlib import asynccontextmanager, contextmanager
import os
import threading
from typing import Any, Dict, Generator, List, Literal, Optional, Sequence, Tuple

from fastapi import FastAPI, HTTPException, Query
from psycopg2 import pool as pg_pool

from database.connection import get_db_connection as _default_get_db_connection

get_db_connection = _default_get_db_connection

_POOL_LOCK = threading.Lock()
_DB_POOL: Optional[pg_pool.ThreadedConnectionPool] = None


def _get_or_create_pool() -> pg_pool.ThreadedConnectionPool:
    global _DB_POOL
    if _DB_POOL is None or _DB_POOL.closed:
        with _POOL_LOCK:
            if _DB_POOL is None or _DB_POOL.closed:
                _DB_POOL = pg_pool.ThreadedConnectionPool(
                    minconn=1,
                    maxconn=int(os.getenv("DB_POOL_MAX", "10")),
                    host=os.getenv("DB_HOST"),
                    port=os.getenv("DB_PORT"),
                    database=os.getenv("DB_NAME"),
                    user=os.getenv("DB_USER"),
                    password=os.getenv("DB_PASSWORD"),
                )
    return _DB_POOL


@contextmanager
def _db_connection() -> Generator[Any, None, None]:
    """Yield a pooled PostgreSQL connection, or a monkeypatched one in tests."""
    if get_db_connection is not _default_get_db_connection:
        conn = get_db_connection()
        try:
            yield conn
        finally:
            conn.close()
        return

    db_pool = _get_or_create_pool()
    conn = db_pool.getconn()
    try:
        yield conn
    finally:
        db_pool.putconn(conn, close=bool(conn.closed))


def close_db_pool() -> None:
    global _DB_POOL
    with _POOL_LOCK:
        if _DB_POOL is not None and not _DB_POOL.closed:
            _DB_POOL.closeall()
        _DB_POOL = None


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    try:
        yield
    finally:
        close_db_pool()


app = FastAPI(title="Cakna API", lifespan=_lifespan)

HEADCOUNT_VISIBILITY_SQL = """
(
    j.source IS DISTINCT FROM 'headcountlabs'
    OR (
        j.posted_at IS NOT NULL
        AND (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
            - j.posted_at::date <= 30
    )
)
"""

TECH_JOBS_CTE = f"""
WITH tech_jobs AS (
    SELECT DISTINCT j.job_id, j.location_id
    FROM jobs j
    JOIN job_role_mapping mapping ON mapping.job_id = j.job_id
    JOIN job_roles roles ON roles.role_id = mapping.role_id
    WHERE mapping.role_type = 'primary'
      AND mapping.confidence = 1.0
      AND roles.name = ANY(%s)
      AND {HEADCOUNT_VISIBILITY_SQL}
)
"""

FRESHNESS_CATEGORY_SQL = """
CASE
    WHEN j.posted_at IS NULL THEN 'unknown'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 3 THEN 'very_fresh'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 7 THEN 'fresh'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 14 THEN 'recent'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 30 THEN 'aging'
    ELSE 'old'
END
"""

FRESHNESS_BOOST_SQL = """
CASE
    WHEN j.posted_at IS NULL THEN 0.0
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 3 THEN 0.15
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 7 THEN 0.10
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 14 THEN 0.05
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date <= 30 THEN 0.02
    ELSE 0.0
END
"""

NORMALIZED_EMPLOYMENT_TYPES_SQL = """
COALESCE(
    ARRAY(
        SELECT DISTINCT NULLIF(BTRIM(raw_type), '')
        FROM regexp_split_to_table(
            translate(COALESCE(j.employment_type, ''), '[]''"', ''),
            ','
        ) AS raw_type
        WHERE NULLIF(BTRIM(raw_type), '') IS NOT NULL
    ),
    ARRAY[]::text[]
)
"""

LISTING_FIELDS = (
    "job_id",
    "title",
    "url",
    "company",
    "state",
    "city",
    "role",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "employment_type",
    "work_arrangement",
    "posted_at",
    "description",
    "skill_names",
    "education_values",
    "education_statuses",
    "required_experience_years",
    "original_description",
    "benefit_names",
    "source",
    "freshness_category",
    "relevance_score",
)


TIME_WINDOW_DAYS: Dict[str, int] = {
    "30d": 30,
    "90d": 90,
    "180d": 180,
    "365d": 365,
}

TimeWindow = Literal["all", "30d", "90d", "180d", "365d"]

SALARY_MIDPOINT_SQL = """
CASE
    WHEN j.salary_min IS NOT NULL AND j.salary_max IS NOT NULL
        THEN (j.salary_min + j.salary_max) / 2.0
    ELSE COALESCE(j.salary_min, j.salary_max)
END
"""

SALARY_OUTLIER_GUARD_SQL = f"""
j.salary_currency IS NOT NULL
AND BTRIM(j.salary_currency) <> ''
AND j.salary_period IS NOT NULL
AND BTRIM(j.salary_period) <> ''
AND (j.salary_min IS NOT NULL OR j.salary_max IS NOT NULL)
AND (
    (LOWER(j.salary_period) IN ('month', 'monthly') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 500 AND 100000)
    OR (LOWER(j.salary_period) IN ('year', 'yearly', 'annual', 'annually') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 6000 AND 1200000)
    OR (LOWER(j.salary_period) IN ('hour', 'hourly') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 5 AND 500)
    OR (LOWER(j.salary_period) IN ('day', 'daily') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 50 AND 5000)
    OR (
        LOWER(j.salary_period) NOT IN (
            'month', 'monthly', 'year', 'yearly', 'annual', 'annually',
            'hour', 'hourly', 'day', 'daily'
        )
        AND ({SALARY_MIDPOINT_SQL}) > 0
    )
)
"""

EXPERIENCE_BUCKET_SQL = """
CASE
    WHEN j.required_experience_years IS NULL THEN 'Not specified'
    WHEN j.required_experience_years <= 1 THEN '0-1 yrs'
    WHEN j.required_experience_years <= 3 THEN '2-3 yrs'
    WHEN j.required_experience_years <= 6 THEN '4-6 yrs'
    ELSE '7+ yrs'
END
"""


def _build_scope_filters(
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
) -> Tuple[List[str], List[Any]]:
    clauses: List[str] = [HEADCOUNT_VISIBILITY_SQL]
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


def _build_tech_jobs_cte(
    role_names: List[str],
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
) -> Tuple[str, List[Any]]:
    scope_clauses, scope_params = _build_scope_filters(source, time_window)
    cte_sql = (
        """
        WITH tech_jobs AS (
            SELECT DISTINCT j.job_id, j.location_id
            FROM jobs j
            JOIN job_role_mapping mapping ON mapping.job_id = j.job_id
            JOIN job_roles roles ON roles.role_id = mapping.role_id
            WHERE mapping.role_type = 'primary'
              AND mapping.confidence = 1.0
              AND roles.name = ANY(%s)
              AND """
        + " AND ".join(scope_clauses)
        + "\n)\n"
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

    if not rows:
        extra_clauses = ["j.posted_at IS NOT NULL"]
        extra_params: List[Any] = []
        if state:
            extra_clauses.append("LOWER(l.state) = LOWER(%s)")
            extra_params.append(state)
        if role:
            extra_clauses.append("LOWER(primary_role.name) = LOWER(%s)")
            extra_params.append(role)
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
            WHERE {' AND '.join(extra_clauses)}
            GROUP BY s.name, date_trunc('month', j.posted_at)::date
            ORDER BY month, s.name
            """,
            [*cte_params, *extra_params],
        )
        rows = cursor.fetchall()

    if not rows:
        return {"rising": [], "declining": [], "series": [], "months": []}

    months = sorted({row[1] for row in rows})
    by_skill: Dict[str, Dict[Any, int]] = {}
    totals: Dict[str, int] = {}
    for skill_name, month, count in rows:
        by_skill.setdefault(skill_name, {})[month] = int(count)
        totals[skill_name] = totals.get(skill_name, 0) + int(count)

    rising: List[Dict[str, Any]] = []
    declining: List[Dict[str, Any]] = []
    if len(months) >= 2:
        midpoint = len(months) // 2
        prior_months = months[:midpoint]
        recent_months = months[midpoint:]
        deltas: List[Dict[str, Any]] = []
        for skill_name, counts in by_skill.items():
            prior_avg = sum(counts.get(m, 0) for m in prior_months) / len(prior_months)
            recent_avg = sum(counts.get(m, 0) for m in recent_months) / len(recent_months)
            diff = recent_avg - prior_avg
            if prior_avg == 0 and recent_avg == 0:
                continue
            pct_change = (
                round((diff / prior_avg) * 100.0, 1)
                if prior_avg > 0
                else None
            )
            deltas.append(
                {
                    "skill": skill_name,
                    "prior_avg": round(prior_avg, 2),
                    "recent_avg": round(recent_avg, 2),
                    "change": round(diff, 2),
                    "pct_change": pct_change,
                    "total": totals[skill_name],
                }
            )
        rising = sorted(
            [item for item in deltas if item["change"] > 0],
            key=lambda item: (item["change"], item["recent_avg"]),
            reverse=True,
        )[:8]
        declining = sorted(
            [item for item in deltas if item["change"] < 0],
            key=lambda item: (item["change"], -item["prior_avg"]),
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
                {"month": m.isoformat(), "count": by_skill[name].get(m, 0)}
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
        clauses.append("COALESCE(j.salary_max, j.salary_min) >= %s")
        filter_params.append(salary_min)

    if salary_max is not None:
        clauses.append("COALESCE(j.salary_min, j.salary_max) <= %s")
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
            "ORDER BY COALESCE(j.salary_max, j.salary_min) DESC NULLS LAST, "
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


@app.get("/health")
def health() -> Dict[str, Any]:
    with _db_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT 1")
    return {"status": "ok", "pid": os.getpid()}


@app.get("/api/dashboard")
def get_dashboard_data(
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
) -> Dict[str, Any]:
    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            scope_clauses, scope_params = _build_scope_filters(source, time_window)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names, source=source, time_window=time_window
            )
            cursor.execute(
                "SELECT COUNT(*) FROM jobs j WHERE " + " AND ".join(scope_clauses),
                scope_params,
            )
            total_result = cursor.fetchone()
            if total_result is None:
                raise RuntimeError("Could not count jobs in the database.")
            total_listings = total_result[0]

            cursor.execute(
                cte_sql + "SELECT COUNT(*) FROM tech_jobs",
                cte_params,
            )
            tech_result = cursor.fetchone()
            if tech_result is None:
                raise RuntimeError("Could not count title-matched tech jobs.")
            tech_jobs = tech_result[0]

            cursor.execute(
                cte_sql
                + """
                SELECT state_geo.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM malaysia_geo_reference state_geo
                LEFT JOIN locations l
                    ON LOWER(l.state) = LOWER(state_geo.name)
                LEFT JOIN tech_jobs ON tech_jobs.location_id = l.location_id
                WHERE state_geo.type = 'STATE'
                  AND state_geo.country = 'Malaysia'
                GROUP BY state_geo.geo_id, state_geo.name
                ORDER BY state_geo.name
                """,
                cte_params,
            )
            state_counts = dict(cursor.fetchall())

            cursor.execute(
                cte_sql
                + """
                SELECT COUNT(*)
                FROM tech_jobs
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM locations l
                    JOIN malaysia_geo_reference state_geo
                        ON LOWER(state_geo.name) = LOWER(l.state)
                       AND state_geo.type = 'STATE'
                       AND state_geo.country = 'Malaysia'
                    WHERE l.location_id = tech_jobs.location_id
                )
                """,
                cte_params,
            )
            unlocated_result = cursor.fetchone()
            if unlocated_result is None:
                raise RuntimeError(
                    "Could not count title-matched jobs without a state."
                )
            unlocated_jobs = unlocated_result[0]

            cursor.execute(
                cte_sql
                + """
                SELECT s.name, COUNT(DISTINCT js.job_id)::integer AS job_count
                FROM tech_jobs
                JOIN job_skills js ON js.job_id = tech_jobs.job_id
                JOIN skills s ON s.skill_id = js.skill_id
                GROUP BY s.skill_id, s.name
                ORDER BY job_count DESC, s.name
                LIMIT 10
                """,
                cte_params,
            )
            top_skills = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT roles.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_role_mapping mapping
                    ON mapping.job_id = tech_jobs.job_id
                   AND mapping.role_type = 'primary'
                JOIN job_roles roles ON roles.role_id = mapping.role_id
                GROUP BY roles.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, roles.name
                """,
                cte_params,
            )
            role_counts = cursor.fetchall()

    return {
        "total_listings": total_listings,
        "tech_jobs": tech_jobs,
        "state_counts": state_counts,
        "unlocated_jobs": unlocated_jobs,
        "top_skills": top_skills,
        "role_counts": role_counts,
        "tech_role_names": role_names,
    }


@app.get("/api/filters")
def get_filter_options() -> Dict[str, Any]:
    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT DISTINCT state_geo.name
                FROM malaysia_geo_reference state_geo
                WHERE state_geo.type = 'STATE'
                  AND state_geo.country = 'Malaysia'
                ORDER BY state_geo.name
                """,
                (role_names,),
            )
            states = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT DISTINCT roles.name
                FROM tech_jobs
                JOIN job_role_mapping mapping
                    ON mapping.job_id = tech_jobs.job_id
                   AND mapping.role_type = 'primary'
                   AND mapping.confidence = 1.0
                JOIN job_roles roles ON roles.role_id = mapping.role_id
                ORDER BY roles.name
                """,
                (role_names,),
            )
            roles = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT s.name
                FROM tech_jobs
                JOIN job_skills js ON js.job_id = tech_jobs.job_id
                JOIN skills s ON s.skill_id = js.skill_id
                GROUP BY s.skill_id, s.name
                ORDER BY COUNT(DISTINCT js.job_id) DESC, s.name
                LIMIT 100
                """,
                (role_names,),
            )
            skills = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT DISTINCT j.work_arrangement
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                WHERE j.work_arrangement IS NOT NULL
                  AND BTRIM(j.work_arrangement) <> ''
                ORDER BY j.work_arrangement
                """,
                (role_names,),
            )
            work_arrangements = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + f"""
                SELECT DISTINCT emp_type
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                CROSS JOIN LATERAL unnest({NORMALIZED_EMPLOYMENT_TYPES_SQL}) AS emp_type
                ORDER BY emp_type
                """,
                (role_names,),
            )
            employment_types = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT DISTINCT req.requirement_value
                FROM tech_jobs
                JOIN job_requirements req ON req.job_id = tech_jobs.job_id
                WHERE req.requirement_type = 'education'
                ORDER BY req.requirement_value
                """,
                (role_names,),
            )
            education_values = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT DISTINCT req.requirement_value
                FROM tech_jobs
                JOIN job_requirements req ON req.job_id = tech_jobs.job_id
                WHERE req.requirement_type = 'language'
                ORDER BY req.requirement_value
                """,
                (role_names,),
            )
            languages = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT DISTINCT j.source
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                WHERE j.source IS NOT NULL
                  AND BTRIM(j.source) <> ''
                ORDER BY j.source
                """,
                (role_names,),
            )
            sources = [row[0] for row in cursor.fetchall()]

    return {
        "states": states,
        "roles": roles,
        "skills": skills,
        "work_arrangements": work_arrangements,
        "employment_types": employment_types,
        "education_values": education_values,
        "languages": languages,
        "sources": sources,
    }


@app.get("/api/jobs")
def get_state_job_listings(
    state: Optional[List[str]] = Query(default=None),
    search: str = "",
    role: Optional[List[str]] = Query(default=None),
    skill: Optional[List[str]] = Query(default=None),
    skill_match: Literal["all", "any"] = "all",
    salary_min: Optional[float] = Query(default=None, ge=0),
    salary_max: Optional[float] = Query(default=None, ge=0),
    salary_listed: bool = False,
    work_arrangement: Optional[List[str]] = Query(default=None),
    employment_type: Optional[List[str]] = Query(default=None),
    experience_min: Optional[int] = Query(default=None, ge=0),
    experience_max: Optional[int] = Query(default=None, ge=0),
    education: Optional[List[str]] = Query(default=None),
    language: Optional[List[str]] = Query(default=None),
    source: Optional[List[str]] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    freshness: Optional[
        Literal["very_fresh", "fresh", "recent", "aging", "old", "unknown"]
    ] = None,
    sort: Literal["relevance", "newest", "salary_high"] = "relevance",
) -> Dict[str, Any]:
    if (
        salary_min is not None
        and salary_max is not None
        and salary_min > salary_max
    ):
        raise HTTPException(
            status_code=422,
            detail="salary_min cannot be greater than salary_max.",
        )
    if (
        experience_min is not None
        and experience_max is not None
        and experience_min > experience_max
    ):
        raise HTTPException(
            status_code=422,
            detail="experience_min cannot be greater than experience_max.",
        )

    states = _clean_list_param(state)
    roles = _clean_list_param(role)
    skills = _clean_list_param(skill)
    work_arrangements = _clean_list_param(work_arrangement)
    employment_types = _clean_list_param(employment_type)
    educations = _clean_list_param(education)
    languages = _clean_list_param(language)
    sources = _clean_list_param(source)
    search = search.strip()
    offset = (page - 1) * page_size
    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            has_search_vector, has_pg_trgm = _detect_search_capabilities(cursor)
            (
                where_sql,
                filter_params,
                relevance_sql,
                relevance_params,
                order_by_sql,
            ) = _build_job_search_filters(
                role_names=role_names,
                has_search_vector=has_search_vector,
                has_pg_trgm=has_pg_trgm,
                states=states,
                search=search,
                roles=roles,
                skills=skills,
                skill_match=skill_match,
                salary_min=salary_min,
                salary_max=salary_max,
                salary_listed=salary_listed,
                work_arrangements=work_arrangements,
                employment_types=employment_types,
                experience_min=experience_min,
                experience_max=experience_max,
                educations=educations,
                languages=languages,
                sources=sources,
                freshness=freshness,
                sort=sort,
            )

            base_joins_sql = """
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
                LEFT JOIN companies c ON c.company_id = j.company_id
                LEFT JOIN job_role_mapping primary_mapping
                    ON primary_mapping.job_id = j.job_id
                   AND primary_mapping.role_type = 'primary'
                   AND primary_mapping.confidence = 1.0
                LEFT JOIN job_roles primary_role
                    ON primary_role.role_id = primary_mapping.role_id
            """

            cursor.execute(
                TECH_JOBS_CTE
                + "SELECT COUNT(DISTINCT j.job_id) "
                + base_joins_sql
                + where_sql,
                filter_params,
            )
            total_result = cursor.fetchone()
            if total_result is None:
                scope_label = ", ".join(states) if states else "Malaysia"
                raise RuntimeError(
                    f"Could not count tech job listings in {scope_label}."
                )
            total = total_result[0]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT
                    j.job_id,
                    j.title,
                    j.url,
                    COALESCE(c.name, 'Company not listed'),
                    l.state,
                    COALESCE(l.city, l.district, l.locality, ''),
                    primary_role.name,
                    j.salary_min,
                    j.salary_max,
                    j.salary_currency,
                    j.salary_period,
                    j.employment_type,
                    j.work_arrangement,
                    j.posted_at,
                    COALESCE(j.description, ''),
                    ARRAY(
                        SELECT s.name
                        FROM job_skills js
                        JOIN skills s ON s.skill_id = js.skill_id
                        WHERE js.job_id = j.job_id
                          AND js.skill_type = 'technical'
                        ORDER BY s.name
                    ),
                    ARRAY(
                        SELECT requirements.requirement_value
                        FROM job_requirements requirements
                        WHERE requirements.job_id = j.job_id
                          AND requirements.requirement_type = 'education'
                        ORDER BY
                            requirements.requirement_value,
                            requirements.requirement_status
                    ),
                    ARRAY(
                        SELECT requirements.requirement_status
                        FROM job_requirements requirements
                        WHERE requirements.job_id = j.job_id
                          AND requirements.requirement_type = 'education'
                        ORDER BY
                            requirements.requirement_value,
                            requirements.requirement_status
                    ),
                    j.required_experience_years,
                    COALESCE(
                        source_jobs.raw_data ->> 'descriptions',
                        j.description,
                        ''
                    ),
                    ARRAY(
                        SELECT b.name
                        FROM job_benefits jb
                        JOIN benefits b ON b.benefit_id = jb.benefit_id
                        WHERE jb.job_id = j.job_id
                        ORDER BY b.name
                    ),
                    j.source,
                """
                + FRESHNESS_CATEGORY_SQL
                + ",\n"
                + relevance_sql
                + " AS relevance_score\n"
                + base_joins_sql
                + """
                LEFT JOIN raw_jobs source_jobs
                    ON source_jobs.raw_job_id = j.raw_job_id
                """
                + where_sql
                + "\n"
                + order_by_sql
                + "\nLIMIT %s OFFSET %s",
                [
                    role_names,
                    *relevance_params,
                    *filter_params[1:],
                    page_size,
                    offset,
                ],
            )
            rows = cursor.fetchall()
            if any(len(row) != len(LISTING_FIELDS) for row in rows):
                raise RuntimeError(
                    "The job-listing query returned an unexpected row shape."
                )
            listings = [dict(zip(LISTING_FIELDS, row)) for row in rows]

    return {"total": total, "listings": listings}


@app.get("/api/statistics")
def get_state_statistics(
    state: Optional[str] = None,
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
    role: Optional[str] = None,
) -> Dict[str, Any]:
    state_filter = """
        WHERE (%s::text IS NULL OR EXISTS (
            SELECT 1
            FROM locations state_location
            WHERE state_location.location_id = tech_jobs.location_id
              AND LOWER(state_location.state) = LOWER(%s::text)
        ))
    """
    role_filter = """
        AND (%s::text IS NULL OR EXISTS (
            SELECT 1
            FROM job_role_mapping rm
            JOIN job_roles rr ON rr.role_id = rm.role_id
            WHERE rm.job_id = tech_jobs.job_id
              AND rm.role_type = 'primary'
              AND rm.confidence = 1.0
              AND LOWER(rr.name) = LOWER(%s::text)
        ))
    """
    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names, source=source, time_window=time_window
            )
            parameters = (*cte_params, state, state)
            cursor.execute(
                cte_sql
                + """
                SELECT roles.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_role_mapping mapping
                    ON mapping.job_id = tech_jobs.job_id
                   AND mapping.role_type = 'primary'
                   AND mapping.confidence = 1.0
                JOIN job_roles roles ON roles.role_id = mapping.role_id
                """
                + state_filter
                + """
                GROUP BY roles.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, roles.name
                LIMIT 8
                """,
                parameters,
            )
            role_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT skills.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_skills ON job_skills.job_id = tech_jobs.job_id
                JOIN skills ON skills.skill_id = job_skills.skill_id
                """
                + state_filter
                + role_filter
                + """
                GROUP BY skills.skill_id, skills.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, skills.name
                LIMIT 10
                """,
                (*cte_params, state, state, role, role),
            )
            skill_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT
                    requirements.requirement_type,
                    requirements.requirement_value,
                    COUNT(DISTINCT tech_jobs.job_id)
                        FILTER (
                            WHERE requirements.requirement_status = 'required'
                        )::integer,
                    COUNT(DISTINCT tech_jobs.job_id)
                        FILTER (
                            WHERE requirements.requirement_status = 'preferred'
                        )::integer,
                    COUNT(DISTINCT tech_jobs.job_id)
                        FILTER (
                            WHERE requirements.requirement_status = 'unclear'
                        )::integer
                FROM tech_jobs
                JOIN job_requirements requirements
                    ON requirements.job_id = tech_jobs.job_id
                """
                + state_filter
                + """
                GROUP BY
                    requirements.requirement_type,
                    requirements.requirement_value
                ORDER BY
                    COUNT(DISTINCT tech_jobs.job_id)
                        FILTER (
                            WHERE requirements.requirement_status = 'required'
                        ) DESC,
                    COUNT(DISTINCT tech_jobs.job_id)
                        FILTER (
                            WHERE requirements.requirement_status = 'preferred'
                        ) DESC,
                    requirements.requirement_value
                LIMIT 12
                """,
                parameters,
            )
            requirement_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT
                    COALESCE(normalized_types.name, 'Not listed'),
                    COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
                LEFT JOIN LATERAL (
                    SELECT DISTINCT NULLIF(BTRIM(raw_type), '') AS name
                    FROM regexp_split_to_table(
                        translate(
                            COALESCE(j.employment_type, ''),
                            '[]''"',
                            ''
                        ),
                        ','
                    ) AS raw_type
                ) normalized_types ON TRUE
                WHERE (
                    %s::text IS NULL
                    OR LOWER(l.state) = LOWER(%s::text)
                )
                GROUP BY COALESCE(normalized_types.name, 'Not listed')
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC,
                         COALESCE(normalized_types.name, 'Not listed')
                """,
                parameters,
            )
            job_type_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT
                    COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown'),
                    COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                """
                + state_filter
                + """
                GROUP BY COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC,
                         COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')
                """,
                parameters,
            )
            work_arrangement_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT b.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_benefits jb ON jb.job_id = tech_jobs.job_id
                JOIN benefits b ON b.benefit_id = jb.benefit_id
                """
                + state_filter
                + """
                GROUP BY b.benefit_id, b.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, b.name
                LIMIT 10
                """,
                parameters,
            )
            benefit_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                , monthly_counts AS (
                    SELECT
                        date_trunc('month', j.posted_at)::date AS month,
                        COUNT(DISTINCT tech_jobs.job_id)::integer AS job_count
                    FROM tech_jobs
                    JOIN jobs j ON j.job_id = tech_jobs.job_id
                    LEFT JOIN locations l
                        ON l.location_id = tech_jobs.location_id
                    WHERE j.posted_at IS NOT NULL
                      AND (
                          %s::text IS NULL
                          OR LOWER(l.state) = LOWER(%s::text)
                      )
                    GROUP BY date_trunc('month', j.posted_at)::date
                ),
                month_bounds AS (
                    SELECT MIN(month) AS first_month, MAX(month) AS last_month
                    FROM monthly_counts
                )
                SELECT
                    generated_month.month_value::date,
                    monthly_counts.job_count
                FROM month_bounds
                CROSS JOIN LATERAL generate_series(
                    month_bounds.first_month,
                    month_bounds.last_month,
                    INTERVAL '1 month'
                ) AS generated_month(month_value)
                LEFT JOIN monthly_counts
                    ON monthly_counts.month = generated_month.month_value::date
                ORDER BY generated_month.month_value
                """,
                parameters,
            )
            posting_trend = [
                (month.isoformat(), count)
                for month, count in cursor.fetchall()
            ]

    return {
        "role_counts": role_counts,
        "skill_counts": skill_counts,
        "requirement_counts": requirement_counts,
        "job_type_counts": job_type_counts,
        "work_arrangement_counts": work_arrangement_counts,
        "benefit_counts": benefit_counts,
        "posting_trend": posting_trend,
    }


@app.get("/api/insights")
def get_market_insights(
    state: Optional[str] = None,
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
    role: Optional[str] = None,
    skill: Optional[str] = None,
    min_samples: int = Query(default=5, ge=1, le=500),
) -> Dict[str, Any]:
    state = state.strip() if state and state.strip() else None
    source = source.strip() if source and source.strip() else None
    role = role.strip() if role and role.strip() else None
    skill = skill.strip() if skill and skill.strip() else None

    state_filter = """
        WHERE (%s::text IS NULL OR EXISTS (
            SELECT 1
            FROM locations state_location
            WHERE state_location.location_id = tech_jobs.location_id
              AND LOWER(state_location.state) = LOWER(%s::text)
        ))
    """
    salary_base_where = f"""
        WHERE ({SALARY_OUTLIER_GUARD_SQL})
          AND (%s::text IS NULL OR LOWER(l.state) = LOWER(%s::text))
          AND (%s::text IS NULL OR LOWER(roles.name) = LOWER(%s::text))
    """

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names, source=source, time_window=time_window
            )
            state_params = (*cte_params, state, state)
            salary_params = (*cte_params, state, state, role, role, min_samples)

            salary_from_sql = """
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
                LEFT JOIN job_role_mapping mapping
                    ON mapping.job_id = tech_jobs.job_id
                   AND mapping.role_type = 'primary'
                   AND mapping.confidence = 1.0
                LEFT JOIN job_roles roles ON roles.role_id = mapping.role_id
            """

            cursor.execute(
                cte_sql
                + f"""
                SELECT
                    roles.name,
                    UPPER(BTRIM(j.salary_currency)) AS currency,
                    LOWER(BTRIM(j.salary_period)) AS period,
                    COUNT(*)::integer AS sample_size,
                    percentile_cont(0.25) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.50) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.75) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL}))
                """
                + salary_from_sql
                + salary_base_where
                + """
                  AND roles.name IS NOT NULL
                GROUP BY roles.name, UPPER(BTRIM(j.salary_currency)), LOWER(BTRIM(j.salary_period))
                HAVING COUNT(*) >= %s
                ORDER BY COUNT(*) DESC, percentile_cont(0.50) WITHIN GROUP (ORDER BY ("""
                + SALARY_MIDPOINT_SQL
                + """)) DESC
                LIMIT 15
                """,
                salary_params,
            )
            salary_by_role = _format_salary_breakdown_rows(cursor.fetchall())

            cursor.execute(
                cte_sql
                + f"""
                SELECT
                    l.state,
                    UPPER(BTRIM(j.salary_currency)) AS currency,
                    LOWER(BTRIM(j.salary_period)) AS period,
                    COUNT(*)::integer AS sample_size,
                    percentile_cont(0.25) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.50) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.75) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL}))
                """
                + salary_from_sql
                + salary_base_where
                + """
                  AND l.state IS NOT NULL
                GROUP BY l.state, UPPER(BTRIM(j.salary_currency)), LOWER(BTRIM(j.salary_period))
                HAVING COUNT(*) >= %s
                ORDER BY COUNT(*) DESC, l.state
                LIMIT 16
                """,
                salary_params,
            )
            salary_by_state = _format_salary_breakdown_rows(cursor.fetchall())

            cursor.execute(
                cte_sql
                + f"""
                SELECT
                    {EXPERIENCE_BUCKET_SQL} AS bucket,
                    UPPER(BTRIM(j.salary_currency)) AS currency,
                    LOWER(BTRIM(j.salary_period)) AS period,
                    COUNT(*)::integer AS sample_size,
                    percentile_cont(0.25) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.50) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.75) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL}))
                """
                + salary_from_sql
                + salary_base_where
                + f"""
                GROUP BY {EXPERIENCE_BUCKET_SQL}, UPPER(BTRIM(j.salary_currency)), LOWER(BTRIM(j.salary_period))
                HAVING COUNT(*) >= %s
                ORDER BY
                    CASE {EXPERIENCE_BUCKET_SQL}
                        WHEN '0-1 yrs' THEN 1
                        WHEN '2-3 yrs' THEN 2
                        WHEN '4-6 yrs' THEN 3
                        WHEN '7+ yrs' THEN 4
                        ELSE 5
                    END,
                    COUNT(*) DESC
                """,
                salary_params,
            )
            salary_by_experience = _format_salary_breakdown_rows(cursor.fetchall())

            cursor.execute(
                cte_sql
                + f"""
                SELECT
                    COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown') AS arrangement,
                    UPPER(BTRIM(j.salary_currency)) AS currency,
                    LOWER(BTRIM(j.salary_period)) AS period,
                    COUNT(*)::integer AS sample_size,
                    percentile_cont(0.25) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.50) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
                    percentile_cont(0.75) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL}))
                """
                + salary_from_sql
                + salary_base_where
                + """
                GROUP BY
                    COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown'),
                    UPPER(BTRIM(j.salary_currency)),
                    LOWER(BTRIM(j.salary_period))
                HAVING COUNT(*) >= %s
                ORDER BY COUNT(*) DESC, arrangement
                """,
                salary_params,
            )
            salary_by_work_arrangement = _format_salary_breakdown_rows(cursor.fetchall())

            # Work arrangement & benefits counts
            cursor.execute(
                cte_sql
                + """
                SELECT
                    COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown'),
                    COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                """
                + state_filter
                + """
                GROUP BY COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC,
                         COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')
                """,
                state_params,
            )
            work_arrangement_counts = cursor.fetchall()

            cursor.execute(
                cte_sql
                + """
                SELECT b.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_benefits jb ON jb.job_id = tech_jobs.job_id
                JOIN benefits b ON b.benefit_id = jb.benefit_id
                """
                + state_filter
                + """
                GROUP BY b.benefit_id, b.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, b.name
                LIMIT 12
                """,
                state_params,
            )
            benefit_counts = cursor.fetchall()

            # Role-conditional top skills
            cursor.execute(
                cte_sql
                + """
                SELECT s.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_skills js ON js.job_id = tech_jobs.job_id
                JOIN skills s ON s.skill_id = js.skill_id
                LEFT JOIN job_role_mapping mapping
                    ON mapping.job_id = tech_jobs.job_id
                   AND mapping.role_type = 'primary'
                   AND mapping.confidence = 1.0
                LEFT JOIN job_roles roles ON roles.role_id = mapping.role_id
                """
                + state_filter
                + """
                  AND (%s::text IS NULL OR LOWER(roles.name) = LOWER(%s::text))
                GROUP BY s.skill_id, s.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, s.name
                LIMIT 12
                """,
                (*cte_params, state, state, role, role),
            )
            top_skills_for_role = cursor.fetchall()

            # Skill co-occurrence
            if skill:
                cursor.execute(
                    cte_sql
                    + """
                    , target_jobs AS (
                        SELECT DISTINCT tech_jobs.job_id
                        FROM tech_jobs
                        JOIN job_skills js ON js.job_id = tech_jobs.job_id
                        JOIN skills s ON s.skill_id = js.skill_id
                        LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
                        LEFT JOIN job_role_mapping mapping
                            ON mapping.job_id = tech_jobs.job_id
                           AND mapping.role_type = 'primary'
                           AND mapping.confidence = 1.0
                        LEFT JOIN job_roles roles ON roles.role_id = mapping.role_id
                        WHERE LOWER(s.name) = LOWER(%s)
                          AND (%s::text IS NULL OR LOWER(l.state) = LOWER(%s::text))
                          AND (%s::text IS NULL OR LOWER(roles.name) = LOWER(%s::text))
                    ),
                    target_total AS (
                        SELECT COUNT(*)::double precision AS n FROM target_jobs
                    )
                    SELECT
                        s.name,
                        COUNT(DISTINCT tj.job_id)::integer AS co_count,
                        CASE
                            WHEN (SELECT n FROM target_total) > 0
                            THEN ROUND(
                                (COUNT(DISTINCT tj.job_id)::double precision
                                 / (SELECT n FROM target_total) * 100.0)::numeric,
                                1
                            )::double precision
                            ELSE 0.0
                        END AS share_pct
                    FROM target_jobs tj
                    JOIN job_skills js ON js.job_id = tj.job_id
                    JOIN skills s ON s.skill_id = js.skill_id
                    WHERE LOWER(s.name) <> LOWER(%s)
                    GROUP BY s.skill_id, s.name
                    ORDER BY co_count DESC, s.name
                    LIMIT 12
                    """,
                    (*cte_params, skill, state, state, role, role, skill),
                )
                skill_cooccurrence = [
                    {
                        "skill": row[0],
                        "count": int(row[1]),
                        "share_pct": float(row[2]),
                    }
                    for row in cursor.fetchall()
                ]
            else:
                cursor.execute(
                    cte_sql
                    + """
                    , scoped_skills AS (
                        SELECT DISTINCT tech_jobs.job_id, s.skill_id, s.name
                        FROM tech_jobs
                        JOIN job_skills js ON js.job_id = tech_jobs.job_id
                        JOIN skills s ON s.skill_id = js.skill_id
                        LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
                        LEFT JOIN job_role_mapping mapping
                            ON mapping.job_id = tech_jobs.job_id
                           AND mapping.role_type = 'primary'
                           AND mapping.confidence = 1.0
                        LEFT JOIN job_roles roles ON roles.role_id = mapping.role_id
                        WHERE (%s::text IS NULL OR LOWER(l.state) = LOWER(%s::text))
                          AND (%s::text IS NULL OR LOWER(roles.name) = LOWER(%s::text))
                    )
                    SELECT a.name, b.name, COUNT(*)::integer AS pair_count
                    FROM scoped_skills a
                    JOIN scoped_skills b
                        ON a.job_id = b.job_id
                       AND a.skill_id < b.skill_id
                    GROUP BY a.name, b.name
                    ORDER BY pair_count DESC, a.name, b.name
                    LIMIT 15
                    """,
                    (*cte_params, state, state, role, role),
                )
                skill_cooccurrence = [
                    {
                        "skill_a": row[0],
                        "skill_b": row[1],
                        "count": int(row[2]),
                    }
                    for row in cursor.fetchall()
                ]

            # Salary premium by skill (primary currency + period in scope)
            cursor.execute(
                cte_sql
                + f"""
                SELECT
                    UPPER(BTRIM(j.salary_currency)) AS currency,
                    LOWER(BTRIM(j.salary_period)) AS period,
                    COUNT(*)::integer AS n
                """
                + salary_from_sql
                + salary_base_where
                + """
                GROUP BY UPPER(BTRIM(j.salary_currency)), LOWER(BTRIM(j.salary_period))
                ORDER BY n DESC
                LIMIT 1
                """,
                (*cte_params, state, state, role, role),
            )
            primary_cp = cursor.fetchone()
            skill_salary_premium: List[Dict[str, Any]] = []
            if primary_cp is not None:
                p_currency, p_period, _ = primary_cp
                cursor.execute(
                    cte_sql
                    + f"""
                    , salaried AS (
                        SELECT
                            tech_jobs.job_id,
                            ({SALARY_MIDPOINT_SQL})::double precision AS midpoint
                        """
                    + salary_from_sql
                    + salary_base_where
                    + """
                          AND UPPER(BTRIM(j.salary_currency)) = %s
                          AND LOWER(BTRIM(j.salary_period)) = %s
                    ),
                    overall AS (
                        SELECT COUNT(*)::integer AS total_n FROM salaried
                    ),
                    skill_stats AS (
                        SELECT
                            s.skill_id,
                            s.name AS skill,
                            COUNT(DISTINCT sa.job_id)::integer AS with_n,
                            percentile_cont(0.50) WITHIN GROUP (ORDER BY sa.midpoint) AS with_median
                        FROM salaried sa
                        JOIN job_skills js ON js.job_id = sa.job_id
                        JOIN skills s ON s.skill_id = js.skill_id
                        GROUP BY s.skill_id, s.name
                        HAVING COUNT(DISTINCT sa.job_id) >= %s
                           AND (SELECT total_n FROM overall) - COUNT(DISTINCT sa.job_id) >= %s
                        ORDER BY with_n DESC
                        LIMIT 25
                    )
                    SELECT
                        ss.skill,
                        ss.with_n,
                        ((SELECT total_n FROM overall) - ss.with_n)::integer AS without_n,
                        ss.with_median,
                        (
                            SELECT percentile_cont(0.50) WITHIN GROUP (ORDER BY sa2.midpoint)
                            FROM salaried sa2
                            WHERE NOT EXISTS (
                                SELECT 1
                                FROM job_skills js2
                                WHERE js2.job_id = sa2.job_id
                                  AND js2.skill_id = ss.skill_id
                            )
                        ) AS without_median
                    FROM skill_stats ss
                    """,
                    (
                        *cte_params,
                        state,
                        state,
                        role,
                        role,
                        p_currency,
                        p_period,
                        min_samples,
                        min_samples,
                    ),
                )
                for (
                    s_name,
                    with_n,
                    without_n,
                    with_med,
                    without_med,
                ) in cursor.fetchall():
                    if without_med is None or with_med is None:
                        continue
                    with_med_f = float(with_med)
                    without_med_f = float(without_med)
                    diff = with_med_f - without_med_f
                    pct = (
                        round((diff / without_med_f) * 100.0, 1)
                        if without_med_f > 0
                        else None
                    )
                    skill_salary_premium.append(
                        {
                            "skill": s_name,
                            "currency": p_currency,
                            "period": p_period,
                            "with_skill_median": round(with_med_f, 2),
                            "without_skill_median": round(without_med_f, 2),
                            "premium_amount": round(diff, 2),
                            "premium_pct": pct,
                            "with_skill_count": int(with_n),
                            "without_skill_count": int(without_n),
                        }
                    )
                skill_salary_premium.sort(
                    key=lambda item: item["premium_amount"], reverse=True
                )

            skill_trends = _compute_skill_trends(
                cursor,
                cte_sql=cte_sql,
                cte_params=cte_params,
                state=state,
                source=source,
                time_window=time_window,
                role=role,
                skill=skill,
            )

    return {
        "scope": {
            "state": state,
            "source": source,
            "time_window": time_window,
            "role": role,
            "skill": skill,
            "min_samples": min_samples,
        },
        "salary_by_role": salary_by_role,
        "salary_by_state": salary_by_state,
        "salary_by_experience": salary_by_experience,
        "salary_by_work_arrangement": salary_by_work_arrangement,
        "work_arrangement_counts": work_arrangement_counts,
        "benefit_counts": benefit_counts,
        "top_skills_for_role": top_skills_for_role,
        "skill_cooccurrence": skill_cooccurrence,
        "skill_salary_premium": skill_salary_premium,
        "skill_trends": skill_trends,
    }


@app.get("/api/match")
def match_jobs_to_skills(
    skill: List[str] = Query(min_length=1),
    state: Optional[List[str]] = Query(default=None),
    role: Optional[List[str]] = Query(default=None),
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
    min_match_pct: float = Query(default=0.0, ge=0.0, le=100.0),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=50),
) -> Dict[str, Any]:
    input_skills = _clean_list_param(skill)
    if not input_skills:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one non-empty skill.",
        )
    # Deduplicate case-insensitively while preserving display order
    seen: set[str] = set()
    unique_skills: List[str] = []
    for item in input_skills:
        low = item.lower()
        if low not in seen:
            seen.add(low)
            unique_skills.append(item)
    lowered_skills = list(seen)

    states = _clean_list_param(state)
    roles = _clean_list_param(role)
    offset = (page - 1) * page_size

    filter_clauses: List[str] = []
    scope_params: List[Any] = []
    if states:
        filter_clauses.append("LOWER(l.state) = ANY(%s)")
        scope_params.append([s.lower() for s in states])
    if roles:
        filter_clauses.append("LOWER(primary_role.name) = ANY(%s)")
        scope_params.append([r.lower() for r in roles])
    scope_where = ("WHERE " + " AND ".join(filter_clauses)) if filter_clauses else ""

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names, source=source, time_window=time_window
            )

            scored_cte = (
                cte_sql
                + f"""
                , scoped_jobs AS (
                    SELECT
                        j.job_id,
                        j.title,
                        j.url,
                        COALESCE(c.name, 'Company not listed') AS company,
                        l.state,
                        COALESCE(l.city, l.district, l.locality, '') AS city,
                        primary_role.name AS role,
                        j.salary_min,
                        j.salary_max,
                        j.salary_currency,
                        j.salary_period,
                        j.work_arrangement,
                        j.employment_type,
                        j.posted_at,
                        j.source,
                        ({FRESHNESS_CATEGORY_SQL}) AS freshness_category
                    FROM tech_jobs
                    JOIN jobs j ON j.job_id = tech_jobs.job_id
                    LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
                    LEFT JOIN companies c ON c.company_id = j.company_id
                    LEFT JOIN job_role_mapping primary_mapping
                        ON primary_mapping.job_id = j.job_id
                       AND primary_mapping.role_type = 'primary'
                       AND primary_mapping.confidence = 1.0
                    LEFT JOIN job_roles primary_role
                        ON primary_role.role_id = primary_mapping.role_id
                    {scope_where}
                ),
                job_skill_lists AS (
                    SELECT
                        sj.*,
                        COALESCE(
                            ARRAY_AGG(DISTINCT s.name ORDER BY s.name)
                                FILTER (WHERE s.name IS NOT NULL),
                            ARRAY[]::text[]
                        ) AS all_skills,
                        COALESCE(
                            ARRAY_AGG(DISTINCT s.name ORDER BY s.name)
                                FILTER (WHERE LOWER(s.name) = ANY(%s)),
                            ARRAY[]::text[]
                        ) AS matched_skills,
                        COALESCE(
                            ARRAY_AGG(DISTINCT s.name ORDER BY s.name)
                                FILTER (WHERE s.name IS NOT NULL AND NOT (LOWER(s.name) = ANY(%s))),
                            ARRAY[]::text[]
                        ) AS missing_skills
                    FROM scoped_jobs sj
                    LEFT JOIN job_skills js ON js.job_id = sj.job_id
                    LEFT JOIN skills s ON s.skill_id = js.skill_id
                    GROUP BY
                        sj.job_id, sj.title, sj.url, sj.company, sj.state,
                        sj.city, sj.role, sj.salary_min, sj.salary_max,
                        sj.salary_currency, sj.salary_period,
                        sj.work_arrangement, sj.employment_type, sj.posted_at,
                        sj.source, sj.freshness_category
                ),
                scored AS (
                    SELECT
                        *,
                        cardinality(matched_skills)::integer AS matched_count,
                        cardinality(all_skills)::integer AS total_job_skills,
                        CASE
                            WHEN cardinality(all_skills) > 0
                            THEN ROUND(
                                (cardinality(matched_skills)::numeric
                                 / cardinality(all_skills)::numeric) * 100.0,
                                1
                            )::double precision
                            ELSE 0.0
                        END AS match_pct
                    FROM job_skill_lists
                    WHERE cardinality(all_skills) > 0
                )
                """
            )
            base_params = [*cte_params, *scope_params, lowered_skills, lowered_skills]

            cursor.execute(
                scored_cte + "SELECT COUNT(*) FROM scored WHERE match_pct >= %s",
                [*base_params, min_match_pct],
            )
            total_row = cursor.fetchone()
            total = int(total_row[0]) if total_row else 0

            cursor.execute(
                scored_cte
                + """
                SELECT
                    job_id, title, url, company, state, city, role,
                    salary_min, salary_max, salary_currency, salary_period,
                    work_arrangement, employment_type, posted_at, source,
                    freshness_category, matched_skills, missing_skills,
                    matched_count, total_job_skills, match_pct
                FROM scored
                WHERE match_pct >= %s
                ORDER BY match_pct DESC, matched_count DESC,
                         posted_at DESC NULLS LAST, job_id DESC
                LIMIT %s OFFSET %s
                """,
                [*base_params, min_match_pct, page_size, offset],
            )
            match_fields = (
                "job_id", "title", "url", "company", "state", "city", "role",
                "salary_min", "salary_max", "salary_currency", "salary_period",
                "work_arrangement", "employment_type", "posted_at", "source",
                "freshness_category", "matched_skills", "missing_skills",
                "matched_count", "total_job_skills", "match_pct",
            )
            matches = [dict(zip(match_fields, row)) for row in cursor.fetchall()]

            cursor.execute(
                scored_cte
                + """
                , gap_base AS (
                    SELECT COUNT(*)::double precision AS scoped_n FROM scored
                )
                SELECT
                    gap.skill_name,
                    COUNT(*)::integer AS missing_in_jobs,
                    CASE
                        WHEN (SELECT scoped_n FROM gap_base) > 0
                        THEN ROUND(
                            (COUNT(*)::double precision
                             / (SELECT scoped_n FROM gap_base) * 100.0)::numeric,
                            1
                        )::double precision
                        ELSE 0.0
                    END AS share_pct
                FROM scored
                CROSS JOIN LATERAL unnest(missing_skills) AS gap(skill_name)
                GROUP BY gap.skill_name
                ORDER BY missing_in_jobs DESC, gap.skill_name
                LIMIT 10
                """,
                base_params,
            )
            top_missing_skills = [
                {
                    "skill": row[0],
                    "missing_in_jobs": int(row[1]),
                    "share_pct": float(row[2]),
                }
                for row in cursor.fetchall()
            ]

    return {
        "total": total,
        "input_skills": unique_skills,
        "top_missing_skills": top_missing_skills,
        "matches": matches,
    }
