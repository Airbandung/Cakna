import os
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from fastapi import FastAPI, HTTPException, Query

from database.connection import get_db_connection


app = FastAPI(title="Cakna API")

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
    conn = get_db_connection()
    conn.close()
    return {"status": "ok", "pid": os.getpid()}


@app.get("/api/dashboard")
def get_dashboard_data() -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cursor.execute(
                "SELECT COUNT(*) FROM jobs j WHERE " + HEADCOUNT_VISIBILITY_SQL
            )
            total_result = cursor.fetchone()
            if total_result is None:
                raise RuntimeError("Could not count jobs in the database.")
            total_listings = total_result[0]

            cursor.execute(
                TECH_JOBS_CTE + "SELECT COUNT(*) FROM tech_jobs",
                (role_names,),
            )
            tech_result = cursor.fetchone()
            if tech_result is None:
                raise RuntimeError("Could not count title-matched tech jobs.")
            tech_jobs = tech_result[0]

            cursor.execute(
                TECH_JOBS_CTE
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
                (role_names,),
            )
            state_counts = dict(cursor.fetchall())

            cursor.execute(
                TECH_JOBS_CTE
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
                (role_names,),
            )
            unlocated_result = cursor.fetchone()
            if unlocated_result is None:
                raise RuntimeError(
                    "Could not count title-matched jobs without a state."
                )
            unlocated_jobs = unlocated_result[0]

            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT s.name, COUNT(DISTINCT js.job_id)::integer AS job_count
                FROM tech_jobs
                JOIN job_skills js ON js.job_id = tech_jobs.job_id
                JOIN skills s ON s.skill_id = js.skill_id
                GROUP BY s.skill_id, s.name
                ORDER BY job_count DESC, s.name
                LIMIT 10
                """,
                (role_names,),
            )
            top_skills = cursor.fetchall()

            cursor.execute(
                TECH_JOBS_CTE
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
                (role_names,),
            )
            role_counts = cursor.fetchall()
    finally:
        conn.close()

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
    conn = get_db_connection()
    try:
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
    finally:
        conn.close()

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
    conn = get_db_connection()
    try:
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
    finally:
        conn.close()

    return {"total": total, "listings": listings}


@app.get("/api/statistics")
def get_state_statistics(state: Optional[str] = None) -> Dict[str, Any]:
    state_filter = """
        WHERE (%s::text IS NULL OR EXISTS (
            SELECT 1
            FROM locations state_location
            WHERE state_location.location_id = tech_jobs.location_id
              AND LOWER(state_location.state) = LOWER(%s::text)
        ))
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            parameters = (role_names, state, state)
            cursor.execute(
                TECH_JOBS_CTE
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
                TECH_JOBS_CTE
                + """
                SELECT skills.name, COUNT(DISTINCT tech_jobs.job_id)::integer
                FROM tech_jobs
                JOIN job_skills ON job_skills.job_id = tech_jobs.job_id
                JOIN skills ON skills.skill_id = job_skills.skill_id
                """
                + state_filter
                + """
                GROUP BY skills.skill_id, skills.name
                ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, skills.name
                LIMIT 10
                """,
                parameters,
            )
            skill_counts = cursor.fetchall()

            cursor.execute(
                TECH_JOBS_CTE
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
                TECH_JOBS_CTE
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
                (role_names, state, state),
            )
            job_type_counts = cursor.fetchall()

            cursor.execute(
                TECH_JOBS_CTE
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
                (role_names, state, state),
            )
            posting_trend = [
                (month.isoformat(), count)
                for month, count in cursor.fetchall()
            ]
    finally:
        conn.close()

    return {
        "role_counts": role_counts,
        "skill_counts": skill_counts,
        "requirement_counts": requirement_counts,
        "job_type_counts": job_type_counts,
        "posting_trend": posting_trend,
    }
