from unittest.mock import MagicMock

from transformation.transform_jobs import get_or_create_location


LOCATION = {
    "city": "Bayan Lepas",
    "district": None,
    "locality": "Bayan Lepas",
    "state": "Pulau Pinang",
    "country": "Malaysia",
}


def test_get_or_create_location_reuses_conflicting_natural_key():
    cursor = MagicMock()
    cursor.fetchone.side_effect = [None, None, (66,)]

    location_id = get_or_create_location(cursor, LOCATION)

    assert location_id == 66
    assert cursor.execute.call_count == 3
    assert "ON CONFLICT DO NOTHING" in cursor.execute.call_args_list[1].args[0]
    assert cursor.execute.call_args_list[2].args[1] == (
        "Bayan Lepas",
        "Pulau Pinang",
        "Malaysia",
        None,
        "Bayan Lepas",
    )


def test_get_or_create_location_returns_new_location_id():
    cursor = MagicMock()
    cursor.fetchone.side_effect = [None, (91,)]

    assert get_or_create_location(cursor, LOCATION) == 91
    assert cursor.execute.call_count == 2
