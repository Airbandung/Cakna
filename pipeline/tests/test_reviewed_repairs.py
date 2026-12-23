import os
import sys
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from psycopg2.extras import Json

from database import apply_reviewed_repairs
from database.apply_reviewed_repairs import _review_location_repairs
from database.connection import get_db_connection
from database.reviewed_repairs import (
    LocationRepairRow,
    SalaryRepairRow,
    read_csv,
    review_salary_repairs,
)


class FakeCursor:
    def __init__(self, fetchone_results=None, rowcount=0):
        self.fetchone_results = iter(fetchone_results or [])
        self.fetchall_result = []
        self.rowcount = rowcount
        self.executions = []

    def execute(self, query, params=None):
        self.executions.append((query, params))

    def fetchone(self):
        return next(self.fetchone_results)

    def fetchall(self):
        return self.fetchall_result


@pytest.mark.parametrize("custom_paths", [False, True])
def test_repair_cli_uses_review_paths_and_rolls_back(
    monkeypatch, tmp_path, custom_paths
):
    argv = [
        "apply_reviewed_repairs", "--target-database", "target",
        "--baseline-database", "baseline",
    ]
    location = tmp_path / "locations.csv"
    salary = tmp_path / "salaries.csv"
    if custom_paths:
        argv.extend(["--location-review", str(location), "--salary-review", str(salary)])
    else:
        location = apply_reviewed_repairs.LOCATION_REVIEW
        salary = apply_reviewed_repairs.SALARY_REVIEW

    read_csv_mock = MagicMock(side_effect=[["locations"], ["salaries"]])
    target, baseline = MagicMock(), MagicMock()
    connect_mock = MagicMock(side_effect=[target, baseline])
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(apply_reviewed_repairs, "_read_csv", read_csv_mock)
    monkeypatch.setattr(apply_reviewed_repairs, "_connect", connect_mock)
    monkeypatch.setattr(apply_reviewed_repairs, "_review_location_repairs", MagicMock(return_value=1))
    monkeypatch.setattr(apply_reviewed_repairs, "_review_salary_repairs", MagicMock(return_value=2))
    monkeypatch.setattr(apply_reviewed_repairs, "_refresh_state_summary", MagicMock())

    apply_reviewed_repairs.main()

    assert [call.args[0] for call in read_csv_mock.call_args_list] == [location, salary]
    target.rollback.assert_called_once_with()
    target.close.assert_called_once_with()
    baseline.close.assert_called_once_with()


def test_location_repair_row_skips_missing_mapping_fields():
    row = LocationRepairRow.from_mapping({
        "review_decision": "skip",
        "raw_location": "  Unknown location  ",
    })
    cursor = FakeCursor()

    assert row.raw_location == "Unknown location"
    assert row.job_count == 0
    assert _review_location_repairs(cursor, [row]) == 0
    assert cursor.executions == []


def test_salary_repair_row_skips_missing_mapping_fields():
    row = SalaryRepairRow.from_mapping({
        "review_decision": "skip",
        "source": "jobstreet_kaggle",
        "external_job_id": "123",
        "source_salary": "RM 7000",
    })

    cursor = FakeCursor()
    assert row.decision == "SKIP"
    assert review_salary_repairs(cursor, cursor, [row]) == 0
    assert cursor.executions == []


def test_read_csv_rejects_empty_file(tmp_path):
    review_file = tmp_path / "empty.csv"
    review_file.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="Review file is empty"):
        read_csv(review_file)


def test_salary_repair_restores_currently_empty_salary():
    row = SalaryRepairRow(
        decision="RESTORE",
        source="jobstreet_kaggle",
        external_job_id="74018456",
        source_salary="RM 7000 - RM 11 000",
        original_min=Decimal("7000"),
        original_max=Decimal("11"),
        proposed_min=Decimal("7000"),
        proposed_max=Decimal("11000"),
        proposed_currency="MYR",
    )
    baseline_cursor = FakeCursor([
        ("RM 7000 - RM 11 000", 7000, 11),
    ])
    target_cursor = FakeCursor(
        [
            (1, "RM 7000 - RM 11 000", None, None, None),
        ],
        rowcount=1,
    )

    assert review_salary_repairs(target_cursor, baseline_cursor, [row]) == 1
    update_params = target_cursor.executions[-1][1]
    assert update_params == (7000, 11000, None, "MYR", 1)


@pytest.mark.parametrize("other_location", [None, "Another source location"])
def test_location_repair_rejects_shared_location(other_location):
    assert os.getenv("DB_NAME") == "job_market_smoke"
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO malaysia_geo_reference (name, type, country)
                VALUES ('Review test state', 'STATE', 'Malaysia')
                """
            )
            cursor.execute(
                "INSERT INTO locations (city) VALUES (%s) RETURNING location_id",
                ("Review test city",),
            )
            location_id = cursor.fetchone()[0]
            for external_id, raw_location in (
                ("review-1", "Reviewed source location"),
                ("review-2", other_location),
            ):
                cursor.execute(
                    """
                    INSERT INTO raw_jobs (source, external_job_id, raw_data)
                    VALUES (%s, %s, %s) RETURNING raw_job_id
                    """,
                    ("review-test", external_id, Json({"location": raw_location})),
                )
                raw_job_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO jobs
                        (raw_job_id, source, external_job_id, location_id, title)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (raw_job_id, "review-test", external_id, location_id, "Test"),
                )

            review = {
                "review_decision": "APPROVE",
                "raw_location": "Reviewed source location",
                "proposed_state": "Review test state",
                "job_count": "1",
                "location_ids": "1",
                "current_states": "[missing]",
            }
            with pytest.raises(RuntimeError, match="shared with other source locations"):
                _review_location_repairs(cursor, [review])
            cursor.execute(
                "SELECT state FROM locations WHERE location_id = %s",
                (location_id,),
            )
            assert cursor.fetchone()[0] is None
    finally:
        conn.rollback()
        conn.close()
