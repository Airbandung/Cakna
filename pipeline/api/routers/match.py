"""Skill-match ranking routes."""

from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from api.sql import (
    FRESHNESS_CATEGORY_SQL,
    LISTING_STATUS_SQL,
    POSTED_AT_SQL,
    TimeWindow,
)
from api.query_helpers import (
    _build_tech_jobs_cte,
    _clean_list_param,
)
from api.schemas import (
    MatchResponse,
)

router = APIRouter()


def _runtime_services() -> Tuple[Callable, Callable]:
    """Import these late: api.app imports this file, and tests replace them there."""
    from api.app import _db_connection, load_tech_role_names

    return _db_connection, load_tech_role_names


# Rank jobs by how many of their skills the user already has.
@router.get("/api/match", response_model=MatchResponse)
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

    # Not "= 'open'": the private demo's archived jobs should still match.
    filter_clauses: List[str] = [f"({LISTING_STATUS_SQL}) <> 'closed'"]
    scope_params: List[Any] = []
    if states:
        filter_clauses.append("LOWER(l.state) = ANY(%s)")
        scope_params.append([s.lower() for s in states])
    if roles:
        filter_clauses.append("LOWER(primary_role.name) = ANY(%s)")
        scope_params.append([r.lower() for r in roles])
    scope_where = "WHERE " + " AND ".join(filter_clauses)

    _db_connection, load_tech_role_names = _runtime_services()

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names,
                source=source,
                time_window=time_window,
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
                        {POSTED_AT_SQL} AS posted_at,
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
            matches = [dict(zip(match_fields, row, strict=True)) for row in cursor.fetchall()]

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
