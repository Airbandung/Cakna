"""Job search and detail routes."""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from api.sql import (
    FRESHNESS_CATEGORY_SQL,
    LAST_CONFIRMED_AT_SQL,
    LISTING_FIELDS,
    LISTING_STATUS_SQL,
)
from api.query_helpers import (
    _build_job_search_filters, _build_tech_jobs_cte, _clean_list_param,
    _detect_search_capabilities, _has_mv_tech_jobs,
)
from api.schemas import (
    JobDetailResponse, JobsResponse,
)

router = APIRouter()


def _runtime_services():
    """Resolve testable app seams without creating an import cycle at module load."""
    from api.app import _db_connection, load_tech_role_names

    return _db_connection, load_tech_role_names


@router.get("/api/jobs", response_model=JobsResponse)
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
    status: Optional[Literal["open", "closed", "archived"]] = None,
    sort: Literal["relevance", "newest", "salary_high"] = "relevance",
    include_descriptions: bool = True,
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
    _db_connection, load_tech_role_names = _runtime_services()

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
                status=status,
                sort=sort,
            )

            tech_cte_sql, _ = _build_tech_jobs_cte(
                role_names,
                use_materialized_view=_has_mv_tech_jobs(cursor),
            )
            # Skip the full text when the caller only needs a preview.
            if include_descriptions:
                description_sql = "COALESCE(j.description, '')"
                original_description_sql = (
                    "COALESCE(source_jobs.raw_data ->> 'descriptions', "
                    "j.description, '')"
                )
                raw_join_sql = (
                    " LEFT JOIN raw_jobs source_jobs"
                    " ON source_jobs.raw_job_id = j.raw_job_id\n"
                )
            else:
                # One character past the preview length, to detect truncation.
                description_sql = "LEFT(COALESCE(j.description, ''), 241)"
                original_description_sql = "''"
                raw_join_sql = ""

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
                tech_cte_sql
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
                tech_cte_sql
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
                """
                + description_sql
                + """,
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
                """
                + original_description_sql
                + """,
                    ARRAY(
                        SELECT b.name
                        FROM job_benefits jb
                        JOIN benefits b ON b.benefit_id = jb.benefit_id
                        WHERE jb.job_id = j.job_id
                        ORDER BY b.name
                    ),
                    j.source,
                """
                + ",\n".join(
                    (FRESHNESS_CATEGORY_SQL, LISTING_STATUS_SQL, LAST_CONFIRMED_AT_SQL)
                )
                + ",\n"
                + relevance_sql
                + " AS relevance_score\n"
                + base_joins_sql
                + raw_join_sql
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
            listings = [dict(zip(LISTING_FIELDS, row, strict=True)) for row in rows]
            if not include_descriptions:
                for item in listings:
                    desc = item.get("description") or ""
                    item["description_preview"] = (
                        desc[:240].rstrip() + "..." if len(desc) > 240 else desc
                    )
                    item["description"] = ""
                    item["original_description"] = ""

    return {"total": total, "listings": listings}


@router.get("/api/jobs/{job_id}", response_model=JobDetailResponse)
def get_job_detail(job_id: int) -> Dict[str, Any]:
    _db_connection, _load_tech_role_names = _runtime_services()

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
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
                + ",\n".join(
                    (FRESHNESS_CATEGORY_SQL, LISTING_STATUS_SQL, LAST_CONFIRMED_AT_SQL)
                )
                + """,
                    0.0::double precision AS relevance_score
                FROM jobs j
                LEFT JOIN locations l ON l.location_id = j.location_id
                LEFT JOIN companies c ON c.company_id = j.company_id
                LEFT JOIN job_role_mapping primary_mapping
                    ON primary_mapping.job_id = j.job_id
                   AND primary_mapping.role_type = 'primary'
                   AND primary_mapping.confidence = 1.0
                LEFT JOIN job_roles primary_role
                    ON primary_role.role_id = primary_mapping.role_id
                LEFT JOIN raw_jobs source_jobs
                    ON source_jobs.raw_job_id = j.raw_job_id
                WHERE j.job_id = %s
                """,
                (job_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Job not found.")
            if len(row) != len(LISTING_FIELDS):
                raise RuntimeError(
                    "The job-detail query returned an unexpected row shape."
                )
            return dict(zip(LISTING_FIELDS, row, strict=True))
