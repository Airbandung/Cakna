import os
from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest
from psycopg2 import Error as DatabaseError

from database.connection import get_db_connection
from main import pipeline_lock
from operations import headcount_closed_check


def find_closed_jobs():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
        ("a",), ("b",), ("c",), ("d",),
    ]
    return headcount_closed_check.find_closed_jobs(
        conn, headcount_closed_check.listed_job_ids()
    )


@pytest.fixture
def check(monkeypatch):
    """Serve open jobs a-d, with a and b listed over two pages and c still current."""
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
    assert find_closed_jobs() == ["d"]
    assert sorted(call.args[0] for call in confirm.call_args_list) == ["c", "d"]


def test_incomplete_list_stops_the_check(check):
    pages, confirm = check
    del pages["page-2"]["next_cursor"]
    with pytest.raises(KeyError):
        find_closed_jobs()
    pages["page-2"]["next_cursor"] = "page-2"
    with pytest.raises(RuntimeError, match="lists more than"):
        find_closed_jobs()
    confirm.assert_not_called()


def test_too_many_missing_jobs_are_checked_up_to_the_limit(check, monkeypatch):
    _, confirm = check
    confirm.side_effect = lambda job_id: False
    monkeypatch.setattr(headcount_closed_check, "MAX_CONFIRMATIONS", 1)
    closed = find_closed_jobs()
    assert closed in (["c"], ["d"])
    assert [call.args[0] for call in confirm.call_args_list] == closed


def test_empty_list_stops_the_check(check):
    pages, confirm = check
    pages[None] = {"data": [], "next_cursor": None}
    with pytest.raises(RuntimeError, match="listed no jobs"):
        find_closed_jobs()
    confirm.assert_not_called()


def test_check_is_refused_while_an_import_runs(monkeypatch):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    listed = MagicMock()
    monkeypatch.setattr(headcount_closed_check, "listed_job_ids", listed)
    with pipeline_lock():
        with pytest.raises(RuntimeError, match="already in progress"):
            headcount_closed_check.main()
    listed.assert_not_called()


@pytest.fixture
def saved_jobs(check, monkeypatch):
    """Save open and closed jobs, and return a function that lists the closed ones."""
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    conn.autocommit = True
    with conn.cursor() as cursor:
        # Hides the real table for this connection only.
        cursor.execute(
            "CREATE TEMP TABLE jobs (source TEXT, external_job_id TEXT, "
            "is_active BOOLEAN, updated_at TIMESTAMP, metadata JSONB)"
        )
        cursor.execute(
            "INSERT INTO jobs (source, external_job_id, is_active, metadata) VALUES "
            "('headcountlabs', 'a', FALSE, '{\"is_active\": true}'), "
            "('headcountlabs', 'b', FALSE, '{\"is_active\": false}'), "
            "('headcountlabs', 'c', TRUE, '{\"is_active\": true}'), "
            "('headcountlabs', 'd', TRUE, '{\"is_active\": true}'), "
            "('jobstreet_kaggle', 'd', TRUE, '{\"is_active\": true}')"
        )
    monkeypatch.setattr(
        headcount_closed_check, "pipeline_lock", lambda: nullcontext(conn)
    )

    def closed():
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT source, external_job_id FROM jobs "
                "WHERE NOT is_active ORDER BY external_job_id"
            )
            return cursor.fetchall()

    yield closed
    conn.close()


def test_jobs_are_closed_and_reopened(saved_jobs):
    headcount_closed_check.main()
    # a is listed again; b is too, but its own data says it is inactive.
    assert saved_jobs() == [("headcountlabs", "b"), ("headcountlabs", "d")]


@pytest.mark.parametrize(
    "step", ["request_headcount_page", "is_headcount_job_listed", "close_jobs"]
)
def test_a_failed_step_changes_nothing(saved_jobs, monkeypatch, step):
    before = saved_jobs()
    monkeypatch.setattr(
        headcount_closed_check, step, MagicMock(side_effect=LookupError("failed"))
    )
    with pytest.raises(LookupError):
        headcount_closed_check.main()
    assert saved_jobs() == before


def test_losing_the_lock_stops_the_check(check, monkeypatch):
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )

    def drop_lock(*args):
        other = get_db_connection()
        try:
            with other, other.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND database = "
                    "(SELECT oid FROM pg_database WHERE datname = current_database())"
                )
        finally:
            other.close()
        return []

    monkeypatch.setattr(headcount_closed_check, "find_closed_jobs", drop_lock)
    with pytest.raises(DatabaseError):
        headcount_closed_check.main()
