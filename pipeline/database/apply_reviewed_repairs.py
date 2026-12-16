import argparse
import csv
import os
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

import psycopg2
from dotenv import load_dotenv

from transformation.salary_parser import (
    detect_salary_currency,
    parse_salary,
)

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOCATION_REVIEW = (
    PROJECT_ROOT
    / "data"
    / "review"
    / "location_repair_candidates_2026-12-16.csv"
)
SALARY_REVIEW = (
    PROJECT_ROOT
    / "data"
    / "review"
    / "salary_repair_candidates_2026-12-16.csv"
)


def _read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as review_file:
        rows = list(csv.DictReader(review_file))
    if not rows:
        raise ValueError(f"Review file is empty: {path}")
    return rows


def _connect(database: str) -> psycopg2.extensions.connection:
    return psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database=database,
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
    )


def _review_location_repairs(
    cursor: Any,
    rows: List[Dict[str, str]],
) -> int:
    updated = 0
    for row in rows:
        decision = row["review_decision"].strip().upper()
        if decision == "SKIP":
            continue
        if decision != "APPROVE":
            raise ValueError(
                f"Invalid location decision for {row['raw_location']!r}: "
                f"{decision!r}"
            )

        raw_location = row["raw_location"]
        proposed_state = row["proposed_state"]
        if not raw_location or not proposed_state:
            raise ValueError("Approved location row is missing its mapping.")

        cursor.execute(
            """
            SELECT name
            FROM malaysia_geo_reference
            WHERE type = 'STATE'
              AND country = 'Malaysia'
              AND LOWER(name) = LOWER(%s)
            """,
            (proposed_state,),
        )
        canonical_state = cursor.fetchone()
        if canonical_state is None:
            raise ValueError(
                f"Proposed state is not in the Malaysian state reference: "
                f"{proposed_state!r}"
            )
        proposed_state = canonical_state[0]

        cursor.execute(
            """
            SELECT j.job_id, l.location_id, l.state
            FROM jobs j
            JOIN raw_jobs r ON r.raw_job_id = j.raw_job_id
            JOIN locations l ON l.location_id = j.location_id
            WHERE r.raw_data ->> 'location' = %s
            ORDER BY j.job_id
            FOR UPDATE OF j, l
            """,
            (raw_location,),
        )
        job_rows = cursor.fetchall()
        location_states = {
            location_id: state
            for _, location_id, state in job_rows
        }
        expected_job_count = int(row["job_count"])
        expected_location_count = int(row["location_ids"])
        if len(job_rows) != expected_job_count:
            raise RuntimeError(
                f"Job count changed for location {raw_location!r}; "
                "review is stale."
            )
        if len(location_states) != expected_location_count:
            raise RuntimeError(
                f"Location count changed for {raw_location!r}; review is stale."
            )

        location_ids = list(location_states)
        if location_ids:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM jobs j
                    JOIN raw_jobs r ON r.raw_job_id = j.raw_job_id
                    WHERE j.location_id = ANY(%s)
                      AND r.raw_data ->> 'location' IS DISTINCT FROM %s
                )
                """,
                (location_ids, raw_location),
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(
                    f"Location rows for {raw_location!r} are shared with "
                    "other source locations; refusing an unsafe update."
                )

        expected_states = {
            value.strip()
            for value in (row["current_states"] or "").split(";")
            if value.strip()
        }
        actual_states = {
            state if state is not None else "[missing]"
            for state in location_states.values()
        }
        if actual_states != expected_states and actual_states != {
            proposed_state
        }:
            raise RuntimeError(
                f"Current state changed for {raw_location!r}; review is stale."
            )

        if location_ids:
            cursor.execute(
                """
                UPDATE locations
                SET state = %s
                WHERE location_id = ANY(%s)
                  AND state IS DISTINCT FROM %s
                """,
                (proposed_state, location_ids, proposed_state),
            )
            updated += cursor.rowcount
    return updated


def _review_salary_repairs(
    cursor: Any,
    baseline_cursor: Any,
    rows: List[Dict[str, str]],
) -> int:
    updated = 0
    for row in rows:
        decision = row["review_decision"].strip().upper()
        if decision == "SKIP":
            continue
        if decision != "RESTORE":
            raise ValueError(
                f"Invalid salary decision for {row['external_job_id']}: "
                f"{decision!r}"
            )

        source = row["source"]
        external_job_id = row["external_job_id"]
        source_salary = row["source_salary"]
        parsed_min, parsed_max, parsed_period = parse_salary(source_salary)
        currency = detect_salary_currency(source_salary)
        if (
            parsed_min is None
            or parsed_max is None
            or parsed_min > parsed_max
            or currency is None
        ):
            raise ValueError(
                f"Salary candidate is no longer safely parseable: "
                f"{external_job_id}"
            )
        if (
            Decimal(row["proposed_min"]) != Decimal(str(parsed_min))
            or Decimal(row["proposed_max"]) != Decimal(str(parsed_max))
            or row["proposed_currency"] != currency
        ):
            raise RuntimeError(
                f"Parser output changed for salary candidate {external_job_id}; "
                "review is stale."
            )

        baseline_cursor.execute(
            """
            SELECT
                r.raw_data ->> 'salary',
                j.salary_min,
                j.salary_max
            FROM jobs j
            JOIN raw_jobs r ON r.raw_job_id = j.raw_job_id
            WHERE j.source = %s
              AND j.external_job_id = %s
            """,
            (source, external_job_id),
        )
        baseline = baseline_cursor.fetchone()
        if (
            baseline is None
            or baseline[0] != source_salary
            or baseline[1] is None
            or baseline[2] is None
            or baseline[1] <= baseline[2]
            or Decimal(row["original_min"]) != Decimal(str(baseline[1]))
            or Decimal(row["original_max"]) != Decimal(str(baseline[2]))
        ):
            raise RuntimeError(
                f"Original salary does not match the reviewed backup for "
                f"{external_job_id}; refusing to restore."
            )

        cursor.execute(
            """
            SELECT j.job_id, r.raw_data ->> 'salary',
                   j.salary_min, j.salary_max, j.salary_currency
            FROM jobs j
            JOIN raw_jobs r ON r.raw_job_id = j.raw_job_id
            WHERE j.source = %s
              AND j.external_job_id = %s
            FOR UPDATE OF j
            """,
            (source, external_job_id),
        )
        current = cursor.fetchone()
        if current is None or current[1] != source_salary:
            raise RuntimeError(
                f"Current source salary changed for {external_job_id}; "
                "review is stale."
            )
        job_id, _, current_min, current_max, current_currency = current
        already_restored = (
            current_min is not None
            and current_max is not None
            and Decimal(str(current_min)) == Decimal(str(parsed_min))
            and Decimal(str(current_max)) == Decimal(str(parsed_max))
            and current_currency == currency
        )
        if already_restored:
            continue
        if current_min is not None or current_max is not None:
            raise RuntimeError(
                f"Current salary is already populated differently for "
                f"{external_job_id}; refusing to overwrite it."
            )

        cursor.execute(
            """
            UPDATE jobs
            SET salary_min = %s,
                salary_max = %s,
                salary_period = COALESCE(%s, salary_period),
                salary_currency = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE job_id = %s
            """,
            (parsed_min, parsed_max, parsed_period, currency, job_id),
        )
        updated += cursor.rowcount
    return updated


def _refresh_state_summary(cursor: Any) -> None:
    cursor.execute("DELETE FROM state_job_summary")
    cursor.execute(
        """
        INSERT INTO state_job_summary (state, total_jobs)
        SELECT state_geo.name, COUNT(j.job_id)::integer
        FROM malaysia_geo_reference state_geo
        LEFT JOIN locations l
            ON LOWER(l.state) = LOWER(state_geo.name)
        LEFT JOIN jobs j ON j.location_id = l.location_id
        WHERE state_geo.type = 'STATE'
          AND state_geo.country = 'Malaysia'
        GROUP BY state_geo.geo_id, state_geo.name
        """
    )
    cursor.execute("SELECT COUNT(*) FROM state_job_summary")
    if cursor.fetchone()[0] != 16:
        raise RuntimeError("Expected 16 canonical Malaysian state summaries.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate or apply reviewed location and salary repairs."
    )
    parser.add_argument("--target-database", required=True)
    parser.add_argument("--baseline-database", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Commit changes; without this flag, validate and roll back.",
    )
    parser.add_argument(
        "--confirm-live",
        help="Must exactly match --target-database when applying changes.",
    )
    args = parser.parse_args()

    if args.apply and args.confirm_live != args.target_database:
        parser.error(
            "For --apply, --confirm-live must exactly match "
            "--target-database."
        )
    if args.target_database == args.baseline_database:
        parser.error("The target and baseline databases must be different.")

    locations = _read_csv(LOCATION_REVIEW)
    salaries = _read_csv(SALARY_REVIEW)
    target = _connect(args.target_database)
    try:
        baseline = _connect(args.baseline_database)
        try:
            with target:
                with target.cursor() as cursor, baseline.cursor() as baseline_cursor:
                    location_updates = _review_location_repairs(cursor, locations)
                    salary_updates = _review_salary_repairs(
                        cursor,
                        baseline_cursor,
                        salaries,
                    )
                    _refresh_state_summary(cursor)
                    if not args.apply:
                        target.rollback()
        finally:
            baseline.close()
        if args.apply:
            print(
                f"Applied {location_updates} location updates and "
                f"{salary_updates} salary updates to {args.target_database}."
            )
        else:
            print(
                f"Validated {location_updates} location updates and "
                f"{salary_updates} salary updates for {args.target_database}; "
                "no changes committed."
            )
    finally:
        target.close()


if __name__ == "__main__":
    main()
