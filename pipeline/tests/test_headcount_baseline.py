import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from database.connection import get_db_connection
from operations import headcount_baseline


@pytest.fixture
def baseline_db(monkeypatch):
    assert os.getenv("DB_NAME") == "job_market_smoke"
    conn = get_db_connection()
    migration = (
        Path(__file__).resolve().parents[1]
        / "database/migrations/010_add_headcount_baseline.sql"
    ).read_text()
    migration = migration.replace("BEGIN;", "").replace("COMMIT;", "")
    migration = migration.replace("CREATE TABLE IF NOT EXISTS public.", "CREATE TEMP TABLE ")
    migration = migration.replace("REFERENCES public.", "REFERENCES ")
    with conn.cursor() as cursor:
        cursor.execute(migration)
    conn.commit()

    class SharedConnection:
        def cursor(self):
            return conn.cursor()

        def commit(self):
            conn.commit()

        def close(self):
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_unlock(hashtext(%s), hashtext(%s))",
                    ("headcount_sync", "headcountlabs"),
                )
            conn.commit()

    monkeypatch.setattr(headcount_baseline, "get_db_connection", SharedConnection)
    monkeypatch.setattr(headcount_baseline, "PAGE_SIZE", 2)
    monkeypatch.setattr(headcount_baseline, "validate_enrichment_catalogs", lambda: None)
    yield conn
    conn.close()


def job(job_id, employer="Example", title="Data Engineer"):
    return {"job_id": job_id, "title": title, "employer_name": employer}


def test_baseline_saves_pages_resumes_and_retains_invalid_job(baseline_db, monkeypatch):
    fetch = MagicMock(side_effect=[
        {"data": [job("one", employer="A\x00cme"), job("invalid", title=None)],
         "next_cursor": "next"},
        {"data": [job("two")], "next_cursor": None},
    ])
    loaded = []
    monkeypatch.setattr(headcount_baseline, "request_headcount_page", fetch)
    monkeypatch.setattr(
        headcount_baseline, "run_pipeline",
        lambda frame, source: loaded.extend(frame["job_id"].tolist()),
    )

    assert headcount_baseline.baseline(max_records=2) is False
    assert headcount_baseline.baseline(max_records=2) is False
    assert fetch.call_args_list[0].args == (2, None)
    assert fetch.call_args_list[1].args == (2, "next")
    assert all(call.kwargs == {"sort": "updated"} for call in fetch.call_args_list)
    assert loaded == ["one", "two"]
    with baseline_db.cursor() as cursor:
        cursor.execute(
            "SELECT complete, next_cursor FROM headcount_baseline_state"
        )
        assert cursor.fetchone() == (True, None)
        cursor.execute(
            "SELECT payload, review, processed_at FROM headcount_baseline_pages ORDER BY page_id"
        )
        pages = cursor.fetchall()
    assert pages[0][0]["data"][0]["employer_name"] == "Acme"
    assert pages[0][0]["data"][1]["job_id"] == "invalid"
    assert pages[0][1][0]["index"] == 1
    assert "Job has no usable title" in pages[0][1][0]["error"]
    assert all(page[2] is not None for page in pages)


def test_saved_pages_recover_after_pipeline_failure_without_api(baseline_db, monkeypatch):
    fetch = MagicMock(return_value={"data": [job("one")], "next_cursor": "next"})
    pipeline = MagicMock(side_effect=RuntimeError("ETL failed"))
    monkeypatch.setattr(headcount_baseline, "request_headcount_page", fetch)
    monkeypatch.setattr(headcount_baseline, "run_pipeline", pipeline)
    with pytest.raises(RuntimeError, match="ETL failed"):
        headcount_baseline.baseline(max_records=2)
    with baseline_db.cursor() as cursor:
        cursor.execute("SELECT next_cursor FROM headcount_baseline_state")
        assert cursor.fetchone() == ("next",)
        cursor.execute("SELECT processed_at FROM headcount_baseline_pages")
        assert cursor.fetchone() == (None,)
    pipeline.side_effect = None
    assert headcount_baseline.baseline(process_only=True) is False
    fetch.assert_called_once()
    with baseline_db.cursor() as cursor:
        cursor.execute("SELECT processed_at IS NOT NULL FROM headcount_baseline_pages")
        assert cursor.fetchone() == (True,)


def test_repeated_cursor_blocks_after_saving_page(baseline_db, monkeypatch):
    fetch = MagicMock(side_effect=[
        {"data": [job("one")], "next_cursor": "same"},
        {"data": [job("two")], "next_cursor": "same"},
    ])
    pipeline = MagicMock()
    monkeypatch.setattr(headcount_baseline, "request_headcount_page", fetch)
    monkeypatch.setattr(headcount_baseline, "run_pipeline", pipeline)
    with pytest.raises(RuntimeError, match="repeated pagination cursor"):
        headcount_baseline.baseline(max_records=4)
    with baseline_db.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM headcount_baseline_pages")
        assert cursor.fetchone() == (2,)
        cursor.execute("SELECT next_cursor, complete, blocked_reason FROM headcount_baseline_state")
        assert cursor.fetchone() == ("same", False, "API returned a repeated pagination cursor")
    assert pipeline.call_args.args[0]["job_id"].tolist() == ["one", "two"]
    with pytest.raises(RuntimeError, match="blocked"):
        headcount_baseline.baseline(max_records=2)
    assert fetch.call_count == 2


def test_http_failure_preserves_prior_page_for_offline_processing(baseline_db, monkeypatch):
    fetch = MagicMock(side_effect=[
        {"data": [job("one")], "next_cursor": "next"},
        RuntimeError("request failed"),
    ])
    pipeline = MagicMock()
    monkeypatch.setattr(headcount_baseline, "request_headcount_page", fetch)
    monkeypatch.setattr(headcount_baseline, "run_pipeline", pipeline)

    with pytest.raises(RuntimeError, match="request failed"):
        headcount_baseline.baseline(max_records=4)
    pipeline.assert_not_called()
    assert headcount_baseline.baseline(process_only=True) is False
    assert pipeline.call_args.args[0]["job_id"].tolist() == ["one"]
    assert fetch.call_count == 2
    with baseline_db.cursor() as cursor:
        cursor.execute("SELECT next_cursor FROM headcount_baseline_state")
        assert cursor.fetchone() == ("next",)


def test_completed_baseline_does_not_fetch_again(baseline_db, monkeypatch):
    fetch = MagicMock(return_value={"data": [job("one")], "next_cursor": None})
    monkeypatch.setattr(headcount_baseline, "request_headcount_page", fetch)
    monkeypatch.setattr(headcount_baseline, "run_pipeline", MagicMock())

    assert headcount_baseline.baseline(max_records=2) is True
    assert headcount_baseline.baseline(max_records=2) is True
    fetch.assert_called_once()


def test_changed_query_refuses_resume_before_fetch(baseline_db, monkeypatch):
    fetch = MagicMock(return_value={"data": [], "next_cursor": "next"})
    monkeypatch.setattr(headcount_baseline, "request_headcount_page", fetch)
    assert headcount_baseline.baseline(max_records=2) is False
    monkeypatch.setattr(headcount_baseline, "BASELINE_SCOPE", "changed")
    with pytest.raises(RuntimeError, match="scope or page size changed"):
        headcount_baseline.baseline(max_records=2)
    fetch.assert_called_once()


def test_budget_must_fit_fixed_page_before_connecting(monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(headcount_baseline, "get_db_connection", connect)
    with pytest.raises(ValueError, match="at least"):
        headcount_baseline.baseline(max_records=1)
    connect.assert_not_called()
