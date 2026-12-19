import os
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import FastAPI, Query

from database.connection import get_db_connection


app = FastAPI(title="Malaysia Tech Jobs API")

TECH_JOBS_CTE = """
WITH tech_jobs AS (
    SELECT DISTINCT j.job_id, j.location_id
    FROM jobs j
    JOIN job_role_mapping mapping ON mapping.job_id = j.job_id
    JOIN job_roles roles ON roles.role_id = mapping.role_id
    WHERE mapping.role_type = 'primary'
      AND mapping.confidence = 1.0
      AND roles.name = ANY(%s)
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

EXPIRY_STATUS_SQL = """
CASE
    WHEN j.is_active IS FALSE THEN 'confirmed_expired'
    WHEN j.expired_at IS NOT NULL
         AND j.expired_at <= (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')
        THEN 'confirmed_expired'
    WHEN j.is_active IS TRUE THEN 'active'
    WHEN j.posted_at IS NULL THEN 'unknown'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - j.posted_at::date > 30 THEN 'likely_expired'
    ELSE 'unknown'
END
"""

LISTING_FILTER_SQL = f"""
    WHERE LOWER(l.state) = LOWER(%s)
      AND (
          %s = ''
          OR j.title ILIKE %s
          OR COALESCE(c.name, '') ILIKE %s
      )
      AND (%s::text IS NULL OR ({FRESHNESS_CATEGORY_SQL}) = %s)
      AND (%s::text IS NULL OR ({EXPIRY_STATUS_SQL}) = %s)
"""

LISTING_FIELDS = (
    "job_id",
    "title",
    "url",
    "company",
    "city",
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
    "expiry_status",
)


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
            cursor.execute("SELECT COUNT(*) FROM jobs")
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


@app.get("/api/jobs")
def get_state_job_listings(
    state: str = Query(min_length=1),
    search: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    freshness: Optional[
        Literal["very_fresh", "fresh", "recent", "aging", "old", "unknown"]
    ] = None,
    expiry: Optional[
        Literal["active", "confirmed_expired", "likely_expired", "unknown"]
    ] = None,
) -> Dict[str, Any]:
    search = search.strip()
    search_pattern = f"%{search}%"
    offset = (page - 1) * page_size
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cursor.execute(
                TECH_JOBS_CTE
                + """
                SELECT COUNT(DISTINCT j.job_id)
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                JOIN locations l ON l.location_id = tech_jobs.location_id
                LEFT JOIN companies c ON c.company_id = j.company_id
                """
                + LISTING_FILTER_SQL,
                (
                    role_names, state, search, search_pattern, search_pattern,
                    freshness, freshness, expiry, expiry,
                ),
            )
            total_result = cursor.fetchone()
            if total_result is None:
                raise RuntimeError(
                    f"Could not count tech job listings in {state}."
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
                    COALESCE(l.city, l.district, l.locality, ''),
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
                + ",\n                    "
                + EXPIRY_STATUS_SQL
                + """
                FROM tech_jobs
                JOIN jobs j ON j.job_id = tech_jobs.job_id
                JOIN locations l ON l.location_id = tech_jobs.location_id
                LEFT JOIN companies c ON c.company_id = j.company_id
                LEFT JOIN raw_jobs source_jobs
                    ON source_jobs.raw_job_id = j.raw_job_id
                """
                + LISTING_FILTER_SQL
                + """
                ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC
                LIMIT %s OFFSET %s
                """,
                (
                    role_names,
                    state,
                    search,
                    search_pattern,
                    search_pattern,
                    freshness,
                    freshness,
                    expiry,
                    expiry,
                    page_size,
                    offset,
                ),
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
