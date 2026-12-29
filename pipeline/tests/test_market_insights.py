import os
import sqlite3

from fastapi.testclient import TestClient
import pytest

import api.app as api_app
from api.app import app as dashboard_api
from api.query_helpers import _build_scope_filters, _build_tech_jobs_cte
from database.connection import get_db_connection


@pytest.mark.parametrize(
    ("source", "time_window", "expected_params"),
    [
        (None, "all", []),
        ("headcountlabs", "all", ["headcountlabs"]),
        (None, "30d", [30]),
        ("headcountlabs", "30d", ["headcountlabs", 30]),
    ],
)
def test_scope_queries_remain_valid_without_filters(source, time_window, expected_params):
    clauses, params = _build_scope_filters(source, time_window)
    cte, cte_params = _build_tech_jobs_cte(["Software Engineer"], source, time_window)

    assert clauses
    assert all(clause.strip() for clause in clauses)
    assert " AND ".join(clauses) in cte
    assert params == expected_params
    assert cte_params == [["Software Engineer"], *expected_params]


def test_unfiltered_scope_queries_execute():
    clauses, params = _build_scope_filters()
    cte, cte_params = _build_tech_jobs_cte(["Software Engineer"])

    with sqlite3.connect(":memory:") as conn:
        conn.create_function("ANY", 1, lambda value: value)
        conn.create_function("BTRIM", 1, lambda value: value.strip() if value is not None else None)
        conn.executescript(
            """
            CREATE TABLE jobs (
                job_id integer, title text, company_id integer,
                location_id integer, url text, posted_at text
            );
            CREATE TABLE job_role_mapping (
                job_id integer, role_id integer, role_type text, confidence real
            );
            CREATE TABLE job_roles (role_id integer, name text);
            INSERT INTO jobs VALUES (1, 'Software Engineer', 10, 1, 'https://example.com/job/1', '2026-12-20');
            INSERT INTO jobs VALUES (2, 'Software Engineer', 10, 1, 'https://example.com/job/1', '2026-12-21');
            INSERT INTO jobs VALUES (3, 'Software Engineer', 10, 1, NULL, '2026-12-22');
            INSERT INTO jobs VALUES (4, 'Software Engineer', 10, 2, NULL, '2026-12-23');
            INSERT INTO jobs VALUES (5, 'Software Engineer', NULL, 1, NULL, '2026-12-24');
            INSERT INTO jobs VALUES (6, 'Software Engineer', NULL, 1, NULL, '2026-12-25');
            INSERT INTO job_role_mapping VALUES (1, 1, 'primary', 1.0);
            INSERT INTO job_role_mapping VALUES (2, 1, 'primary', 1.0);
            INSERT INTO job_role_mapping VALUES (3, 1, 'primary', 1.0);
            INSERT INTO job_role_mapping VALUES (4, 1, 'primary', 1.0);
            INSERT INTO job_role_mapping VALUES (5, 1, 'primary', 1.0);
            INSERT INTO job_role_mapping VALUES (6, 1, 'primary', 1.0);
            INSERT INTO job_roles VALUES (1, 'Software Engineer');
            """
        )
        total = conn.execute(
            "SELECT COUNT(*) FROM jobs j WHERE " + " AND ".join(clauses), params
        ).fetchone()
        tech_rows = conn.execute(
            (cte + "SELECT job_id FROM tech_jobs ORDER BY job_id").replace("%s", "?"),
            (cte_params[0][0],),
        ).fetchall()

    assert total == (6,)
    # Duplicate URL (1, 2) collapses to newest (2); composite (2, 3) same title/company/loc
    # collapses to newest (3); different location (4) and NULL company_id (5, 6) stay distinct.
    assert [row[0] for row in tech_rows] == [3, 4, 5, 6]


@pytest.mark.parametrize(
    ("source", "expected_ids"),
    [(None, [2]), ("", [2]), ("  ", [2]), ("older", [1]), ("newer", [2])],
)
def test_materialized_view_preserves_source_scoped_deduplication(source, expected_ids):
    cte, params = _build_tech_jobs_cte(
        ["Software Engineer"], source=source, use_materialized_view=True
    )
    with sqlite3.connect(":memory:") as conn:
        conn.create_function("ANY", 1, lambda value: value)
        conn.create_function("BTRIM", 1, lambda value: value.strip() if value is not None else None)
        conn.executescript(
            """
            ATTACH DATABASE ':memory:' AS public;
            CREATE TABLE public.mv_tech_jobs (
                job_id integer, location_id integer, source text,
                posted_at text, role_name text
            );
            INSERT INTO public.mv_tech_jobs VALUES
                (2, NULL, 'newer', '2026-12-02', 'Software Engineer');
            CREATE TABLE jobs (
                job_id integer, title text, company_id integer, location_id integer,
                url text, posted_at text, source text
            );
            INSERT INTO jobs VALUES
                (1, 'Developer', NULL, NULL, 'https://example.com/job/1', '2026-12-01', 'older'),
                (2, 'Developer', NULL, NULL, 'https://example.com/job/1', '2026-12-02', 'newer');
            CREATE TABLE job_roles (role_id integer, name text);
            INSERT INTO job_roles VALUES (1, 'Software Engineer');
            CREATE TABLE job_role_mapping (
                job_id integer, role_id integer, role_type text, confidence real
            );
            INSERT INTO job_role_mapping VALUES
                (1, 1, 'primary', 1.0), (2, 1, 'primary', 1.0);
            """
        )
        rows = conn.execute(
            (cte + "SELECT job_id FROM tech_jobs ORDER BY job_id").replace("%s", "?"),
            (params[0][0], *params[1:]),
        ).fetchall()
    assert [row[0] for row in rows] == expected_ids


def test_market_insights_salary_trends_and_scope_filters(monkeypatch):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                CREATE TEMP TABLE jobs (
                    job_id integer, location_id integer, company_id integer,
                    raw_job_id integer, title text, url text, salary_min numeric,
                    salary_max numeric, salary_currency text, salary_period text,
                    employment_type text, work_arrangement text,
                    posted_at timestamp, description text,
                    required_experience_years integer, source text
                );
                CREATE TEMP TABLE locations (
                    location_id integer, state text, city text,
                    district text, locality text
                );
                CREATE TEMP TABLE companies (company_id integer, name text);
                CREATE TEMP TABLE raw_jobs (raw_job_id integer, raw_data jsonb);
                CREATE TEMP TABLE job_role_mapping (
                    job_id integer, role_id integer, role_type text,
                    confidence numeric
                );
                CREATE TEMP TABLE job_roles (role_id integer, name text);
                CREATE TEMP TABLE job_skills (
                    job_id integer, skill_id integer, skill_type text
                );
                CREATE TEMP TABLE skills (skill_id integer, name text);
                CREATE TEMP TABLE job_requirements (
                    job_id integer, requirement_value text,
                    requirement_type text, requirement_status text
                );
                CREATE TEMP TABLE job_benefits (job_id integer, benefit_id integer);
                CREATE TEMP TABLE benefits (benefit_id integer, name text);
                CREATE TEMP TABLE skill_trends (
                    skill_id integer, month date, demand_count integer
                );
                CREATE TEMP TABLE malaysia_geo_reference (
                    geo_id integer, name text, type text, country text
                );
                INSERT INTO malaysia_geo_reference VALUES
                    (1, 'Johor', 'STATE', 'Malaysia'),
                    (2, 'Selangor', 'STATE', 'Malaysia');
                INSERT INTO locations VALUES
                    (1, 'Johor', 'Johor Bahru', NULL, NULL),
                    (2, 'Selangor', 'Petaling Jaya', NULL, NULL);
                INSERT INTO job_roles VALUES
                    (1, 'Software Engineer'),
                    (2, 'Data Engineer');
                INSERT INTO skills VALUES
                    (1, 'Python'),
                    (2, 'SQL'),
                    (3, 'Docker');
                INSERT INTO benefits VALUES
                    (1, 'Medical'),
                    (2, 'Dental');
                """
            )
            cursor.executemany(
                """
                INSERT INTO jobs (
                    job_id, location_id, title, salary_min, salary_max,
                    salary_currency, salary_period, employment_type,
                    work_arrangement, posted_at, description,
                    required_experience_years, source
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    'MYR', 'month', 'Full-time', %s,
                    (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
                        - %s::integer,
                    'desc', %s, %s
                )
                """,
                [
                    (1, 1, "SE 1", 6000, 8000, "Hybrid", 5, 2, "headcountlabs"),
                    (2, 1, "SE 2", 8000, 10000, "Remote", 10, 4, "headcountlabs"),
                    (3, 2, "DE 1", 10000, 12000, "Remote", 50, 5, "jobstreet_kaggle"),
                    (4, 2, "DE 2", 12000, 14000, "On-site", 60, 7, "jobstreet_kaggle"),
                    # Outlier monthly salary should be excluded from salary stats
                    (5, 2, "DE Outlier", 9999999, 9999999, "Remote", 45, 5, "jobstreet_kaggle"),
                ],
            )
            cursor.executemany(
                "INSERT INTO job_role_mapping VALUES (%s, %s, 'primary', 1.0)",
                [(1, 1), (2, 1), (3, 2), (4, 2), (5, 2)],
            )
            cursor.executemany(
                "INSERT INTO job_skills VALUES (%s, %s, 'technical')",
                [
                    (1, 1), (1, 2),
                    (2, 1), (2, 3),
                    (3, 1), (3, 2), (3, 3),
                    (4, 2),
                ],
            )
            cursor.executemany(
                "INSERT INTO job_benefits VALUES (%s, %s)",
                [(1, 1), (2, 1), (2, 2), (3, 1)],
            )

        class SharedConnection:
            def cursor(self):
                return conn.cursor()

            def close(self):
                pass

        monkeypatch.setattr(api_app, "get_db_connection", SharedConnection)
        monkeypatch.setattr(
            api_app,
            "load_tech_role_names",
            lambda cursor: ["Software Engineer", "Data Engineer"],
        )
        client = TestClient(dashboard_api)

        # Dashboard source & time_window filtering
        dash_all = client.get("/api/dashboard").json()
        assert dash_all["total_listings"] == 5
        assert dash_all["tech_jobs"] == 5

        dash_live = client.get(
            "/api/dashboard", params={"source": "headcountlabs", "time_window": "30d"}
        ).json()
        assert dash_live["total_listings"] == 2
        assert dash_live["tech_jobs"] == 2
        assert dash_live["state_counts"] == {"Johor": 2, "Selangor": 0}

        # Statistics with new fields + role filter (role narrows skill_counts)
        stats = client.get("/api/statistics", params={"role": "Data Engineer"}).json()
        assert dict(stats["work_arrangement_counts"])["Remote"] == 3
        assert dict(stats["benefit_counts"])["Medical"] == 3
        assert dict(stats["skill_counts"]) == {"SQL": 2, "Docker": 1, "Python": 1}

        # Market insights
        res = client.get(
            "/api/insights",
            params={"min_samples": 1, "skill": "Python"},
        )
        assert res.status_code == 200
        body = res.json()

        # Outlier excluded: DE median should be 12000 (from 11000 & 13000), not millions
        role_map = {item["label"]: item for item in body["salary_by_role"]}
        assert role_map["Software Engineer"]["sample_size"] == 2
        assert role_map["Software Engineer"]["median"] == 8000.0
        assert role_map["Data Engineer"]["sample_size"] == 2
        assert role_map["Data Engineer"]["median"] == 12000.0

        # Experience & work arrangement salary breakdowns
        exp_labels = {item["label"] for item in body["salary_by_experience"]}
        assert {"2-3 yrs", "4-6 yrs", "7+ yrs"} <= exp_labels
        wa_labels = {item["label"] for item in body["salary_by_work_arrangement"]}
        assert {"Remote", "Hybrid", "On-site"} == wa_labels

        # Co-occurrence with Python: SQL appears in jobs 1,3; Docker in jobs 2,3
        co_map = {item["skill"]: item for item in body["skill_cooccurrence"]}
        assert co_map["SQL"]["count"] == 2
        assert co_map["Docker"]["count"] == 2

        # Skill salary premium: Docker is in jobs 2 (9000) & 3 (11000) => med 10000
        # Without Docker: jobs 1 (7000) & 4 (13000) => med 10000
        prem_map = {item["skill"]: item for item in body["skill_salary_premium"]}
        assert "Docker" in prem_map
        assert prem_map["Docker"]["with_skill_median"] == 10000.0
        assert prem_map["Docker"]["without_skill_median"] == 10000.0

        # Skill trends computed across the two months
        trends = body["skill_trends"]
        assert len(trends["months"]) >= 2
        assert len(trends["series"]) >= 1
    finally:
        conn.rollback()
        conn.close()
