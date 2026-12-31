import json
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest
import requests

from database.connection import get_db_connection
from ingestion import load_raw_jobs
from ingestion.sources import headcount_source
from operations import headcount_sync
from transformation import transform_jobs
from transformation.salary_parser import detect_salary_currency, parse_salary


def api_job(job_id, title="Data Engineer"):
    return {
        "job_id": job_id,
        "employer_name": {"state": "known", "value": "Example Corp"},
        "title": {"state": "known", "value": title},
        "description": {"state": "known", "value": "Build data systems."},
        "work_arrangement": {"state": "known", "value": "in_person"},
        "locations": [
            {
                "state": "known",
                "value": {"city": "Cyberjaya", "country": "MY"},
            }
        ],
        "job_first_seen_at": "2026-12-17T06:44:07.043Z",
        "postings": [
            {
                "source_posted_at": "2026-12-09T00:00:00.000Z",
                "application_url": {
                    "state": "known",
                    "value": "https://example.com/apply",
                },
                "pay": {"state": "extraction_failed"},
            }
        ],
    }


def api_response(data, next_cursor=None):
    response = MagicMock()
    response.json.return_value = {"data": data, "next_cursor": next_cursor}
    return response


def changes_page(data=None, resume_cursor="changes-cursor", has_more=False):
    return {
        "data": data or [],
        "resume_cursor": resume_cursor,
        "has_more": has_more,
    }


@pytest.fixture(autouse=True)
def small_backlog(monkeypatch):
    monkeypatch.setattr(headcount_sync, "count_headcount_jobs", lambda since, until: 0)


@pytest.fixture
def headcount_server(monkeypatch):
    responses = []
    calls = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            calls.append((self.path, self.client_address))
            status, payload, headers = responses.pop(0)
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    session = requests.Session()
    session.trust_env = False
    session.mount("http://", headcount_source._session.get_adapter("https://"))
    monkeypatch.setattr(headcount_source, "_session", session)
    monkeypatch.setattr(headcount_source, "BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    sleep = MagicMock()
    monkeypatch.setattr("urllib3.util.retry.time.sleep", sleep)
    try:
        yield responses, calls, sleep
    finally:
        session.close()
        server.shutdown()
        server.server_close()
        thread.join()


def test_retries_failed_page_without_refetching_prior_page(headcount_server):
    responses, calls, sleep = headcount_server
    responses.extend(
        [
            (200, {"data": [api_job("one")], "next_cursor": "next"}, {}),
            (429, {}, {"Retry-After": "2"}),
            (503, {}, {}),
            (200, {"data": [api_job("two")], "next_cursor": None}, {}),
        ]
    )

    jobs = headcount_source.extract_headcount_jobs()

    assert jobs["job_id"].tolist() == ["one", "two"]
    assert [parse_qs(urlsplit(path).query).get("cursor") for path, _ in calls] == [
        None, ["next"], ["next"], ["next"]
    ]
    assert len({address for _, address in calls}) == 1
    assert [call.args[0] for call in sleep.call_args_list] == [2, 1.0]


@pytest.mark.parametrize("status,expected_attempts", [(400, 1), (503, 4)])
def test_changes_requests_preserve_final_api_error(headcount_server, status, expected_attempts):
    responses, calls, _ = headcount_server
    error = {"error": {"code": "test_error", "message": "request failed"}}
    responses.extend((status, error, {}) for _ in range(expected_attempts))

    with pytest.raises(requests.HTTPError, match="Headcount API test_error: request failed") as exc:
        headcount_source.request_headcount_changes_page(limit=25)

    assert exc.value.response.status_code == status
    assert len(calls) == expected_attempts
    assert all(urlsplit(path).path == "/v1/jobs/changes" for path, _ in calls)


def test_exhausted_retry_with_non_json_body_raises_http_error(headcount_server):
    responses, calls, _ = headcount_server
    responses.extend((503, b"service unavailable", {}) for _ in range(4))

    with pytest.raises(requests.HTTPError) as exc:
        headcount_source.request_headcount_page(page_size=1)

    assert exc.value.response.status_code == 503
    assert len(calls) == 4


def test_extract_headcount_jobs_paginates_and_normalizes(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    responses = [
        api_response([api_job("uuid-1")], "cursor-2"),
        api_response([api_job("uuid-2", title="Analytics Engineer")]),
    ]
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(headcount_source._session, "get", get)

    jobs = headcount_source.extract_headcount_jobs()

    assert jobs["job_id"].tolist() == ["uuid-1", "uuid-2"]
    assert jobs["company"].tolist() == ["Example Corp", "Example Corp"]
    assert jobs["job_title"].tolist() == [
        "Data Engineer",
        "Analytics Engineer",
    ]
    assert jobs.loc[0, "location"] == "Cyberjaya"
    assert jobs.loc[0, "listingDate"] == "2026-12-09T00:00:00.000Z"
    assert jobs.loc[0, "work_arrangement"] == "On-site"
    assert calls[0][1]["params"] == {
        "country": "MY",
        "title_advanced": headcount_source.TITLE_QUERY,
        "limit": headcount_source.PAGE_SIZE,
    }
    assert calls[1][1]["params"] == {
        "country": "MY",
        "title_advanced": headcount_source.TITLE_QUERY,
        "limit": headcount_source.PAGE_SIZE,
        "cursor": "cursor-2",
    }
    assert all(call[1]["timeout"] == 30 for call in calls)


def test_request_headcount_changes_page_uses_expired_filter_and_cursor(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    response = MagicMock()
    response.json.return_value = changes_page(
        [{"type": "expired", "job_id": "uuid-1", "occurred_at": "2026-12-19T10:00:00Z"}],
        has_more=True,
    )
    get = MagicMock(return_value=response)
    monkeypatch.setattr(headcount_source._session, "get", get)

    payload = headcount_source.request_headcount_changes_page(
        limit=25, after="opaque-cursor"
    )

    assert payload["has_more"] is True
    assert get.call_args.args[0] == f"{headcount_source.BASE_URL}/v1/jobs/changes"
    assert get.call_args.kwargs["params"] == {
        "limit": 25,
        "types": "expired",
        "after": "opaque-cursor",
    }


def test_job_location_prefers_malaysian_location():
    job = api_job("uuid-1")
    job["locations"] = [
        {
            "state": "known",
            "value": {"city": "Shanghai", "country": "CN"},
        },
        {
            "state": "known",
            "value": {"city": "Perai", "region": "Penang", "country": "MY"},
        },
    ]

    assert headcount_source._normalize_job(job)["location"] == "Perai, Penang"


def test_normalize_preserves_derived_and_later_posting_values():
    job = api_job("uuid-1")
    job["work_arrangement"] = {
        "state": "derived",
        "value": "remote",
        "evidence": ["title: Fully Remote"],
    }
    job["stale"] = False
    job["currentness"] = "current"
    job["postings"][0]["application_url"] = {"state": "extraction_failed"}
    job["postings"].append(
        {
            "posting_status": "listed",
            "source_posted_at": "2026-12-12T00:00:00.000Z",
            "application_url": {
                "state": "known",
                "value": "https://example.com/latest-apply",
            },
            "pay": {"state": "known", "value": "MYR 8,000 - 12,000 monthly"},
        }
    )

    normalized = headcount_source._normalize_job(job)

    assert normalized["work_arrangement"] == "Remote"
    assert normalized["listingDate"] == "2026-12-12T00:00:00.000Z"
    assert normalized["salary"] == "MYR 8,000 - 12,000 monthly"
    assert normalized["url"] == "https://example.com/latest-apply"
    assert normalized["is_active"] is True


@pytest.mark.parametrize("pay, expected", [
    ({"min": 4300, "max": 11000, "currency": "MYR", "interval": "month"},
     (4300, 11000, "month", "MYR")),
    ({"min": 3000, "max": 8000, "currency": "USD", "interval": "month"},
     (3000, 8000, "month", "USD")),
    ({"min": 40, "max": 43.56, "currency": None, "interval": "hour"},
     (40, 43.56, "hour", None)),
    ({"max": 9000, "currency": "MYR", "interval": "month"},
     (None, 9000, "month", "MYR")),
    ({"min": 5000, "currency": "MYR", "interval": "month"},
     (5000, 5000, "month", "MYR")),
    ({"min": 119400, "max": 210000, "currency": "MYR", "interval": "unknown"},
     (None, None, None, None)),
    ({"min": 6000, "max": 68000, "currency": "MYR", "interval": "month"},
     (None, None, None, None)),
    ({"currency": "MYR", "interval": "month"}, (None, None, None, None)),
])
def test_structured_pay_reaches_the_salary_parser(pay, expected):
    job = api_job("uuid-1")
    job["postings"][0]["pay"] = {"state": "known", "value": pay}

    salary = headcount_source._normalize_job(job)["salary"]

    assert (*parse_salary(salary), detect_salary_currency(salary)) == expected


def test_extract_ignores_unrelated_jobs_before_applying_limit(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    monkeypatch.setattr(
        headcount_source._session,
        "get",
        lambda *args, **kwargs: api_response(
            [
                api_job("unrelated", title="Indirect Procurement Manager"),
                api_job("matching", title="Software Engineer"),
            ]
        ),
    )

    jobs = headcount_source.extract_headcount_jobs(limit=1)

    assert jobs["job_id"].tolist() == ["matching"]


def test_extract_keeps_page_size_fixed_after_local_filtering(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    monkeypatch.setattr(headcount_source, "PAGE_SIZE", 3)
    responses = [
        api_response(
            [
                api_job("one"),
                api_job("unrelated", title="Accountant"),
                api_job("two"),
            ],
            "next-page",
        ),
        api_response([api_job("three"), api_job("four"), api_job("extra")]),
    ]
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs["params"])
        if "cursor" in kwargs["params"]:
            assert kwargs["params"]["limit"] == calls[0]["limit"]
        return responses.pop(0)

    monkeypatch.setattr(headcount_source._session, "get", get)

    jobs = headcount_source.extract_headcount_jobs(limit=4)

    assert jobs["job_id"].tolist() == ["one", "two", "three", "four"]
    assert [params["limit"] for params in calls] == [3, 3]
    assert calls[1]["cursor"] == "next-page"


def test_extract_keeps_requested_title_variants(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    titles = [
        "Senior Analytics Engineer",
        "Software Developer",
        "Back End Developer",
        "Back-End Developer",
        "Backend Developer",
        "Accountant",
    ]
    monkeypatch.setattr(
        headcount_source._session,
        "get",
        lambda *args, **kwargs: api_response(
            [api_job(str(index), title) for index, title in enumerate(titles)]
        ),
    )

    jobs = headcount_source.extract_headcount_jobs()

    assert jobs["job_title"].tolist() == titles[:-1]


def test_extract_applies_fixed_update_window_to_every_page(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    responses = [
        api_response([api_job("one")], "cursor-2"),
        api_response([api_job("two")]),
    ]
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs["params"])
        return responses.pop(0)

    monkeypatch.setattr(headcount_source._session, "get", get)
    since = datetime(2026, 12, 1, 0, 0, 0, 123456, tzinfo=timezone.utc)
    until = datetime(2026, 12, 2, 0, 0, 0, 987654, tzinfo=timezone.utc)

    jobs = headcount_source.extract_headcount_jobs(
        updated_since=since, updated_until=until
    )

    assert jobs["job_id"].tolist() == ["one", "two"]
    for params in calls:
        assert params["updated_since"] == "2026-12-01T00:00:00Z"
        assert params["updated_until"] == "2026-12-02T00:00:00Z"
        assert params["sort"] == "updated"


def test_extract_budget_counts_pages_before_local_filtering(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    monkeypatch.setattr(headcount_source, "PAGE_SIZE", 2)
    responses = [
        api_response([api_job("one"), api_job("other", "Accountant")], "cursor-2"),
        api_response([api_job("two"), api_job("other-2", "Accountant")], "cursor-3"),
    ]
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs["params"])
        return responses.pop(0)

    monkeypatch.setattr(headcount_source._session, "get", get)

    with pytest.raises(headcount_source.HeadcountRecordBudgetExceeded) as error:
        headcount_source.extract_headcount_jobs(max_api_records=5)

    assert error.value.jobs["job_id"].tolist() == ["one", "two"]
    assert [params["limit"] for params in calls] == [2, 2]
    assert calls[1]["cursor"] == "cursor-2"


def test_extract_logs_fetched_and_accepted_across_pages(monkeypatch, caplog):
    pages = iter([
        {"data": [api_job("one"), api_job("other", "Accountant")], "next_cursor": "next"},
        {"data": [api_job("two"), api_job("other-2", "Accountant")], "next_cursor": None},
    ])
    monkeypatch.setattr(headcount_source, "request_headcount_page", lambda *args: next(pages))

    jobs = headcount_source.extract_headcount_jobs()

    assert jobs["job_id"].tolist() == ["one", "two"]
    assert "fetched_total=4 accepted_total=2 yield_pct=50.00%" in caplog.text


def test_extract_logs_empty_and_partial_runs(monkeypatch, caplog):
    monkeypatch.setattr(
        headcount_source, "request_headcount_page",
        lambda *args: {"data": [], "next_cursor": None},
    )
    headcount_source.extract_headcount_jobs()
    assert "fetched_total=0 accepted_total=0 yield_pct=n/a" in caplog.text
    caplog.clear()

    monkeypatch.setattr(headcount_source, "PAGE_SIZE", 2)
    monkeypatch.setattr(
        headcount_source, "request_headcount_page",
        lambda *args: {
            "data": [api_job("one"), api_job("other", "Accountant")],
            "next_cursor": "next",
        },
    )
    with pytest.raises(headcount_source.HeadcountRecordBudgetExceeded):
        headcount_source.extract_headcount_jobs(max_api_records=2)
    assert "fetched_total=2 accepted_total=1 yield_pct=50.00%" in caplog.text


def test_extract_logs_full_fetched_page_when_limit_stops_processing(monkeypatch, caplog):
    pages = iter([
        {"data": [api_job("one"), api_job("two")], "next_cursor": "next"},
        {"data": [api_job("three"), api_job("four")], "next_cursor": None},
    ])
    monkeypatch.setattr(
        headcount_source, "request_headcount_page",
        lambda *args: next(pages),
    )

    jobs = headcount_source.extract_headcount_jobs(limit=3)

    assert jobs["job_id"].tolist() == ["one", "two", "three"]
    assert "fetched_total=4 accepted_total=3 yield_pct=75.00%" in caplog.text


def test_extract_completes_at_exact_budget_and_rejects_overfull_pages(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    get = MagicMock(return_value=api_response([api_job("one")]))
    monkeypatch.setattr(headcount_source._session, "get", get)

    jobs = headcount_source.extract_headcount_jobs(max_api_records=1)

    assert jobs["job_id"].tolist() == ["one"]
    assert get.call_args.kwargs["params"]["limit"] == 1
    get.return_value = api_response([api_job("one"), api_job("two")])
    with pytest.raises(RuntimeError, match="more records than requested"):
        headcount_source.extract_headcount_jobs(max_api_records=1)


def test_extract_rejects_invalid_budget_before_request(monkeypatch):
    get = MagicMock()
    monkeypatch.setattr(headcount_source._session, "get", get)

    with pytest.raises(ValueError, match="max_api_records"):
        headcount_source.extract_headcount_jobs(max_api_records=0)

    get.assert_not_called()


def test_extract_returns_valid_jobs_around_invalid_job_without_more_requests(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    invalid = api_job("missing-job-id")
    invalid["job_id"] = ""
    get = MagicMock(
        return_value=api_response(
            [api_job("one"), invalid, api_job("two")], "another-page"
        )
    )
    monkeypatch.setattr(headcount_source._session, "get", get)

    with pytest.raises(headcount_source.HeadcountIncompleteExtraction) as error:
        headcount_source.extract_headcount_jobs(max_api_records=50)

    assert "job_id" in str(error.value)
    assert error.value.jobs["job_id"].tolist() == ["one", "two"]
    get.assert_called_once()


@pytest.mark.parametrize("employer_name", [{"state": "unknown"}, None, "   "])
def test_normalize_job_allows_missing_employer_name(employer_name):
    job = api_job("unknown-employer")
    job["employer_name"] = employer_name

    normalized = headcount_source.normalize_job(job)

    assert normalized["job_id"] == "unknown-employer"
    assert normalized["company"] is None


def test_sync_requires_initial_since_and_never_fetches_without_it(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(True,), None, (datetime.now(timezone.utc),)]
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    extract = MagicMock()
    monkeypatch.setattr(headcount_sync, "extract_headcount_jobs", extract)

    with pytest.raises(ValueError, match="first sync requires --since"):
        headcount_sync.sync()

    extract.assert_not_called()
    conn.close.assert_called_once()


def test_sync_replays_overlap_and_commits_checkpoint_after_pipeline(monkeypatch):
    previous = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    until = datetime(2026, 12, 18, 13, tzinfo=timezone.utc)
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [
        (True,),
        (headcount_sync.SYNC_SCOPE, previous),
        (until,),
    ]
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    jobs = pd.DataFrame({"job_id": ["uuid-1"]})
    extract = MagicMock(return_value=jobs)
    pipeline = MagicMock()
    monkeypatch.setattr(headcount_sync, "extract_headcount_jobs", extract)
    monkeypatch.setattr(headcount_sync, "run_pipeline", pipeline)
    http = MagicMock()
    monkeypatch.setattr(headcount_source._session, "get", http)

    headcount_sync.sync()

    extract.assert_called_once_with(
        updated_since=previous - timedelta(hours=1),
        updated_until=until,
        max_api_records=100,
    )
    pipeline.assert_called_once_with(jobs, source="headcountlabs", tech_only=True)
    http.assert_not_called()
    assert conn.commit.call_count == 2
    assert cursor.execute.call_args.args[1] == (
        "headcountlabs", headcount_sync.SYNC_SCOPE, until,
    )


def test_sync_skips_pipeline_and_commits_checkpoint_for_empty_window(monkeypatch):
    until = datetime(2026, 12, 18, 13, tzinfo=timezone.utc)
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(True,), None, (until,)]
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    monkeypatch.setattr(
        headcount_sync, "extract_headcount_jobs", lambda **kwargs: pd.DataFrame()
    )
    pipeline = MagicMock()
    monkeypatch.setattr(headcount_sync, "run_pipeline", pipeline)

    headcount_sync.sync(until - timedelta(days=1))

    pipeline.assert_not_called()
    assert conn.commit.call_count == 2
    assert "INSERT INTO headcount_sync_state" in cursor.execute.call_args.args[0]
    assert cursor.execute.call_args.args[1] == (
        "headcountlabs", headcount_sync.SYNC_SCOPE, until,
    )
    conn.close.assert_called_once()


def test_sync_processes_budgeted_partial_results_without_checkpoint(monkeypatch):
    until = datetime(2026, 12, 18, 13, tzinfo=timezone.utc)
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(True,), None, (until,)]
    jobs = pd.DataFrame({"job_id": ["uuid-1"]})
    extract = MagicMock(
        side_effect=headcount_source.HeadcountRecordBudgetExceeded(jobs, 7)
    )
    pipeline = MagicMock()
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    monkeypatch.setattr(headcount_sync, "extract_headcount_jobs", extract)
    monkeypatch.setattr(headcount_sync, "run_pipeline", pipeline)

    with pytest.raises(headcount_source.HeadcountRecordBudgetExceeded):
        headcount_sync.sync(until - timedelta(days=1), max_records=7)

    assert extract.call_args.kwargs["max_api_records"] == 7
    pipeline.assert_called_once_with(jobs, source="headcountlabs", tech_only=True)
    assert conn.commit.call_count == 1
    assert not any(
        "INSERT INTO headcount_sync_state" in call.args[0]
        for call in cursor.execute.call_args_list
    )
    conn.close.assert_called_once()


def test_sync_skips_pipeline_when_budget_has_no_matching_jobs(monkeypatch):
    until = datetime(2026, 12, 18, 13, tzinfo=timezone.utc)
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(True,), None, (until,)]
    jobs = pd.DataFrame(columns=headcount_source.CANONICAL_COLUMNS)
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    monkeypatch.setattr(
        headcount_sync,
        "extract_headcount_jobs",
        MagicMock(side_effect=headcount_source.HeadcountRecordBudgetExceeded(jobs, 1)),
    )
    pipeline = MagicMock()
    monkeypatch.setattr(headcount_sync, "run_pipeline", pipeline)

    with pytest.raises(headcount_source.HeadcountRecordBudgetExceeded):
        headcount_sync.sync(until - timedelta(days=1), max_records=1)

    pipeline.assert_not_called()
    assert conn.commit.call_count == 1
    assert not any(
        "INSERT INTO headcount_sync_state" in call.args[0]
        for call in cursor.execute.call_args_list
    )


def test_sync_does_not_checkpoint_when_pipeline_fails(monkeypatch):
    until = datetime(2026, 12, 18, 13, tzinfo=timezone.utc)
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(True,), None, (until,)]
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    monkeypatch.setattr(
        headcount_sync, "extract_headcount_jobs",
        lambda **kwargs: pd.DataFrame({"job_id": ["uuid-1"]}),
    )
    monkeypatch.setattr(
        headcount_sync, "run_pipeline", MagicMock(side_effect=RuntimeError("failed"))
    )

    with pytest.raises(RuntimeError, match="failed"):
        headcount_sync.sync(until - timedelta(days=1))

    assert conn.commit.call_count == 1
    assert not any(
        "INSERT INTO headcount_sync_state" in call.args[0]
        for call in cursor.execute.call_args_list
    )
    conn.close.assert_called_once()


def test_sync_catches_up_on_a_backlog_over_several_runs(monkeypatch):
    checkpoint = datetime(2026, 12, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    updates = [checkpoint + timedelta(hours=index) for index in range(1, 240)]
    fetched = set()

    def matching(since, until):
        return {value for value in updates if since <= value <= until}

    def extract(updated_since, updated_until, max_api_records):
        found = matching(updated_since, updated_until)
        assert len(found) < max_api_records
        fetched.update(found)
        return pd.DataFrame()

    monkeypatch.setattr(
        headcount_sync, "count_headcount_jobs",
        lambda since, until: len(matching(since, until)),
    )
    monkeypatch.setattr(headcount_sync, "extract_headcount_jobs", extract)
    runs = 0
    while checkpoint < now:
        runs += 1
        assert runs <= 3
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [
            (True,), (headcount_sync.SYNC_SCOPE, checkpoint), (now,),
        ]
        monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
        headcount_sync.sync()
        saved = cursor.execute.call_args.args[1][2]
        assert saved > checkpoint
        checkpoint = saved

    assert fetched == set(updates)


def test_window_drops_overlap_when_the_overlap_alone_fills_the_budget(monkeypatch):
    checkpoint = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    since = checkpoint - timedelta(hours=1)
    monkeypatch.setattr(
        headcount_sync, "count_headcount_jobs",
        lambda start, end: 500 if start < checkpoint else 10,
    )
    start, end = headcount_sync.choose_window(
        since, checkpoint, checkpoint + timedelta(days=1), 100
    )
    assert start == checkpoint
    assert end > checkpoint


def test_window_reports_a_burst_that_no_window_can_hold(monkeypatch):
    checkpoint = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(headcount_sync, "count_headcount_jobs", lambda start, end: 500)
    with pytest.raises(RuntimeError, match="higher --max-records"):
        headcount_sync.choose_window(
            checkpoint - timedelta(hours=1), checkpoint,
            checkpoint + timedelta(days=1), 100,
        )


def test_network_errors_are_retried_but_api_errors_are_not(monkeypatch):
    naps = []
    monkeypatch.setattr(headcount_sync.time, "sleep", naps.append)
    request = MagicMock(side_effect=[requests.ConnectionError(), requests.Timeout(), 7])
    assert headcount_sync.with_network_retries(request) == 7
    assert naps == list(headcount_sync.NETWORK_RETRY_DELAYS[:2])

    rejected = MagicMock(side_effect=requests.HTTPError("400"))
    with pytest.raises(requests.HTTPError):
        headcount_sync.with_network_retries(rejected)
    rejected.assert_called_once()


@pytest.mark.parametrize("title, expected", [
    ("Senior Back-End Developer", True),
    ("Analytics Engineer", True),
    ("Head of Data, Lead Scientist", True),
    ("Cloud Engineering Lead", True),
    ("Full-Stack Engineer", True),
    ("Data Entry Clerk", False),
    ("Civil Engineer", False),
    ("Security Guard", False),
    ("Airport Engineer", False),
])
def test_requested_title(title, expected):
    assert headcount_source.has_requested_title({"title": title}) is expected


def test_title_query_fits_the_api_limit():
    assert len(headcount_source.TITLE_QUERY) <= 200


def test_job_is_listed_while_headcount_still_counts_it(headcount_server):
    responses, calls, _ = headcount_server
    responses.extend([(200, {"count": 1}, {}), (200, {"count": 0}, {})])
    assert headcount_source.is_headcount_job_listed("job-1") is True
    assert headcount_source.is_headcount_job_listed("job-1") is False
    assert parse_qs(urlsplit(calls[0][0]).query) == {
        "job_id": ["job-1"], "currentness": ["current,uncertain"],
    }


def test_count_sends_the_sync_filters(headcount_server):
    responses, calls, _ = headcount_server
    responses.append((200, {"count": 33}, {}))
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert headcount_source.count_headcount_jobs(since, since + timedelta(days=1)) == 33
    url = urlsplit(calls[0][0])
    assert url.path == "/v1/jobs/count"
    query = parse_qs(url.query)
    assert query["title_advanced"] == [headcount_source.TITLE_QUERY]
    assert query["updated_since"] == ["2026-12-01T00:00:00Z"]
    assert query["updated_until"] == ["2026-12-02T00:00:00Z"]


def test_sync_refuses_changed_scope(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [
        (True,),
        ("old-scope", datetime(2026, 12, 18, tzinfo=timezone.utc)),
        (datetime(2026, 12, 19, tzinfo=timezone.utc),),
    ]
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    extract = MagicMock()
    monkeypatch.setattr(headcount_sync, "extract_headcount_jobs", extract)

    with pytest.raises(RuntimeError, match="scope changed"):
        headcount_sync.sync()

    extract.assert_not_called()


def test_sync_refuses_overlapping_run(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (False,)
    monkeypatch.setattr(headcount_sync, "get_db_connection", lambda: conn)
    extract = MagicMock()
    monkeypatch.setattr(headcount_sync, "extract_headcount_jobs", extract)

    with pytest.raises(RuntimeError, match="already running"):
        headcount_sync.sync()

    extract.assert_not_called()
    conn.close.assert_called_once()


def test_extract_headcount_jobs_honors_limit(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(
        headcount_source._session,
        "get",
        lambda url, **kwargs: (
            calls.append(kwargs) or api_response(
                [api_job("uuid-1"), api_job("uuid-2")],
                "cursor-2",
            )
        ),
    )

    jobs = headcount_source.extract_headcount_jobs(limit=1)

    assert jobs["job_id"].tolist() == ["uuid-1"]
    assert len(calls) == 1
    assert calls[0]["params"]["limit"] == 1


def test_missing_headcount_api_key_fails_before_request(monkeypatch):
    monkeypatch.delenv("HEADCOUNTLABS_API_KEY", raising=False)
    monkeypatch.setattr(
        headcount_source._session,
        "get",
        lambda *args, **kwargs: pytest.fail("API should not be called"),
    )

    with pytest.raises(ValueError, match="HEADCOUNTLABS_API_KEY"):
        headcount_source.extract_headcount_jobs()


def test_raw_loader_preserves_headcount_uuid_and_source(monkeypatch):
    conn = MagicMock()
    records = []
    monkeypatch.setattr(load_raw_jobs, "get_db_connection", lambda: conn)
    monkeypatch.setattr(
        load_raw_jobs,
        "execute_values",
        lambda cursor, sql, values: records.extend(values),
    )

    load_raw_jobs.load_raw_jobs(
        pd.DataFrame(
            [
                {
                    "job_id": "86ba0749-942e-42f2-b9ca-7fcb63b7bcf3",
                    "company": "Example Corp",
                    "job_title": "Data Engineer",
                }
            ]
        ),
        source=headcount_source.SOURCE_NAME,
    )

    assert records[0][:2] == (
        "headcountlabs",
        "86ba0749-942e-42f2-b9ca-7fcb63b7bcf3",
    )


def test_raw_loader_drops_characters_postgres_rejects(monkeypatch):
    records = []
    monkeypatch.setattr(load_raw_jobs, "get_db_connection", MagicMock())
    monkeypatch.setattr(
        load_raw_jobs,
        "execute_values",
        lambda cursor, sql, values: records.extend(values),
    )
    load_raw_jobs.load_raw_jobs(
        pd.DataFrame(
            [
                {
                    "job_id": "uuid-1",
                    "company": "A\x00cme",
                    "job_title": "Engineer 😀",
                    "headcount_payload": {"postings": [{"text": "a\x00b\ud83d c"}]},
                }
            ]
        )
    )

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT %s::jsonb", (records[0][2],))
            saved = cursor.fetchone()[0]
    finally:
        conn.close()
    assert saved["company"] == "Acme"
    assert saved["job_title"] == "Engineer 😀"
    assert saved["headcount_payload"] == {"postings": [{"text": "ab c"}]}


def test_transform_preserves_source_identity(monkeypatch):
    conn = MagicMock()
    transformed_sources = []
    received_sources = []
    raw_data = {
        "company": "Example Corp",
        "job_title": "Senior Data Engineer",
        "descriptions": (
            "Job Schedule\nFull time\n\n"
            "5+ years of data engineering experience"
        ),
        "work_arrangement": "Unknown",
    }

    monkeypatch.setattr(
        transform_jobs,
        "get_pending_jobs",
        lambda external_job_ids, source: (
            received_sources.append(source)
            or [(1, "uuid-1", raw_data, headcount_source.SOURCE_NAME)]
        ),
    )
    monkeypatch.setattr(transform_jobs, "get_db_connection", lambda: conn)
    monkeypatch.setattr(transform_jobs, "get_or_create_company", lambda *args: 1)
    monkeypatch.setattr(
        transform_jobs,
        "parse_work_arrangement",
        lambda description, title=None: "On-site",
    )
    inserted_arguments = []
    monkeypatch.setattr(
        transform_jobs,
        "parse_salary",
        lambda salary: (None, None, None),
    )
    monkeypatch.setattr(transform_jobs, "detect_salary_currency", lambda salary: None)
    monkeypatch.setattr(
        transform_jobs,
        "parse_salary_from_description",
        lambda description: (None, None, None, None),
    )
    monkeypatch.setattr(
        transform_jobs,
        "insert_job",
        lambda *args, source: (
            transformed_sources.append(source),
            inserted_arguments.append(args),
        ),
    )
    monkeypatch.setattr(transform_jobs, "mark_raw_job_processed", lambda *args: None)

    transform_jobs.transform_jobs(source=headcount_source.SOURCE_NAME)

    assert received_sources == ["headcountlabs"]
    assert transformed_sources == ["headcountlabs"]
    assert inserted_arguments[0][9:14] == (
        "On-site",
        None,
        "Full time",
        "Senior",
        5,
    )


def test_transform_jobs_stores_null_company_when_missing(monkeypatch):
    conn = MagicMock()
    raw_data = {
        "company": None,
        "descriptions": "Python backend role.",
        "location": None,
        "salary": None,
        "work_arrangement": None,
        "type": "Full time",
        "job_title": "Backend Developer",
    }
    monkeypatch.setattr(
        transform_jobs,
        "get_pending_jobs",
        lambda external_job_ids, source: [
            (1, "uuid-no-company", raw_data, headcount_source.SOURCE_NAME)
        ],
    )
    monkeypatch.setattr(transform_jobs, "get_db_connection", lambda: conn)
    get_company = MagicMock()
    monkeypatch.setattr(transform_jobs, "get_or_create_company", get_company)
    monkeypatch.setattr(transform_jobs, "delete_stale_technical_skills", lambda *a: None)
    monkeypatch.setattr(transform_jobs, "delete_stale_benefits", lambda *a: None)
    inserted_arguments = []
    monkeypatch.setattr(
        transform_jobs,
        "insert_job",
        lambda *args, source: inserted_arguments.append(args),
    )
    monkeypatch.setattr(transform_jobs, "mark_raw_job_processed", lambda *a: None)

    transform_jobs.transform_jobs(source=headcount_source.SOURCE_NAME)

    get_company.assert_not_called()
    assert inserted_arguments[0][4] is None
