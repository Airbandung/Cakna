"""Dashboard overview and filter-option routes."""

from typing import Any, Callable, Dict, Optional, Tuple

from fastapi import APIRouter

from api.sql import (
    DEDUP_URL_KEY_SQL, NORMALIZED_EMPLOYMENT_TYPES_SQL,
    TimeWindow,
)
from api.query_helpers import (
    _build_scope_filters, _build_tech_jobs_cte,
)
from api.schemas import (
    DashboardResponse, FilterOptionsResponse,
)

router = APIRouter()


def _runtime_services() -> Tuple[Callable, Callable]:
    """Import these late: api.app imports this file, and tests replace them there."""
    from api.app import _db_connection, load_tech_role_names

    return _db_connection, load_tech_role_names


# Return the main totals, job counts by state, and top skills and roles.
@router.get("/api/dashboard", response_model=DashboardResponse)
def get_dashboard_data(
    source: Optional[str] = None,
    time_window: TimeWindow = "all",
) -> Dict[str, Any]:
    _db_connection, load_tech_role_names = _runtime_services()

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            scope_clauses, scope_params = _build_scope_filters(source, time_window)
            cte_sql, cte_params = _build_tech_jobs_cte(
                role_names,
                source=source,
                time_window=time_window,
            )
            cursor.execute(
                f"SELECT COUNT(DISTINCT ({DEDUP_URL_KEY_SQL})) "
                "FROM jobs j WHERE " + " AND ".join(scope_clauses),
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


# Return every choice the dashboard's filter menus can offer.
@router.get("/api/filters", response_model=FilterOptionsResponse)
def get_filter_options() -> Dict[str, Any]:
    _db_connection, load_tech_role_names = _runtime_services()

    with _db_connection() as conn:
        with conn.cursor() as cursor:
            role_names = load_tech_role_names(cursor)
            tech_cte_sql, _ = _build_tech_jobs_cte(
                role_names,
            )
            cursor.execute(
                """
                SELECT DISTINCT state_geo.name
                FROM malaysia_geo_reference state_geo
                WHERE state_geo.type = 'STATE'
                  AND state_geo.country = 'Malaysia'
                ORDER BY state_geo.name
                """
            )
            states = [row[0] for row in cursor.fetchall()]

            cursor.execute(
                tech_cte_sql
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
                tech_cte_sql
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
                tech_cte_sql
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
                tech_cte_sql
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
                tech_cte_sql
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
                tech_cte_sql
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
                tech_cte_sql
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
