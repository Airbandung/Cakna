from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

import pandas as pd
from fastapi.testclient import TestClient

import api.app as api_app
from api import query_helpers
from api.app import app as dashboard_api
from analytics.state_geojson import export_state_job_geojson
from database.connection import get_db_connection
from dashboard.app import (
    load_dashboard_data,
    load_dashboard_statistics,
    load_state_job_listings,
)
from ingestion.load_geo_boundaries import load_geo_boundaries
from operations import headcount_sync


PIPELINE_DIR = Path(__file__).resolve().parents[1]
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "smoke_jobs.csv"


def test_headcount_sync_persists_checkpoint_with_postgres(monkeypatch):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                CREATE TEMP TABLE headcount_sync_state (
                    scope TEXT PRIMARY KEY,
                    query TEXT NOT NULL,
                    last_successful_until TIMESTAMP WITH TIME ZONE NOT NULL,
                    changes_cursor TEXT,
                    changes_query TEXT,
                    changes_last_event_at TIMESTAMP WITH TIME ZONE
                )
                """
            )
        conn.commit()

        class SharedConnection:
            def cursor(self):
                return conn.cursor()

            def commit(self):
                conn.commit()

            def close(self):
                pass

        calls = []
        monkeypatch.setattr(headcount_sync, "get_db_connection", SharedConnection)
        monkeypatch.setattr(
            headcount_sync,
            "extract_headcount_jobs",
            lambda **kwargs: calls.append(kwargs) or pd.DataFrame({"job_id": []}),
        )
        monkeypatch.setattr(headcount_sync, "count_headcount_jobs", lambda *args: 0)
        monkeypatch.setattr(headcount_sync, "run_pipeline", lambda *args, **kwargs: None)

        headcount_sync.sync(datetime.now(timezone.utc) - timedelta(days=1))
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT query, last_successful_until FROM headcount_sync_state WHERE scope = %s",
                ("headcountlabs",),
            )
            saved_query, saved_until = cursor.fetchone()
            cursor.execute(
                "UPDATE headcount_sync_state SET changes_cursor = %s WHERE scope = %s",
                ("previous-cursor", "headcountlabs"),
            )
        conn.commit()

        headcount_sync.sync()

        assert saved_query == headcount_sync.SYNC_SCOPE
        assert calls[1]["updated_since"] == saved_until - timedelta(hours=1)
        assert calls[1]["updated_until"] >= saved_until
        with conn.cursor() as cursor:
            cursor.execute("SELECT changes_cursor FROM headcount_sync_state")
            assert cursor.fetchone() == ("previous-cursor",)
    finally:
        conn.close()


def test_job_freshness_boundaries_and_filtered_pagination(monkeypatch):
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
                INSERT INTO malaysia_geo_reference VALUES (1, 'Johor', 'STATE', 'Malaysia');
                INSERT INTO locations VALUES (1, 'Johor', 'Johor Bahru', NULL, NULL);
                INSERT INTO job_roles VALUES (1, 'Software Engineer');
                """
            )
            ages = [-1, 0, 3, 4, 7, 8, 14, 15, 30, 31, None]
            cursor.executemany(
                """
                INSERT INTO jobs (job_id, location_id, title, posted_at)
                VALUES (
                    %s, 1, 'Developer',
                    (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
                        - %s::integer
                )
                """,
                [(index, age) for index, age in enumerate(ages, start=1)],
            )
            cursor.executemany(
                "INSERT INTO job_role_mapping VALUES (%s, 1, 'primary', 1.0)",
                [(index,) for index in range(1, len(ages) + 1)],
            )

        class SharedConnection:
            def cursor(self):
                return conn.cursor()

            def close(self):
                pass

        monkeypatch.setattr(api_app, "get_db_connection", SharedConnection)
        monkeypatch.setattr(
            api_app, "load_tech_role_names", lambda cursor: ["Software Engineer"]
        )
        client = TestClient(dashboard_api)
        # Cover multi-source behavior; the public filter has its own check.
        monkeypatch.setattr(query_helpers, "PUBLIC_SOURCE_SQL", "TRUE")
        response = client.get("/api/jobs", params={"state": "Johor", "page_size": 100})
        assert response.status_code == 200
        listings = response.json()["listings"]
        assert [listing["freshness_category"] for listing in listings] == [
            "very_fresh", "very_fresh", "very_fresh", "fresh", "fresh",
            "recent", "recent", "aging", "aging", "old", "unknown",
        ]

        for page, expected_id in [(1, 1), (2, 2), (3, 3)]:
            response = client.get(
                "/api/jobs",
                params={
                    "state": "Johor", "search": "Developer",
                    "freshness": "very_fresh", "page": page, "page_size": 1,
                },
            )
            assert response.status_code == 200
            assert response.json()["total"] == 3
            assert [item["job_id"] for item in response.json()["listings"]] == [
                expected_id
            ]

        for category, expected_ids in [
            ("fresh", [4, 5]),
            ("recent", [6, 7]),
            ("aging", [8, 9]),
            ("old", [10]),
            ("unknown", [11]),
        ]:
            response = client.get(
                "/api/jobs", params={"state": "Johor", "freshness": category}
            )
            assert response.status_code == 200
            assert response.json()["total"] == len(expected_ids)
            assert [
                item["job_id"] for item in response.json()["listings"]
            ] == expected_ids
        response = client.get(
            "/api/jobs",
            params={"state": "Johor", "search": "missing", "freshness": "fresh"},
        )
        assert response.json() == {"total": 0, "listings": []}
        assert client.get(
            "/api/jobs", params={"state": "Johor", "freshness": "invalid"}
        ).status_code == 422

        with conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO jobs (job_id, location_id, title, source, posted_at)
                VALUES (
                    %s, 1, 'Headcount developer', 'headcountlabs',
                    (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
                        - %s::integer
                )
                """,
                [(12, 0), (13, 30), (14, 31), (15, None), (18, -1)],
            )
            cursor.executemany(
                """
                INSERT INTO jobs (job_id, location_id, title, source, posted_at)
                VALUES (
                    %s, 1, 'Other developer', 'jobstreet_kaggle',
                    (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kuala_Lumpur')::date
                        - %s::integer
                )
                """,
                [(16, 31), (17, None)],
            )
            cursor.executemany(
                "INSERT INTO job_role_mapping VALUES (%s, 1, 'primary', 1.0)",
                [(index,) for index in range(12, 19)],
            )
        response = client.get("/api/jobs", params={"state": "Johor", "page_size": 100})
        assert response.status_code == 200
        visible_ids = {item["job_id"] for item in response.json()["listings"]}
        assert visible_ids == set(range(1, 19))
        assert response.json()["total"] == 18
        dashboard = client.get("/api/dashboard").json()
        assert dashboard["total_listings"] == 18
        assert dashboard["tech_jobs"] == 18
        assert dashboard["state_counts"] == {"Johor": 18}
        statistics = client.get("/api/statistics", params={"state": "Johor"}).json()
        assert statistics["role_counts"] == [["Software Engineer", 18]]

        dashboard_30d = client.get("/api/dashboard", params={"time_window": "30d"}).json()
        assert dashboard_30d["total_listings"] == 12
        assert dashboard_30d["tech_jobs"] == 12
    finally:
        conn.rollback()
        conn.close()


def test_changed_listing_refreshes_fields_and_tags(tmp_path):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    load_geo_boundaries()
    command = [
        sys.executable,
        str(PIPELINE_DIR / "main.py"),
        "--input-csv",
        str(FIXTURE_PATH),
    ]
    subprocess.run(command, cwd=PIPELINE_DIR, check=True)
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO job_skills (job_id, skill_id, skill_type)
                    SELECT j.job_id, s.skill_id, 'technical'
                    FROM jobs j CROSS JOIN skills s
                    WHERE j.source = %s AND j.external_job_id = %s
                      AND s.name = 'AWS'
                    ON CONFLICT (job_id, skill_id)
                    DO UPDATE SET skill_type = EXCLUDED.skill_type
                    """,
                    ("jobstreet_kaggle", "990009901"),
                )
                assert cursor.rowcount == 1
    finally:
        conn.close()
    sample = pd.read_csv(FIXTURE_PATH)
    changed = sample.iloc[[0]].copy()
    changed.loc[:, "job_title"] = "Cloud Engineer"
    changed.loc[:, "descriptions"] = (
        "Java role. English is required. Employee benefits: Medical coverage."
    )
    changed.loc[:, "salary"] = "RM 9000 per month"
    changed_path = tmp_path / "changed.csv"
    pd.concat([changed, changed]).to_csv(changed_path, index=False)
    changed_command = [
        sys.executable,
        str(PIPELINE_DIR / "main.py"),
        "--input-csv",
        str(changed_path),
    ]

    def listing_snapshot():
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT j.title, j.description, j.salary_min, j.updated_at,
                           r.raw_data->>'job_title', r.processing_status,
                           ARRAY(SELECT s.name FROM job_skills js
                                 JOIN skills s ON s.skill_id = js.skill_id
                                 WHERE js.job_id = j.job_id ORDER BY s.name),
                           ARRAY(SELECT roles.name FROM job_role_mapping m
                                 JOIN job_roles roles ON roles.role_id = m.role_id
                                 WHERE m.job_id = j.job_id AND m.role_type = 'primary'),
                           ARRAY(SELECT requirement_value FROM job_requirements
                                 WHERE job_id = j.job_id ORDER BY requirement_value),
                           ARRAY(SELECT b.name FROM job_benefits jb
                                 JOIN benefits b ON b.benefit_id = jb.benefit_id
                                 WHERE jb.job_id = j.job_id ORDER BY b.name)
                    FROM jobs j JOIN raw_jobs r ON r.raw_job_id = j.raw_job_id
                    WHERE j.source = %s AND j.external_job_id = %s
                    """,
                    ("jobstreet_kaggle", "990009901"),
                )
                return cursor.fetchone()
        finally:
            conn.close()

    try:
        conn = get_db_connection()
        try:
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO job_benefits (job_id, benefit_id)
                        SELECT j.job_id, b.benefit_id
                        FROM jobs j CROSS JOIN benefits b
                        WHERE j.source = %s AND j.external_job_id = %s
                          AND b.name = 'Dental'
                        ON CONFLICT DO NOTHING
                        """,
                        ("jobstreet_kaggle", "990009901"),
                    )
                    assert cursor.rowcount == 1
        finally:
            conn.close()
        subprocess.run(command, cwd=PIPELINE_DIR, check=True)
        unchanged = listing_snapshot()
        assert unchanged is not None
        assert unchanged[-1] == ["Dental"]

        subprocess.run(changed_command, cwd=PIPELINE_DIR, check=True)
        snapshot = listing_snapshot()
        assert snapshot is not None
        assert snapshot[0] == "Cloud Engineer"
        assert snapshot[1] == changed.iloc[0]["descriptions"]
        assert snapshot[2] == Decimal("9000")
        assert snapshot[4:] == (
            "Cloud Engineer",
            "processed",
            ["Java"],
            ["DevOps Engineer"],
            ["English"],
            ["Medical"],
        )
        subprocess.run(changed_command, cwd=PIPELINE_DIR, check=True)
        assert listing_snapshot() == snapshot
    finally:
        subprocess.run(command, cwd=PIPELINE_DIR, check=True)
        conn = get_db_connection()
        try:
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        DELETE FROM job_benefits jb
                        USING jobs j, benefits b
                        WHERE jb.job_id = j.job_id
                          AND jb.benefit_id = b.benefit_id
                          AND j.source = %s AND j.external_job_id = %s
                          AND b.name = 'Dental'
                        """,
                        ("jobstreet_kaggle", "990009901"),
                    )
        finally:
            conn.close()


def test_sample_csv_runs_through_main_and_is_idempotent(
    tmp_path,
    monkeypatch,
):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )

    load_geo_boundaries()
    sample_jobs = pd.read_csv(FIXTURE_PATH)
    external_ids = sample_jobs["job_id"].astype(str).tolist()
    command = [
        sys.executable,
        str(PIPELINE_DIR / "main.py"),
        "--input-csv",
        str(FIXTURE_PATH),
    ]

    subprocess.run(command, cwd=PIPELINE_DIR, check=True)
    subprocess.run(command, cwd=PIPELINE_DIR, check=True)
    subprocess.run(command + ["--reprocess"], cwd=PIPELINE_DIR, check=True)

    # The synthetic fixture uses the Kaggle label, which the public API hides.
    monkeypatch.setattr(query_helpers, "PUBLIC_SOURCE_SQL", "TRUE")
    api_client = TestClient(dashboard_api)
    assert api_client.get("/health").json() == {
        "status": "ok",
        "pid": os.getpid(),
    }

    def request_api(path, params=None):
        request_params = {
            key: value
            for key, value in (params or {}).items()
            if value is not None
        }
        response = api_client.get(path, params=request_params)
        response.raise_for_status()
        return response.json()

    from dashboard import api_client as dashboard_api_client

    monkeypatch.setattr(dashboard_api_client, "_request_api", request_api)
    load_dashboard_data.clear()
    load_dashboard_statistics.clear()
    (
        dashboard_total,
        dashboard_tech_total,
        dashboard_state_counts,
        dashboard_unlocated,
        _,
        dashboard_roles,
        tech_role_names,
    ) = load_dashboard_data()
    assert "Software Engineer" in tech_role_names
    assert "Business Analyst" not in tech_role_names
    load_state_job_listings.clear()
    johor_total, johor_listings = load_state_job_listings(
        "Johor",
        "Software Developer",
        1,
        10,
    )
    _, _, _, job_type_counts, posting_trend = load_dashboard_statistics(None)
    _, _, kl_requirements, _, _ = load_dashboard_statistics(
        "W.P. Kuala Lumpur"
    )

    php_listing = next(
        listing for listing in johor_listings
        if listing["job_id"] and listing["company"] == "Sample Systems Sdn Bhd"
    )
    assert php_listing["description"] == ""
    php_detail = request_api(f"/api/jobs/{php_listing['job_id']}")
    assert "Laravel" in (php_detail["description"] or "")
    assert php_listing["source"] == "jobstreet_kaggle"
    assert set(php_listing["skill_names"]) == {
        "AJAX", "Blade", "CSS", "Database Design", "Git", "HTML",
        "JavaScript", "Laravel", "MVC", "Middleware", "MySQL",
        "Optimization", "PHP", "PostgreSQL", "Python", "Querying",
        "REST API", "React", "Relational Databases", "Routing",
        "Version Control", "Vue.js", "Web Development",
    }

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            r.external_job_id,
            r.processing_status,
            r.error_message,
            j.title,
            j.location_id,
            l.state
        FROM raw_jobs r
        LEFT JOIN jobs j ON j.raw_job_id = r.raw_job_id
        LEFT JOIN locations l ON l.location_id = j.location_id
        WHERE r.source = %s
          AND r.external_job_id = ANY(%s)
        ORDER BY r.external_job_id
        """,
        ("jobstreet_kaggle", external_ids),
    )
    rows = cursor.fetchall()
    cursor.execute(
        "SELECT state, total_jobs FROM state_job_summary ORDER BY state"
    )
    state_summary = dict(cursor.fetchall())
    cursor.execute(
        """
        SELECT roles.name, mapping.role_type, mapping.confidence
        FROM job_role_mapping mapping
        JOIN job_roles roles ON roles.role_id = mapping.role_id
        JOIN jobs ON jobs.job_id = mapping.job_id
        WHERE jobs.external_job_id = ANY(%s)
        """,
        (external_ids,),
    )
    job_roles = cursor.fetchall()
    cursor.execute(
        """
        SELECT requirement_type, requirement_value, requirement_status
        FROM job_requirements requirements
        JOIN jobs ON jobs.job_id = requirements.job_id
        WHERE jobs.external_job_id = %s
        ORDER BY requirement_type, requirement_value
        """,
        ("990009901",),
    )
    job_requirements = cursor.fetchall()
    cursor.execute(
        """
        SELECT benefits.name
        FROM job_benefits
        JOIN benefits ON benefits.benefit_id = job_benefits.benefit_id
        JOIN jobs ON jobs.job_id = job_benefits.job_id
        WHERE jobs.external_job_id = %s
        ORDER BY benefits.name
        """,
        ("999999999999",),
    )
    job_benefits = cursor.fetchall()
    cursor.execute(
        """
        SELECT state_geo.name, COUNT(j.job_id)::integer
        FROM malaysia_geo_reference state_geo
        LEFT JOIN locations l
            ON LOWER(l.state) = LOWER(state_geo.name)
        LEFT JOIN jobs j
            ON j.location_id = l.location_id
        WHERE state_geo.type = 'STATE'
          AND state_geo.country = 'Malaysia'
        GROUP BY state_geo.geo_id, state_geo.name
        """
    )
    expected_database_summary = dict(cursor.fetchall())
    cursor.execute(
        "SELECT name FROM malaysia_geo_reference WHERE type = 'STATE'"
    )
    expected_states = {row[0] for row in cursor.fetchall()}
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM jobs j
        WHERE NOT EXISTS (
            SELECT 1
            FROM locations l
            JOIN malaysia_geo_reference state_geo
                ON LOWER(state_geo.name) = LOWER(l.state)
               AND state_geo.type = 'STATE'
               AND state_geo.country = 'Malaysia'
            WHERE l.location_id = j.location_id
        )
        """
    )
    unlocated_result = cursor.fetchone()
    if unlocated_result is None:
        raise RuntimeError("Could not count jobs without a state.")
    unlocated_jobs = unlocated_result[0]
    cursor.close()
    conn.close()

    assert len(rows) == 5
    assert all(
        status == "processed" and error_message is None
        for _, status, error_message, _, _, _ in rows
    )
    assert all(title for _, _, _, title, _, _ in rows)
    assert sorted(job_roles) == [
        ("Data Analyst", "primary", 1.0),
        ("DevOps Engineer", "primary", 1.0),
        ("Software Engineer", "primary", 1.0),
        ("Software Engineer", "primary", 1.0),
    ]
    assert job_requirements == [
        ("education", "Bachelor's degree", "preferred"),
        ("language", "Mandarin", "required"),
    ]
    assert job_benefits == [("Dental",), ("Medical",)]
    assert johor_total >= 1
    assert any(
        listing["title"] == "Software Developer"
        for listing in johor_listings
    )
    software_listing = next(
        listing
        for listing in johor_listings
        if listing["title"] == "Software Developer"
        and listing["benefit_names"]
    )
    assert set(software_listing["benefit_names"]) == {"Dental", "Medical"}
    assert software_listing["salary_min"] == Decimal("6000.0")
    assert software_listing["salary_max"] == Decimal("6000.0")
    assert software_listing["salary_currency"] == "MYR"
    assert any(
        job_type == "Full time" and count >= 1
        for job_type, count in job_type_counts
    )
    assert all(
        count is None or count >= 0 for _, count in posting_trend
    )
    assert any(
        requirement_type == "language"
        and requirement_value == "Mandarin"
        and required >= 1
        for (
            requirement_type,
            requirement_value,
            required,
            _preferred,
            _unclear,
        ) in kl_requirements
    )
    assert dashboard_total >= 4
    assert dashboard_tech_total >= 3
    assert dashboard_state_counts["Johor"] >= 1
    assert dashboard_state_counts["Selangor"] >= 1
    assert dashboard_state_counts["W.P. Kuala Lumpur"] >= 1
    assert sum(dashboard_state_counts.values()) + dashboard_unlocated == (
        dashboard_tech_total
    )
    assert sum(count for _, count in dashboard_roles) == dashboard_tech_total
    assert {state for _, _, _, _, _, state in rows if state is not None} == {
        "Johor",
        "Selangor",
        "W.P. Kuala Lumpur",
    }
    missing_location_rows = [
        row for row in rows if row[0] == "990000004"
    ]
    assert len(missing_location_rows) == 1
    assert missing_location_rows[0][4] is None
    assert missing_location_rows[0][5] is None
    assert len(state_summary) == 16
    assert set(state_summary) == expected_states
    assert state_summary == expected_database_summary
    fixture_state_counts = Counter(
        state for _, _, _, _, _, state in rows if state is not None
    )
    assert sum(fixture_state_counts.values()) == 4
    assert set(fixture_state_counts) == {
        "Johor",
        "Selangor",
        "W.P. Kuala Lumpur",
    }

    output_path = export_state_job_geojson(tmp_path / "state_heatmap.geojson")
    feature_collection = json.loads(output_path.read_text(encoding="utf-8"))
    features = feature_collection["features"]
    feature_counts = {
        feature["properties"]["state"]: feature["properties"]["total_jobs"]
        for feature in features
    }
    assert feature_collection["type"] == "FeatureCollection"
    assert feature_collection["unlocated_job_count"] == unlocated_jobs
    assert len(features) == 16
    assert feature_counts == state_summary
    assert all(feature["geometry"]["type"] == "MultiPolygon" for feature in features)
    assert all(feature["geometry"]["coordinates"] for feature in features)
