from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

import pandas as pd
from fastapi.testclient import TestClient

import dashboard.app as dashboard_app
from api.app import app as dashboard_api
from analytics.state_geojson import export_state_job_geojson
from database.connection import get_db_connection
from dashboard.app import (
    load_dashboard_data,
    load_dashboard_statistics,
    load_state_job_listings,
)
from ingestion.load_geo_boundaries import load_geo_boundaries


PIPELINE_DIR = Path(__file__).resolve().parents[1]
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "smoke_jobs.csv"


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

    api_client = TestClient(dashboard_api)

    def request_api(path, params=None):
        request_params = {
            key: value
            for key, value in (params or {}).items()
            if value is not None
        }
        response = api_client.get(path, params=request_params)
        response.raise_for_status()
        return response.json()

    monkeypatch.setattr(dashboard_app, "_request_api", request_api)
    load_dashboard_data.clear()
    load_dashboard_statistics.clear()
    (
        dashboard_total,
        dashboard_tech_total,
        dashboard_state_counts,
        dashboard_unlocated,
        _,
        dashboard_roles,
    ) = load_dashboard_data()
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
        job_type == "Full-time" and count >= 1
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
