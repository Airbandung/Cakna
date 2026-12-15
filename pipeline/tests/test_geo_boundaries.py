import os

from database.connection import get_db_connection
from ingestion.load_geo_boundaries import load_geo_boundaries


EXPECTED_STATES = {
    "Johor",
    "Kedah",
    "Kelantan",
    "Melaka",
    "Negeri Sembilan",
    "Pahang",
    "Perak",
    "Perlis",
    "Pulau Pinang",
    "Sabah",
    "Sarawak",
    "Selangor",
    "Terengganu",
    "W.P. Kuala Lumpur",
    "W.P. Labuan",
    "W.P. Putrajaya",
}


def get_boundary_summary():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            name,
            COUNT(*),
            BOOL_AND(geometry IS NOT NULL),
            BOOL_AND(ST_SRID(geometry) = 4326),
            BOOL_AND(ST_IsValid(geometry))
        FROM malaysia_geo_reference
        WHERE type = 'STATE'
        GROUP BY name
        ORDER BY name
        """
    )
    states = cursor.fetchall()
    cursor.execute(
        """
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE geometry IS NOT NULL),
            COUNT(*) FILTER (WHERE NOT ST_IsValid(geometry))
        FROM malaysia_geo_reference
        WHERE type = 'DISTRICT'
        """
    )
    districts = cursor.fetchone()
    cursor.close()
    conn.close()
    return states, districts


def test_boundary_loader_seeds_and_updates_fresh_database():
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )

    load_geo_boundaries()
    first_states, first_districts = get_boundary_summary()
    load_geo_boundaries()
    second_states, second_districts = get_boundary_summary()

    assert {row[0] for row in first_states} == EXPECTED_STATES
    assert all(
        count == 1 and has_geometry and has_wgs84_srid and is_valid
        for _, count, has_geometry, has_wgs84_srid, is_valid in first_states
    )
    assert first_districts is not None

    assert first_districts[0] > 0
    assert first_districts[0] == first_districts[1]
    assert first_districts[2] == 0
    assert second_states == first_states
    assert second_districts == first_districts
