"""Parameterized SQL fragments shared by Cakna API query modules."""

import os
from typing import Dict, Literal


DEDUP_URL_KEY_SQL = """
CASE
    WHEN j.url IS NOT NULL AND BTRIM(j.url) <> ''
        THEN 'url:' || LOWER(BTRIM(j.url))
    ELSE 'id:' || CAST(j.job_id AS TEXT)
END
"""

DEDUP_JOB_KEY_SQL = """
CASE
    WHEN j.title IS NOT NULL
         AND BTRIM(j.title) <> ''
         AND j.company_id IS NOT NULL
         AND j.location_id IS NOT NULL
        THEN 'job:' || LOWER(BTRIM(j.title))
             || '|' || CAST(j.company_id AS TEXT)
             || '|' || CAST(j.location_id AS TEXT)
    ELSE 'id:' || CAST(j.job_id AS TEXT)
END
"""

# The Kaggle dataset is a fixed snapshot, so its listings can never be rechecked.
LISTING_STATUS_SQL = """
CASE
    WHEN LOWER(j.source) = 'jobstreet_kaggle' THEN 'archived'
    WHEN j.is_active IS FALSE
         OR j.expired_at <= CAST(CURRENT_TIMESTAMP AS timestamp) THEN 'closed'
    ELSE 'open'
END
"""

# Every tech job, duplicates included: which duplicate the API shows depends on the
# request's filters, so enrichment must cover them all.
ALL_TECH_JOBS_CTE = """
WITH tech_jobs AS (
    SELECT mapping.job_id
    FROM job_role_mapping mapping
    JOIN job_roles roles ON roles.role_id = mapping.role_id
    WHERE mapping.role_type = 'primary'
      AND mapping.confidence = 1.0
      AND roles.name = ANY(%s)
)
"""

# Only sources licensed for public display. The Kaggle archive was scraped from
# JobStreet, so it is served only in a private demo started with DEMO_ARCHIVE=1.
PUBLIC_SOURCE_SQL = (
    "j.source IN ('headcountlabs', 'jobstreet_kaggle')"
    if os.getenv("DEMO_ARCHIVE") == "1"
    else "j.source = 'headcountlabs'"
)

# posted_at holds UTC without a time zone, so convert it before reading its date.
POSTED_AT_SQL = "(j.posted_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kuala_Lumpur')"

FRESHNESS_CATEGORY_SQL = f"""
CASE
    WHEN j.posted_at IS NULL THEN 'unknown'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 3 THEN 'very_fresh'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 7 THEN 'fresh'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 14 THEN 'recent'
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 30 THEN 'aging'
    ELSE 'old'
END
"""

# Headcount's latest completed check of a posting it still lists (ISO UTC text).
LAST_CONFIRMED_AT_SQL = """
(
    SELECT MAX(posting ->> 'last_completed_fetch_at')
    FROM jsonb_path_query(
        j.metadata, '$.headcount_payload.postings[*]'
    ) AS posting
    WHERE posting ->> 'posting_status' = 'listed'
)
"""

FRESHNESS_BOOST_SQL = f"""
CASE
    WHEN j.posted_at IS NULL THEN 0.0
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 3 THEN 0.15
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 7 THEN 0.10
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 14 THEN 0.05
    WHEN (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
         - {POSTED_AT_SQL}::date <= 30 THEN 0.02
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
    "skill_names",
    "education_values",
    "education_statuses",
    "language_values",
    "language_statuses",
    "required_experience_years",
    "benefit_names",
    "source",
    "freshness_category",
    "listing_status",
    "last_confirmed_at",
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

# Malaysian ads quote monthly pay, so ringgit amounts in this range with no period
# count as monthly.
SALARY_PERIOD_SQL = f"""
CASE
    WHEN COALESCE(BTRIM(j.salary_period), '') = ''
         AND UPPER(BTRIM(j.salary_currency)) = 'MYR'
         AND ({SALARY_MIDPOINT_SQL}) BETWEEN 1500 AND 30000
        THEN 'month'
    ELSE LOWER(BTRIM(j.salary_period))
END
"""

SALARY_OUTLIER_GUARD_SQL = f"""
j.salary_currency IS NOT NULL
AND BTRIM(j.salary_currency) <> ''
AND ({SALARY_PERIOD_SQL}) <> ''
AND (j.salary_min IS NOT NULL OR j.salary_max IS NOT NULL)
AND (
    (({SALARY_PERIOD_SQL}) IN ('month', 'monthly') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 500 AND 100000)
    OR (({SALARY_PERIOD_SQL}) IN ('year', 'yearly', 'annual', 'annually') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 6000 AND 1200000)
    OR (({SALARY_PERIOD_SQL}) IN ('hour', 'hourly') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 5 AND 500)
    OR (({SALARY_PERIOD_SQL}) IN ('day', 'daily') AND ({SALARY_MIDPOINT_SQL}) BETWEEN 50 AND 5000)
    OR (
        ({SALARY_PERIOD_SQL}) NOT IN (
            'month', 'monthly', 'year', 'yearly', 'annual', 'annually',
            'hour', 'hourly', 'day', 'daily'
        )
        AND ({SALARY_MIDPOINT_SQL}) > 0
    )
)
"""

# shortcut: only yearly pay is converted; hourly, daily and unlabelled pay count as
# monthly, convert them when more than a few listings use them.
MONTHLY_SALARY_DIVISOR_SQL = "(CASE WHEN j.salary_period = 'year' THEN 12 ELSE 1 END)"

EXPERIENCE_BUCKET_SQL = """
CASE
    WHEN j.required_experience_years IS NULL THEN 'Not specified'
    WHEN j.required_experience_years <= 1 THEN '0-1 yrs'
    WHEN j.required_experience_years <= 3 THEN '2-3 yrs'
    WHEN j.required_experience_years <= 6 THEN '4-6 yrs'
    ELSE '7+ yrs'
END
"""


