from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

import main
from ingestion import load_raw_jobs
from ingestion.sources import kaggle_source
from ingestion.sources import headcount_source
from ingestion.sources.headcount_source import HeadcountRecordBudgetExceeded


FIXTURE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "smoke_jobs.csv"
)


def test_csv_input_respects_limit(monkeypatch):
    received = []
    monkeypatch.setattr(
        main,
        "run_pipeline",
        lambda df, reprocess=False, source="jobstreet_kaggle", tech_only=False: received.append(
            (df, reprocess, source)
        ),
    )

    main.main(
        [
            "--input-csv",
            str(FIXTURE_PATH),
            "--limit",
            "2",
        ]
    )

    assert len(received) == 1
    assert received[0][0]["job_id"].tolist() == [990009901, 990000002]
    assert received[0][1] is False
    assert received[0][2] == "jobstreet_kaggle"


def test_kaggle_source_reads_only_requested_rows(tmp_path, monkeypatch):
    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir()
    pd.DataFrame({"job_id": [1, 2, 3]}).to_csv(
        dataset_dir / "jobs.csv",
        index=False,
    )
    monkeypatch.setattr(
        kaggle_source.kagglehub,
        "dataset_download",
        lambda dataset: str(dataset_dir),
    )

    jobs = kaggle_source.extract_jobstreet_jobs(limit=2)

    assert jobs["job_id"].tolist() == [1, 2]


def test_kaggle_limit_is_passed_from_cli(monkeypatch):
    received = []
    monkeypatch.setattr(
        main,
        "extract_jobstreet_jobs",
        lambda limit=None: pd.DataFrame({"job_id": range(limit)}),
    )
    monkeypatch.setattr(
        main,
        "run_pipeline",
        lambda df, reprocess=False, source="jobstreet_kaggle", tech_only=False: received.append(
            (df, reprocess, source)
        ),
    )

    main.main(["--source", "jobstreet_kaggle", "--limit", "2"])

    assert len(received) == 1
    assert received[0][0]["job_id"].tolist() == [0, 1]
    assert received[0][1] is False
    assert received[0][2] == "jobstreet_kaggle"


@pytest.mark.parametrize("source_args", [[], ["--source", "headcountlabs"]])
def test_headcount_is_the_default_source(source_args, monkeypatch):
    received = []
    monkeypatch.setattr(
        main,
        "extract_headcount_jobs",
        lambda limit=None: pd.DataFrame({"job_id": ["headcount-id"]}),
    )
    monkeypatch.setattr(
        main,
        "run_pipeline",
        lambda df, reprocess=False, source="jobstreet_kaggle", tech_only=False: received.append(
            (df, source)
        ),
    )

    main.main([*source_args, "--limit", "3"])

    assert received[0][0]["job_id"].tolist() == ["headcount-id"]
    assert received[0][1] == "headcountlabs"


def test_headcount_budget_saves_partial_results_and_reports_incomplete(monkeypatch):
    jobs = pd.DataFrame({"job_id": ["headcount-id"]})
    extract = MagicMock(side_effect=HeadcountRecordBudgetExceeded(jobs, 100))
    pipeline = MagicMock()
    monkeypatch.setattr(main, "extract_headcount_jobs", extract)
    monkeypatch.setattr(main, "run_pipeline", pipeline)

    with pytest.raises(HeadcountRecordBudgetExceeded):
        main.main(["--source", "headcountlabs", "--max-api-records", "100"])

    extract.assert_called_once_with(max_api_records=100)
    pipeline.assert_called_once_with(
        jobs, reprocess=False, source="headcountlabs", tech_only=False
    )


def test_headcount_budget_passes_complete_results(monkeypatch):
    jobs = pd.DataFrame({"job_id": ["headcount-id"]})
    extract = MagicMock(return_value=jobs)
    pipeline = MagicMock()
    monkeypatch.setattr(main, "extract_headcount_jobs", extract)
    monkeypatch.setattr(main, "run_pipeline", pipeline)

    main.main(["--source", "headcountlabs", "--max-api-records", "100"])

    extract.assert_called_once_with(max_api_records=100)
    pipeline.assert_called_once_with(
        jobs, reprocess=False, source="headcountlabs", tech_only=False
    )


def test_headcount_budget_saves_valid_jobs_when_normalization_fails(monkeypatch):
    monkeypatch.setenv("HEADCOUNTLABS_API_KEY", "test-key")
    response = MagicMock()
    response.json.return_value = {
        "data": [
            {"job_id": "", "title": "Data Engineer", "employer_name": "Example"},
            {"job_id": "valid", "title": "Data Engineer", "employer_name": "Example"},
        ],
        "next_cursor": None,
    }
    monkeypatch.setattr(headcount_source._session, "get", MagicMock(return_value=response))
    pipeline = MagicMock()
    monkeypatch.setattr(main, "run_pipeline", pipeline)

    with pytest.raises(headcount_source.HeadcountIncompleteExtraction, match="job_id"):
        main.main(["--source", "headcountlabs", "--max-api-records", "100"])

    assert pipeline.call_args.args[0]["job_id"].tolist() == ["valid"]


@pytest.mark.parametrize(
    "args",
    [
        ["--source", "jobstreet_kaggle", "--max-api-records", "100"],
        ["--source", "headcountlabs", "--max-api-records", "100", "--limit", "1"],
        ["--source", "headcountlabs", "--max-api-records", "100", "--input-csv", "x"],
    ],
)
def test_headcount_budget_rejects_incompatible_inputs(args, monkeypatch):
    extract = MagicMock()
    monkeypatch.setattr(main, "extract_headcount_jobs", extract)
    with pytest.raises(SystemExit):
        main.main(args)
    extract.assert_not_called()


def test_reprocess_flag_is_passed_to_pipeline(monkeypatch):
    received = []

    def capture_pipeline(df, reprocess=False, source="jobstreet_kaggle", tech_only=False):
        received.append((reprocess, source))

    monkeypatch.setattr(main, "run_pipeline", capture_pipeline)

    main.main(
        [
            "--input-csv",
            str(FIXTURE_PATH),
            "--limit",
            "1",
            "--reprocess",
        ]
    )

    assert received == [(True, "jobstreet_kaggle")]


def test_limit_must_be_positive():
    with pytest.raises(SystemExit) as exc_info:
        main.main(["--limit", "0"])

    assert exc_info.value.code == 2


def test_conflicting_input_ids_fail_before_loading(monkeypatch):
    def unexpected_connection():
        pytest.fail("Conflicting input must be rejected before connecting")

    monkeypatch.setattr(load_raw_jobs, "get_db_connection", unexpected_connection)
    jobs = pd.DataFrame(
        [
            {"job_id": 123, "company": "Example A", "job_title": "Data Analyst"},
            {"job_id": 123, "company": "Example A", "job_title": "Cloud Engineer"},
        ]
    )

    with pytest.raises(ValueError, match="Conflicting input records for job ID 123"):
        load_raw_jobs.load_raw_jobs(jobs)


def test_missing_required_columns_fail_before_loading(monkeypatch):
    def unexpected_connection():
        pytest.fail("Invalid input must be rejected before connecting")

    monkeypatch.setattr(load_raw_jobs, "get_db_connection", unexpected_connection)

    with pytest.raises(
        ValueError,
        match="Input CSV is missing required columns: company, job_title",
    ):
        load_raw_jobs.load_raw_jobs(pd.DataFrame({"job_id": [123]}))


def test_missing_catalog_stops_pipeline_before_loading(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ("skill_aliases", None, None, None, None)
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    load = MagicMock()
    monkeypatch.setattr(main, "load_raw_jobs", load)

    with pytest.raises(RuntimeError, match="Enrichment catalogs are missing"):
        main.run_pipeline(pd.DataFrame({"job_id": [123]}))

    load.assert_not_called()
    assert conn.close.call_count == 2
