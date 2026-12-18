from unittest.mock import MagicMock

import pandas as pd
import pytest

from ingestion import load_raw_jobs
from ingestion.sources import headcount_source
from transformation import transform_jobs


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

    monkeypatch.setattr(headcount_source.requests, "get", get)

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
    expected_query = (
        '"data engineer" OR "software engineer" OR "backend developer"'
    )
    assert calls[0][1]["params"] == {
        "country": "MY",
        "title_advanced": expected_query,
        "limit": headcount_source.PAGE_SIZE,
    }
    assert calls[1][1]["params"] == {
        "country": "MY",
        "title_advanced": expected_query,
        "limit": headcount_source.PAGE_SIZE,
        "cursor": "cursor-2",
    }
    assert all(call[1]["timeout"] == 30 for call in calls)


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


def test_extract_headcount_jobs_honors_limit(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(
        headcount_source.requests,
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
        headcount_source.requests,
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


def test_transform_preserves_source_identity(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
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
        lambda description: "On-site",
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
