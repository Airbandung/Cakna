"""Fix saved locations and salaries using CSV files that a person has checked.

By default this is a trial run: nothing is saved unless --apply is given.
"""

import argparse
import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

from database.reviewed_repairs import (
    read_csv,
    review_location_repairs,
    review_salary_repairs,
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


_read_csv = read_csv
_review_location_repairs = review_location_repairs
_review_salary_repairs = review_salary_repairs


def _connect(database: str) -> psycopg2.extensions.connection:
    """Connect to one named database, since this script compares two."""
    return psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database=database,
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
    )




def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate or apply reviewed location and salary repairs."
    )
    parser.add_argument("--target-database", required=True)
    parser.add_argument("--baseline-database", required=True)
    parser.add_argument(
        "--location-review",
        type=Path,
        default=LOCATION_REVIEW,
        help="Path to the reviewed location CSV.",
    )
    parser.add_argument(
        "--salary-review",
        type=Path,
        default=SALARY_REVIEW,
        help="Path to the reviewed salary CSV.",
    )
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

    locations = _read_csv(args.location_review)
    salaries = _read_csv(args.salary_review)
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
