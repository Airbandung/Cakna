import os

from fastapi.testclient import TestClient

import api.app as api_app
from api import query_helpers
from api.app import app as dashboard_api
from database.connection import get_db_connection


def test_skill_match_and_gap_ranking(monkeypatch):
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
                    is_active boolean DEFAULT TRUE, expired_at timestamp
                );
                CREATE TEMP TABLE locations (
                    location_id integer, state text, city text,
                    district text, locality text
                );
                CREATE TEMP TABLE companies (company_id integer, name text);
                CREATE TEMP TABLE job_role_mapping (
                    job_id integer, role_id integer, role_type text,
                    confidence numeric
                );
                CREATE TEMP TABLE job_roles (role_id integer, name text);
                CREATE TEMP TABLE job_skills (
                    job_id integer, skill_id integer, skill_type text
                );
                CREATE TEMP TABLE skills (skill_id integer, name text);
                INSERT INTO locations VALUES
                    (1, 'Johor', 'Johor Bahru', NULL, NULL),
                    (2, 'Selangor', 'Petaling Jaya', NULL, NULL);
                INSERT INTO companies VALUES (1, 'Acme');
                INSERT INTO job_roles VALUES (1, 'Software Engineer'), (2, 'Data Engineer');
                INSERT INTO skills VALUES (1, 'Python'), (2, 'SQL'), (3, 'Docker'), (4, 'AWS');
                INSERT INTO jobs (job_id, location_id, company_id, title, source, posted_at)
                VALUES
                    (1, 1, 1, 'Exact Match Dev', 'jobstreet_kaggle', CURRENT_TIMESTAMP),
                    (2, 1, 1, 'Partial Match Dev', 'jobstreet_kaggle', CURRENT_TIMESTAMP),
                    (3, 2, 1, 'Data Role', 'headcountlabs', CURRENT_TIMESTAMP),
                    (4, 2, 1, 'No Skills Job', 'jobstreet_kaggle', CURRENT_TIMESTAMP);
                INSERT INTO job_role_mapping VALUES
                    (1, 1, 'primary', 1.0),
                    (2, 1, 'primary', 1.0),
                    (3, 2, 'primary', 1.0),
                    (4, 1, 'primary', 1.0);
                INSERT INTO job_skills VALUES
                    (1, 1, 'technical'), (1, 2, 'technical'),
                    (2, 1, 'technical'), (2, 2, 'technical'), (2, 3, 'technical'), (2, 4, 'technical'),
                    (3, 2, 'technical'), (3, 3, 'technical');
                """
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
        # Cover multi-source behavior; the public filter has its own check.
        monkeypatch.setattr(query_helpers, "PUBLIC_SOURCE_SQL", "TRUE")

        res = client.get(
            "/api/match",
            params=[("skill", "Python"), ("skill", "SQL")],
        )
        assert res.status_code == 200
        body = res.json()
        # Job 4 has no skills so it is excluded
        assert body["total"] == 3
        assert [m["job_id"] for m in body["matches"]] == [1, 2, 3]
        assert body["matches"][0]["match_pct"] == 100.0
        assert body["matches"][0]["matched_skills"] == ["Python", "SQL"]
        assert body["matches"][0]["missing_skills"] == []
        assert body["matches"][1]["match_pct"] == 50.0
        assert body["matches"][1]["missing_skills"] == ["AWS", "Docker"]
        assert body["matches"][2]["match_pct"] == 50.0

        # Top missing skill should be Docker (missing in jobs 2 and 3)
        gap_map = {g["skill"]: g["missing_in_jobs"] for g in body["top_missing_skills"]}
        assert gap_map["Docker"] == 2
        assert gap_map["AWS"] == 1

        # min_match_pct & state/role filters
        filtered = client.get(
            "/api/match",
            params=[("skill", "Python"), ("skill", "SQL"), ("min_match_pct", "75")],
        )
        assert [m["job_id"] for m in filtered.json()["matches"]] == [1]

        role_filtered = client.get(
            "/api/match",
            params=[("skill", "SQL"), ("role", "Data Engineer")],
        )
        assert [m["job_id"] for m in role_filtered.json()["matches"]] == [3]

        # Closed jobs are left out of the ranking, the total and the skill gaps.
        with conn.cursor() as cursor:
            cursor.execute("UPDATE jobs SET is_active = FALSE WHERE job_id = 3")
        open_only = client.get("/api/match", params={"skill": "SQL"}).json()
        assert {m["job_id"] for m in open_only["matches"]} == {1, 2}
        assert open_only["total"] == 2
        gaps = {g["skill"]: g["missing_in_jobs"] for g in open_only["top_missing_skills"]}
        assert gaps["Docker"] == 1

        # Blank skill rejected
        assert client.get("/api/match", params=[("skill", "   ")]).status_code == 422
    finally:
        conn.rollback()
        conn.close()
