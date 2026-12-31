import json
import os

from fastapi.testclient import TestClient

import api.app as api_app
from api import query_helpers
from api.app import app as dashboard_api
from database.connection import get_db_connection


def test_nationwide_multifacet_and_ranked_search(monkeypatch):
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
                    required_experience_years integer, source text,
                    is_active boolean DEFAULT TRUE, expired_at timestamp,
                    metadata jsonb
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
                CREATE TEMP TABLE malaysia_geo_reference (
                    geo_id integer, name text, type text, country text
                );
                INSERT INTO malaysia_geo_reference VALUES
                    (1, 'Johor', 'STATE', 'Malaysia'),
                    (2, 'Selangor', 'STATE', 'Malaysia'),
                    (3, 'Pulau Pinang', 'STATE', 'Malaysia');
                INSERT INTO locations VALUES
                    (1, 'Johor', 'Johor Bahru', NULL, NULL),
                    (2, 'Selangor', 'Petaling Jaya', NULL, NULL),
                    (3, 'Pulau Pinang', 'George Town', NULL, NULL);
                INSERT INTO companies VALUES
                    (1, 'Acme Tech'),
                    (2, 'DataCore Malaysia'),
                    (3, 'Remote Labs');
                INSERT INTO job_roles VALUES
                    (1, 'Software Engineer'),
                    (2, 'Data Engineer');
                INSERT INTO skills VALUES
                    (1, 'Python'),
                    (2, 'SQL'),
                    (3, 'Kubernetes');
                """
            )
            cursor.executemany(
                """
                INSERT INTO jobs (
                    job_id, location_id, company_id, title, salary_min, salary_max,
                    salary_currency, salary_period, employment_type,
                    work_arrangement, posted_at, description,
                    required_experience_years, source
                ) VALUES (
                    %s, %s, %s, %s, %s, %s,
                    'MYR', 'month', %s, %s,
                    (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
                        - %s::integer,
                    %s, %s, %s
                )
                """,
                [
                    (
                        1, 1, 1, "Backend Python Engineer", 8000, 12000,
                        "['Full-time']", "Hybrid", 2,
                        "Build REST APIs with Python and SQL services.",
                        3, "jobstreet_kaggle",
                    ),
                    (
                        2, 2, 2, "Senior Data Platform Engineer", 12000, 16000,
                        "['Full-time', 'Contract']", "Remote", 1,
                        "Manage Kubernetes pipelines using Python and SQL.",
                        5, "headcountlabs",
                    ),
                    (
                        3, 3, 3, "Systems Specialist", None, None,
                        "['Contract']", "On-site", 5,
                        "General infrastructure role touching Kubernetes clusters.",
                        2, "jobstreet_kaggle",
                    ),
                    (
                        4, None, 3, "Distributed Engineer", 9000, 10000,
                        "['Full-time']", "Remote", 0,
                        "Nationwide role with Python experience.",
                        1, "headcountlabs",
                    ),
                ],
            )
            cursor.executemany(
                "INSERT INTO job_role_mapping VALUES (%s, %s, 'primary', 1.0)",
                [(1, 1), (2, 2), (3, 1), (4, 1)],
            )
            cursor.executemany(
                "INSERT INTO job_skills VALUES (%s, %s, 'technical')",
                [
                    (1, 1), (1, 2),
                    (2, 1), (2, 2), (2, 3),
                    (3, 3),
                    (4, 1),
                ],
            )
            cursor.executemany(
                "INSERT INTO job_requirements VALUES (%s, %s, %s, 'required')",
                [
                    (1, "Bachelor's degree", "education"),
                    (1, "English", "language"),
                    (2, "Master's degree", "education"),
                    (2, "Mandarin", "language"),
                ],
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

        # Kaggle jobs and description text are never served, even when asked for.
        body = client.get("/api/jobs", params={"page_size": 20}).json()
        assert {item["job_id"] for item in body["listings"]} == {2, 4}
        assert not any("description" in key for item in body["listings"] for key in item)
        assert client.get(
            "/api/jobs", params={"source": "jobstreet_kaggle"}
        ).json()["total"] == 0
        assert client.get("/api/jobs/1").status_code == 404

        # Cover multi-source behavior; the public filter has its own check.
        monkeypatch.setattr(query_helpers, "PUBLIC_SOURCE_SQL", "TRUE")

        # Nationwide search includes unlocated jobs (job 4).
        response = client.get("/api/jobs", params={"page_size": 20})
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 4
        assert {item["job_id"] for item in body["listings"]} == {1, 2, 3, 4}
        assert all("state" in item and "role" in item and "relevance_score" in item for item in body["listings"])

        # Listing status: Kaggle is archived; Headcount is open until marked closed.
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE jobs SET metadata = %s WHERE job_id = 2",
                (
                    json.dumps({"headcount_payload": {"postings": [
                        {"posting_status": "listed",
                         "last_completed_fetch_at": "2026-12-01T00:00:00.000Z"},
                        {"posting_status": "listed",
                         "last_completed_fetch_at": "2026-12-05T00:00:00.000Z"},
                        {"posting_status": "no_longer_listed",
                         "last_completed_fetch_at": "2026-12-09T00:00:00.000Z"},
                    ]}}),
                ),
            )
        by_id = {
            item["job_id"]: item
            for item in client.get("/api/jobs").json()["listings"]
        }
        assert {key: item["listing_status"] for key, item in by_id.items()} == {
            1: "archived", 2: "open", 3: "archived", 4: "open",
        }
        assert by_id[2]["last_confirmed_at"] == "2026-12-05T00:00:00.000Z"
        assert by_id[1]["last_confirmed_at"] is None

        with conn.cursor() as cursor:
            cursor.execute("UPDATE jobs SET is_active = FALSE WHERE job_id IN (1, 4)")
        for status, expected in (("open", {2}), ("closed", {4}), ("archived", {1, 3})):
            body = client.get("/api/jobs", params={"status": status}).json()
            assert body["total"] == len(expected)
            assert {item["job_id"] for item in body["listings"]} == expected
        assert client.get("/api/jobs", params={"status": "bad"}).status_code == 422

        # Multi-state filter.
        response = client.get(
            "/api/jobs",
            params=[("state", "Johor"), ("state", "Selangor")],
        )
        assert response.status_code == 200
        assert {item["job_id"] for item in response.json()["listings"]} == {1, 2}

        # Role + work arrangement + source.
        response = client.get(
            "/api/jobs",
            params={
                "role": "Data Engineer",
                "work_arrangement": "Remote",
                "source": "headcountlabs",
            },
        )
        assert [item["job_id"] for item in response.json()["listings"]] == [2]

        # Skills AND vs OR.
        all_match = client.get(
            "/api/jobs",
            params=[("skill", "Python"), ("skill", "Kubernetes"), ("skill_match", "all")],
        )
        assert [item["job_id"] for item in all_match.json()["listings"]] == [2]
        any_match = client.get(
            "/api/jobs",
            params=[("skill", "Python"), ("skill", "Kubernetes"), ("skill_match", "any")],
        )
        assert {item["job_id"] for item in any_match.json()["listings"]} == {1, 2, 3, 4}

        # Salary listed + range + sort by highest salary, with job 4 paid yearly.
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE jobs SET salary_min = 108000, salary_max = 120000, "
                "salary_period = 'year' WHERE job_id = 4"
            )
        sal_res = client.get(
            "/api/jobs",
            params={"salary_listed": "true", "salary_min": 10000, "sort": "salary_high"},
        )
        assert [item["job_id"] for item in sal_res.json()["listings"]] == [2, 1, 4]
        max_res = client.get("/api/jobs", params={"salary_max": 9000})
        assert {item["job_id"] for item in max_res.json()["listings"]} == {1, 4}

        # Employment type normalized splitting.
        emp_res = client.get("/api/jobs", params={"employment_type": "Contract"})
        assert {item["job_id"] for item in emp_res.json()["listings"]} == {2, 3}

        # Experience + education + language.
        exp_res = client.get(
            "/api/jobs",
            params={
                "experience_min": 2,
                "experience_max": 4,
                "education": "Bachelor's degree",
                "language": "English",
            },
        )
        assert [item["job_id"] for item in exp_res.json()["listings"]] == [1]

        # Full-text search matches description-only keywords and ranks title match first.
        fts_res = client.get("/api/jobs", params={"search": "python"})
        ids = [item["job_id"] for item in fts_res.json()["listings"]]
        assert set(ids) == {1, 2, 4}
        assert ids[0] == 1  # "Backend Python Engineer" has Python in the title

        # Inverted ranges return 422.
        assert client.get(
            "/api/jobs", params={"salary_min": 10000, "salary_max": 5000}
        ).status_code == 422
        assert client.get(
            "/api/jobs", params={"experience_min": 5, "experience_max": 2}
        ).status_code == 422

        # Filter options endpoint.
        filters = client.get("/api/filters")
        assert filters.status_code == 200
        opts = filters.json()
        assert opts["states"] == ["Johor", "Pulau Pinang", "Selangor"]
        assert opts["roles"] == ["Data Engineer", "Software Engineer"]
        assert set(opts["skills"]) == {"Python", "SQL", "Kubernetes"}
        assert opts["work_arrangements"] == ["Hybrid", "On-site", "Remote"]
        assert opts["employment_types"] == ["Contract", "Full-time"]
        assert opts["education_values"] == ["Bachelor's degree", "Master's degree"]
        assert opts["languages"] == ["English", "Mandarin"]
        assert opts["sources"] == ["headcountlabs", "jobstreet_kaggle"]

        # 17:00 UTC is already 01:00 the next day, and here the next month, in Malaysia.
        with conn.cursor() as cursor:
            cursor.execute("UPDATE jobs SET posted_at = '2026-11-30 17:00'")
        for path in ("/api/jobs", "/api/match?skill=python"):
            body = client.get(path).json()
            rows = body["listings"] if path == "/api/jobs" else body["matches"]
            assert rows
            assert {row["posted_at"] for row in rows} == {"2026-12-01T01:00:00"}
        trend = client.get("/api/statistics").json()["posting_trend"]
        assert [month for month, _ in trend] == ["2026-12-01"]
        assert client.get("/api/insights").json()["skill_trends"]["months"] == [
            "2026-12-01"
        ]

        # Posted 3 days ago at 00:30 in Malaysia, which is 4 days ago in UTC.
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE jobs SET posted_at = "
                "(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date "
                "- 3 - INTERVAL '7 hours 30 minutes'"
            )
        assert {
            item["freshness_category"]
            for item in client.get("/api/jobs").json()["listings"]
        } == {"very_fresh"}
        with conn.cursor() as cursor:
            cursor.execute("UPDATE jobs SET posted_at = posted_at - INTERVAL '27 days'")
        assert client.get(
            "/api/dashboard", params={"time_window": "30d"}
        ).json()["tech_jobs"] == 4
    finally:
        conn.rollback()
        conn.close()


def test_open_job_is_kept_over_newer_closed_duplicate():
    cte, params = query_helpers._build_tech_jobs_cte(["Engineer"])
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Jobs 1-2 share a URL, 3-4 a title, company and location; 5-6 are both open.
            cursor.execute(
                """
                CREATE TEMP TABLE jobs (
                    job_id integer, title text, company_id integer,
                    location_id integer, url text, posted_at timestamp,
                    is_active boolean, expired_at timestamp,
                    source text DEFAULT 'headcountlabs'
                );
                CREATE TEMP TABLE job_role_mapping (
                    job_id integer, role_id integer, role_type text,
                    confidence numeric
                );
                CREATE TEMP TABLE job_roles (role_id integer, name text);
                INSERT INTO job_roles VALUES (1, 'Engineer');
                INSERT INTO jobs VALUES
                    (1, 'A', 1, 1, 'https://x/1', '2026-12-01', TRUE, NULL),
                    (2, 'B', 1, 1, 'https://x/1', '2026-12-02', FALSE, NULL),
                    (3, 'C', 1, 1, 'https://x/3', '2026-12-01', TRUE, NULL),
                    (4, 'C', 1, 1, 'https://x/4', '2026-12-02', TRUE, '2026-12-03'),
                    (5, 'D', 1, 1, 'https://x/5', '2026-12-01', TRUE, NULL),
                    (6, 'D', 1, 1, 'https://x/6', '2026-12-02', TRUE, NULL);
                INSERT INTO job_role_mapping
                    SELECT job_id, 1, 'primary', 1.0 FROM jobs;
                """
            )
            cursor.execute(cte + "SELECT job_id FROM tech_jobs ORDER BY job_id", params)
            assert [row[0] for row in cursor.fetchall()] == [1, 3, 6]
    finally:
        conn.rollback()
        conn.close()
