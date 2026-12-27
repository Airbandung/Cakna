"""Parameterized SQL fragments shared by Cakna API query modules."""

from typing import Dict, Literal


DEDUP_URL_KEY_SQL = """
CASE
    WHEN j.url IS NOT NULL AND BTRIM(j.url) <> ''
        THEN 'url:' || LOWER(BTRIM(j.url))
    ELSE 'id:' || CAST(j.job_id AS TEXT)
END
"""

TECH_JOBS_CTE = f"""
WITH ranked_tech_jobs AS (
    SELECT
        j.job_id,
        j.location_id,
        ROW_NUMBER() OVER (
            PARTITION BY {DEDUP_URL_KEY_SQL}
            ORDER BY j.posted_at DESC NULLS LAST, j.job_id DESC
        ) AS row_num
    FROM jobs j
    JOIN job_role_mapping mapping ON mapping.job_id = j.job_id
    JOIN job_roles roles ON roles.role_id = mapping.role_id
    WHERE mapping.role_type = 'primary'
      AND mapping.confidence = 1.0
      AND roles.name = ANY(%s)
),
tech_jobs AS (
    SELECT job_id, location_id
    FROM ranked_tech_jobs
    WHERE row_num = 1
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


