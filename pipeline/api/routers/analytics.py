"""Statistics and market-insights routes."""

from collections import Counter
from statistics import median as _median
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Query
from psycopg2.extensions import cursor as Cursor

from api.dependencies import _runtime_services
from api.sql import (
    EXPERIENCE_BUCKET_SQL, POSTED_AT_SQL, SALARY_MIDPOINT_SQL,
    SALARY_OUTLIER_GUARD_SQL, SALARY_PERIOD_SQL, TimeWindow,
)
from api.query_helpers import (
    _build_tech_jobs_cte,
    _compute_skill_trends, _format_salary_breakdown_rows,
)
from api.schemas import (
    InsightsResponse,
    StatisticsResponse,
)

router = APIRouter()

# Medians from fewer jobs swing with one or two salaries.
MIN_SALARY_SAMPLES = 20
# One employer's pay scale is not a market rate.
MIN_SALARY_EMPLOYERS = 5


SALARY_FROM_SQL = """
    FROM tech_jobs
    JOIN jobs j ON j.job_id = tech_jobs.job_id
    LEFT JOIN locations l ON l.location_id = tech_jobs.location_id
    LEFT JOIN job_role_mapping mapping
        ON mapping.job_id = tech_jobs.job_id
       AND mapping.role_type = 'primary'
       AND mapping.confidence = 1.0
    LEFT JOIN job_roles roles ON roles.role_id = mapping.role_id
"""
SALARY_WHERE_SQL = f"""
    WHERE ({SALARY_OUTLIER_GUARD_SQL})
      AND (%s::text IS NULL OR LOWER(l.state) = LOWER(%s::text))
      AND (%s::text IS NULL OR LOWER(roles.name) = LOWER(%s::text))
"""


STATE_FILTER_SQL = """
    WHERE (%s::text IS NULL OR EXISTS (
        SELECT 1
        FROM locations state_location
        WHERE state_location.location_id = tech_jobs.location_id
          AND LOWER(state_location.state) = LOWER(%s::text)
    ))
"""


def _enough_employers(company_ids: List[Optional[int]]) -> bool:
    """Whether a salary group has enough employers, none with over half its jobs."""
    jobs = Counter(company_id for company_id in company_ids if company_id is not None)
    return (
        len(jobs) >= MIN_SALARY_EMPLOYERS
        and max(jobs.values()) * 2 <= len(company_ids)
    )


def _salary_breakdown(
    cursor: Cursor,
    cte_sql: str,
    params: Tuple[Any, ...],
    *,
    label_sql: str,
    order_by: str,
    extra_where: str = "",
) -> List[Dict[str, Any]]:
    """Salary percentiles per label, currency and pay period."""
    cursor.execute(
        cte_sql
        + f"""
        SELECT
            {label_sql} AS label,
            UPPER(BTRIM(j.salary_currency)) AS currency,
            ({SALARY_PERIOD_SQL}) AS period,
            COUNT(*)::integer AS sample_size,
            percentile_cont(0.25) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
            percentile_cont(0.50) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
            percentile_cont(0.75) WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})),
            ARRAY_AGG(j.company_id)
        {SALARY_FROM_SQL}
        {SALARY_WHERE_SQL}
          {extra_where}
        GROUP BY
            {label_sql},
            UPPER(BTRIM(j.salary_currency)),
            ({SALARY_PERIOD_SQL})
        HAVING COUNT(*) >= %s
        ORDER BY {order_by}
        """,
        params,
    )
    return _format_salary_breakdown_rows(
        [row for row in cursor.fetchall() if _enough_employers(row[7])]
    )


# Return role, skill, requirement and posting counts, for one state or all.
@router.get("/api/statistics", response_model=StatisticsResponse)
def get_state_statistics(
    state: Optional[str] = None,
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
    role: Optional[str] = None,
) -> Dict[str, Any]:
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
    _db_connection, load_tech_role_names = _runtime_services()

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names,
                source=source,
                time_window=time_window,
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
                + STATE_FILTER_SQL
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
                + STATE_FILTER_SQL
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
                + STATE_FILTER_SQL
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
                + STATE_FILTER_SQL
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
                + STATE_FILTER_SQL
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
                + f"""
                , monthly_counts AS (
                    SELECT
                        date_trunc('month', {POSTED_AT_SQL})::date AS month,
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
                    GROUP BY date_trunc('month', {POSTED_AT_SQL})::date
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


def _work_arrangement_counts(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
) -> List[Tuple[str, int]]:
    """Count remote, hybrid and on-site jobs."""
    cursor.execute(
        cte_sql
        + """
        SELECT
            COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown'),
            COUNT(DISTINCT tech_jobs.job_id)::integer
        FROM tech_jobs
        JOIN jobs j ON j.job_id = tech_jobs.job_id
        """
        + STATE_FILTER_SQL
        + """
        GROUP BY COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')
        ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC,
                 COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')
        """,
        (*cte_params, state, state),
    )
    return cursor.fetchall()


def _benefit_counts(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
) -> List[Tuple[str, int]]:
    """Count jobs for the 12 most common benefits."""
    cursor.execute(
        cte_sql
        + """
        SELECT b.name, COUNT(DISTINCT tech_jobs.job_id)::integer
        FROM tech_jobs
        JOIN job_benefits jb ON jb.job_id = tech_jobs.job_id
        JOIN benefits b ON b.benefit_id = jb.benefit_id
        """
        + STATE_FILTER_SQL
        + """
        GROUP BY b.benefit_id, b.name
        ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, b.name
        LIMIT 12
        """,
        (*cte_params, state, state),
    )
    return cursor.fetchall()


def _top_skills(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
    role: Optional[str],
) -> List[Tuple[str, int]]:
    """Count jobs for the 12 most common skills, for one role or all."""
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
        + STATE_FILTER_SQL
        + """
          AND (%s::text IS NULL OR LOWER(roles.name) = LOWER(%s::text))
        GROUP BY s.skill_id, s.name
        ORDER BY COUNT(DISTINCT tech_jobs.job_id) DESC, s.name
        LIMIT 12
        """,
        (*cte_params, state, state, role, role),
    )
    return cursor.fetchall()


def _skills_seen_with(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
    role: Optional[str],
    skill: str,
) -> List[Dict[str, Any]]:
    """Find the skills most often asked for together with this one."""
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
    return [
        {
            "skill": row[0],
            "count": int(row[1]),
            "share_pct": float(row[2]),
        }
        for row in cursor.fetchall()
    ]


def _common_skill_pairs(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
    role: Optional[str],
) -> List[Dict[str, Any]]:
    """Find the pairs of skills most often asked for together."""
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
        ),
        top_pair_skills AS (
            SELECT skill_id
            FROM scoped_skills
            GROUP BY skill_id
            ORDER BY COUNT(*) DESC
            LIMIT 25
        ),
        filtered_skills AS (
            SELECT ss.job_id, ss.skill_id, ss.name
            FROM scoped_skills ss
            JOIN top_pair_skills tp ON tp.skill_id = ss.skill_id
        )
        SELECT a.name, b.name, COUNT(*)::integer AS pair_count
        FROM filtered_skills a
        JOIN filtered_skills b
            ON a.job_id = b.job_id
           AND a.skill_id < b.skill_id
        GROUP BY a.name, b.name
        ORDER BY pair_count DESC, a.name, b.name
        LIMIT 15
        """,
        (*cte_params, state, state, role, role),
    )
    return [
        {
            "skill_a": row[0],
            "skill_b": row[1],
            "count": int(row[2]),
        }
        for row in cursor.fetchall()
    ]


def _compare_salaries(
    skill: str,
    with_skill: List[float],
    without_skill: List[float],
) -> Dict[str, Any]:
    """Compare the middle salary of jobs with and without a skill."""
    with_median = float(_median(with_skill))
    without_median = float(_median(without_skill))
    difference = with_median - without_median
    return {
        "skill": skill,
        "with_skill_median": round(with_median, 2),
        "without_skill_median": round(without_median, 2),
        "premium_amount": round(difference, 2),
        "premium_pct": (
            round((difference / without_median) * 100.0, 1)
            if without_median > 0
            else None
        ),
        "with_skill_count": len(with_skill),
        "without_skill_count": len(without_skill),
    }


def _skill_salary_premium(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
    role: Optional[str],
    min_samples: int,
) -> List[Dict[str, Any]]:
    """Show how pay differs between jobs with and without each skill."""
    # Only compare the most common currency and pay period, so amounts match.
    cursor.execute(
        cte_sql
        + f"""
        SELECT
            UPPER(BTRIM(j.salary_currency)) AS currency,
            ({SALARY_PERIOD_SQL}) AS period,
            COUNT(*)::integer AS n
        """
        + SALARY_FROM_SQL
        + SALARY_WHERE_SQL
        + f"""
        GROUP BY UPPER(BTRIM(j.salary_currency)), ({SALARY_PERIOD_SQL})
        ORDER BY n DESC
        LIMIT 1
        """,
        (*cte_params, state, state, role, role),
    )
    most_common = cursor.fetchone()
    if most_common is None:
        return []
    currency, period, _ = most_common

    cursor.execute(
        cte_sql
        + f"""
        SELECT
            tech_jobs.job_id,
            ({SALARY_MIDPOINT_SQL})::double precision AS midpoint,
            j.company_id
        """
        + SALARY_FROM_SQL
        + SALARY_WHERE_SQL
        + f"""
          AND UPPER(BTRIM(j.salary_currency)) = %s
          AND ({SALARY_PERIOD_SQL}) = %s
        """,
        (*cte_params, state, state, role, role, currency, period),
    )
    salary_rows = cursor.fetchall()
    job_midpoints: Dict[Any, float] = {row[0]: float(row[1]) for row in salary_rows}
    job_employers = {row[0]: row[2] for row in salary_rows}
    if not job_midpoints:
        return []

    cursor.execute(
        """
        SELECT js.job_id, s.name
        FROM job_skills js
        JOIN skills s ON s.skill_id = js.skill_id
        WHERE js.job_id = ANY(%s)
        """,
        (list(job_midpoints.keys()),),
    )
    skill_jobs: Dict[str, set[Any]] = {}
    for job_id, s_name in cursor.fetchall():
        skill_jobs.setdefault(s_name, set()).add(job_id)

    total_salaried = len(job_midpoints)
    eligible = [
        (s_name, jids)
        for s_name, jids in skill_jobs.items()
        if len(jids) >= min_samples
        and (total_salaried - len(jids)) >= min_samples
        and _enough_employers([job_employers[jid] for jid in jids])
        and _enough_employers(
            [job_employers[jid] for jid in job_midpoints.keys() - jids]
        )
    ]
    eligible.sort(key=lambda pair: len(pair[1]), reverse=True)

    premiums = [
        {
            **_compare_salaries(
                s_name,
                [job_midpoints[jid] for jid in jids],
                [val for jid, val in job_midpoints.items() if jid not in jids],
            ),
            "currency": currency,
            "period": period,
        }
        for s_name, jids in eligible[:25]
    ]
    return sorted(premiums, key=lambda item: item["premium_amount"], reverse=True)


def _salary_tables(
    cursor: Cursor,
    cte_sql: str,
    cte_params: List[Any],
    state: Optional[str],
    role: Optional[str],
    min_samples: int,
) -> Dict[str, List[Dict[str, Any]]]:
    """Show pay by role, state, experience and work arrangement."""
    salary_params = (*cte_params, state, state, role, role, min_samples)
    return {
        "salary_by_role": _salary_breakdown(
            cursor,
            cte_sql,
            salary_params,
            label_sql="roles.name",
            extra_where="AND roles.name IS NOT NULL",
            order_by=(
                "COUNT(*) DESC, percentile_cont(0.50) "
                f"WITHIN GROUP (ORDER BY ({SALARY_MIDPOINT_SQL})) DESC LIMIT 15"
            ),
        ),
        "salary_by_state": _salary_breakdown(
            cursor,
            cte_sql,
            salary_params,
            label_sql="l.state",
            extra_where="AND l.state IS NOT NULL",
            order_by="COUNT(*) DESC, label LIMIT 16",
        ),
        "salary_by_experience": _salary_breakdown(
            cursor,
            cte_sql,
            salary_params,
            label_sql=EXPERIENCE_BUCKET_SQL,
            order_by=f"""
                CASE {EXPERIENCE_BUCKET_SQL}
                    WHEN '0-1 yrs' THEN 1
                    WHEN '2-3 yrs' THEN 2
                    WHEN '4-6 yrs' THEN 3
                    WHEN '7+ yrs' THEN 4
                    ELSE 5
                END,
                COUNT(*) DESC
            """,
        ),
        "salary_by_work_arrangement": _salary_breakdown(
            cursor,
            cte_sql,
            salary_params,
            label_sql="COALESCE(NULLIF(BTRIM(j.work_arrangement), ''), 'Unknown')",
            order_by="COUNT(*) DESC, label",
        ),
    }


# Return salary figures, skill trends, work arrangements and benefits.
@router.get("/api/insights", response_model=InsightsResponse)
def get_market_insights(
    state: Optional[str] = None,
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
    role: Optional[str] = None,
    skill: Optional[str] = None,
    min_samples: int = Query(default=20, ge=1, le=500),
) -> Dict[str, Any]:
    min_samples = max(min_samples, MIN_SALARY_SAMPLES)
    state = state.strip() if state and state.strip() else None
    source = source.strip() if source and source.strip() else None
    role = role.strip() if role and role.strip() else None
    skill = skill.strip() if skill and skill.strip() else None

    _db_connection, load_tech_role_names = _runtime_services()

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names,
                source=source,
                time_window=time_window,
            )
            scope = (cursor, cte_sql, cte_params, state)
            salary_tables = _salary_tables(*scope, role, min_samples)
            work_arrangement_counts = _work_arrangement_counts(*scope)
            benefit_counts = _benefit_counts(*scope)
            top_skills_for_role = _top_skills(*scope, role)
            skill_cooccurrence = (
                _skills_seen_with(*scope, role, skill)
                if skill
                else _common_skill_pairs(*scope, role)
            )
            skill_salary_premium = _skill_salary_premium(*scope, role, min_samples)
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
        **salary_tables,
        "work_arrangement_counts": work_arrangement_counts,
        "benefit_counts": benefit_counts,
        "top_skills_for_role": top_skills_for_role,
        "skill_cooccurrence": skill_cooccurrence,
        "skill_salary_premium": skill_salary_premium,
        "skill_trends": skill_trends,
    }
