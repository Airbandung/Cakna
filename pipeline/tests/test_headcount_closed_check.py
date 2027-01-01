import os
from unittest.mock import MagicMock

import pytest

from database.connection import get_db_connection
from operations import headcount_closed_check


@pytest.fixture
def check(monkeypatch):
    """Serve open jobs a-d, with a and b listed over two pages and c still current."""
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
        ("a",), ("b",), ("c",), ("d",),
    ]
    monkeypatch.setattr(headcount_closed_check, "get_db_connection", lambda: conn)
    pages = {
        None: {"data": [{"job_id": "a"}], "next_cursor": "page-2"},
        "page-2": {"data": [{"job_id": "b"}], "next_cursor": None},
    }
    monkeypatch.setattr(
        headcount_closed_check, "request_headcount_page",
        lambda size, cursor, **kwargs: pages[cursor],
    )
    confirm = MagicMock(side_effect=lambda job_id: job_id == "c")
    monkeypatch.setattr(headcount_closed_check, "is_headcount_job_listed", confirm)
    return pages, confirm


def test_only_confirmed_missing_jobs_are_closed(check):
    _, confirm = check
    assert headcount_closed_check.find_closed_jobs() == ["d"]
    assert sorted(call.args[0] for call in confirm.call_args_list) == ["c", "d"]


def test_incomplete_list_stops_the_check(check):
    pages, confirm = check
    del pages["page-2"]["next_cursor"]
    with pytest.raises(KeyError):
        headcount_closed_check.find_closed_jobs()
    pages["page-2"]["next_cursor"] = "page-2"
    with pytest.raises(RuntimeError, match="lists more than"):
        headcount_closed_check.find_closed_jobs()
    confirm.assert_not_called()


def test_too_many_missing_jobs_are_checked_up_to_the_limit(check, monkeypatch):
    _, confirm = check
    confirm.side_effect = lambda job_id: False
    monkeypatch.setattr(headcount_closed_check, "MAX_CONFIRMATIONS", 1)
    closed = headcount_closed_check.find_closed_jobs()
    assert closed in (["c"], ["d"])
    assert [call.args[0] for call in confirm.call_args_list] == closed


def test_empty_list_stops_the_check(check):
    pages, confirm = check
    pages[None] = {"data": [], "next_cursor": None}
    with pytest.raises(RuntimeError, match="listed no jobs"):
        headcount_closed_check.find_closed_jobs()
    confirm.assert_not_called()


def test_close_jobs_changes_only_the_given_headcount_jobs(monkeypatch):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Hides the real table for this connection only.
            cursor.execute(
                "CREATE TEMP TABLE jobs (source TEXT, external_job_id TEXT, "
                "is_active BOOLEAN, updated_at TIMESTAMP)"
            )
            cursor.execute(
                "INSERT INTO jobs VALUES ('headcountlabs', 'a', TRUE), "
                "('headcountlabs', 'b', TRUE), ('jobstreet_kaggle', 'a', TRUE)"
            )
        conn.commit()
        shared = MagicMock(wraps=conn)
        shared.cursor = conn.cursor
        shared.close = lambda: None
        monkeypatch.setattr(headcount_closed_check, "get_db_connection", lambda: shared)

        headcount_closed_check.close_jobs(["a"])
        headcount_closed_check.close_jobs([])

        conn.rollback()
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT source, external_job_id FROM jobs WHERE NOT is_active"
            )
            assert cursor.fetchall() == [("headcountlabs", "a")]
    finally:
        conn.close()
