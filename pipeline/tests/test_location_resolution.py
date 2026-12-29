import os
from unittest.mock import MagicMock

import pytest

from database.connection import get_db_connection
from ingestion.load_geo_boundaries import load_geo_boundaries
from transformation.location_resolver import resolve_location


def test_ipoh_resolves_to_perak_without_city_reference():
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        None,
        ("perak-geo-id", "Perak"),
    ]

    result = resolve_location(cursor, "Ipoh")

    assert result["state"] == "Perak"
    assert result["geo_id"] == "perak-geo-id"


@pytest.fixture(scope="module")
def geo_cursor():
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )

    load_geo_boundaries()
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        yield cursor
    finally:
        cursor.close()
        conn.close()


@pytest.mark.parametrize(
    (
        "raw_location",
        "expected_city",
        "expected_district",
        "expected_state",
        "has_geo_id",
    ),
    [
        ("Johor Bahru District", None, "Johor Bahru", "Johor", True),
        ("Kuala Lumpur", None, None, "W.P. Kuala Lumpur", True),
        ("W.P. Kuala Lumpur", None, None, "W.P. Kuala Lumpur", True),
        ("Pulau Pinang", None, None, "Pulau Pinang", True),
        ("Shah Alam/Subang", None, None, "Selangor", True),
        ("Bangsar South", None, None, "W.P. Kuala Lumpur", True),
        ("Bukit Jalil", None, None, "W.P. Kuala Lumpur", True),
        ("Hulu Langat", None, None, "Selangor", True),
        ("Kajang/Bangi/Serdang", None, None, "Selangor", True),
        ("Kuala Lumpur City Centre", None, None, "W.P. Kuala Lumpur", True),
        ("Kulai District", None, None, "Johor", True),
        ("Penang Island", None, None, "Pulau Pinang", True),
        ("Seberang Perai", None, None, "Pulau Pinang", True),
        ("Klang/Port Klang", None, None, "Selangor", True),
        ("Johor Bahru, Johor", None, None, "Johor", True),
        ("Bangsar", None, None, "W.P. Kuala Lumpur", True),
        ("Putrajaya", None, None, "W.P. Putrajaya", True),
        ("Kepong", None, None, "W.P. Kuala Lumpur", True),
        ("Kuching, Sarawak", None, None, "Sarawak", True),
        ("Kota Kinabalu, Sabah", None, None, "Sabah", True),
        ("Kuala Lumpur Sentral", None, None, "W.P. Kuala Lumpur", True),
        ("KL Eco City", None, None, "W.P. Kuala Lumpur", True),
        ("Mid Valley City", None, None, "W.P. Kuala Lumpur", True),
        ("Mont Kiara", None, None, "W.P. Kuala Lumpur", True),
        ("Petaling, Selangor", None, None, "Selangor", True),
        ("Labuan", None, None, "W.P. Labuan", True),
        ("Taman Tun Dr Ismail", None, None, "W.P. Kuala Lumpur", True),
        ("Setapak", None, None, "W.P. Kuala Lumpur", True),
        ("Bukit Bintang", None, None, "W.P. Kuala Lumpur", True),
        ("Sri Petaling", None, None, "W.P. Kuala Lumpur", True),
        ("Jalan Ipoh", None, None, "W.P. Kuala Lumpur", True),
        ("Sungai Besi", None, None, "W.P. Kuala Lumpur", True),
        ("Taman Desa", None, None, "W.P. Kuala Lumpur", True),
        ("Sentul", None, None, "W.P. Kuala Lumpur", True),
        ("Tun Razak Exchange", None, None, "W.P. Kuala Lumpur", True),
        ("Brickfields", None, None, "W.P. Kuala Lumpur", True),
        ("Segambut", None, None, "W.P. Kuala Lumpur", True),
        ("Maluri", None, None, "W.P. Kuala Lumpur", True),
        ("Sri Hartamas", None, None, "W.P. Kuala Lumpur", True),
        ("Bandar Tasik Selatan", None, None, "W.P. Kuala Lumpur", True),
        ("Desa Parkcity", None, None, "W.P. Kuala Lumpur", True),
        ("Wangsa Maju", None, None, "W.P. Kuala Lumpur", True),
        ("Bandar Menjalara", None, None, "W.P. Kuala Lumpur", True),
        ("Kepong Baru", None, None, "W.P. Kuala Lumpur", True),
        ("Pudu", None, None, "W.P. Kuala Lumpur", True),
        ("Taman Connaught", None, None, "W.P. Kuala Lumpur", True),
        ("Bandar Sri Permaisuri", None, None, "W.P. Kuala Lumpur", True),
        ("Hulu Selangor", None, None, "Selangor", True),
        ("Larut, Matang and Selama District", None, None, "Perak", True),
        ("Manjung District", None, None, "Perak", True),
        ("Muallim District", None, None, "Perak", True),
        ("Tangkak District", None, None, "Johor", True),
        ("Miri, Sarawak", None, "Miri", "Sarawak", True),
        ("Kulim, Kedah", None, "Kulim", "Kedah", True),
        ("Seremban, Negeri Sembilan", None, "Seremban", "Negeri Sembilan", True),
        ("Kuantan, Pahang", None, "Kuantan", "Pahang", True),
        ("Bintulu, Sarawak", None, "Bintulu", "Sarawak", True),
        ("Alma, Penang", "Alma", None, "Pulau Pinang", False),
        ("Malaysia (Kuala Lumpur)", None, None, "W.P. Kuala Lumpur", True),
        ("Petaling Jaya", None, None, "Selangor", True),
        ("Cyberjaya", None, None, "Selangor", True),
        ("Kuala Lumpur, 14", "Kuala Lumpur", None, "W.P. Kuala Lumpur", False),
        (
            "Kuala Lumpur, Federal Territory of Kuala Lumpur",
            "Kuala Lumpur",
            None,
            "W.P. Kuala Lumpur",
            False,
        ),
        (
            "Kuala Lumpur, Wilayah Persekutuan Kuala Lumpur",
            "Kuala Lumpur",
            None,
            "W.P. Kuala Lumpur",
            False,
        ),
        ("Batu Kawan, MY-07", "Batu Kawan", None, "Pulau Pinang", False),
        (
            "Batu Kawan, Pulau Pinang (Penang)",
            "Batu Kawan",
            None,
            "Pulau Pinang",
            False,
        ),
        (
            "Kuala Lumpur, Greater Kuala Lumpur",
            "Kuala Lumpur",
            None,
            "W.P. Kuala Lumpur",
            False,
        ),
        ("Penang, 07", "Penang", None, "Pulau Pinang", False),
        ("Penang, Bayan Lepas", "Penang", None, "Pulau Pinang", False),
        (
            "Wilayah Persekutuan Kuala Lumpur",
            None,
            None,
            "W.P. Kuala Lumpur",
            True,
        ),
        ("Unknown Place, Unknown State", "Unknown Place", None, None, False),
        ("Non Existing Location", None, None, None, False),
        ("Cheras", None, None, "W.P. Kuala Lumpur", True),
        ("Others", None, None, None, False),
        ("Malaysia", None, None, None, False),
    ],
)
def test_location_resolution_matches_loaded_boundaries(
    geo_cursor,
    raw_location,
    expected_city,
    expected_district,
    expected_state,
    has_geo_id,
):
    result = resolve_location(geo_cursor, raw_location)

    assert result["city"] == expected_city
    assert result["district"] == expected_district
    assert result["state"] == expected_state
    assert (result["geo_id"] is not None) == has_geo_id
