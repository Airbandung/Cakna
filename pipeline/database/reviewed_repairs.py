import csv
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Union

from transformation.salary_parser import detect_salary_currency, parse_salary


@dataclass(frozen=True)
class LocationRepairRow:
    decision: str
    raw_location: str
    job_count: int
    location_ids: int
    current_states: str
    proposed_state: str

    @classmethod
    def from_mapping(cls, row: Mapping[str, str]) -> "LocationRepairRow":
        decision = row["review_decision"].strip().upper()
        if decision == "SKIP":
            return cls(decision, row["raw_location"].strip(), 0, 0, "", "")
        return cls(
            decision=decision,
            raw_location=row["raw_location"].strip(),
            job_count=int(row["job_count"]),
            location_ids=int(row["location_ids"]),
            current_states=row["current_states"] or "",
            proposed_state=row["proposed_state"].strip(),
        )


@dataclass(frozen=True)
class SalaryRepairRow:
    decision: str
    source: str
    external_job_id: str
    source_salary: str
    original_min: Decimal
    original_max: Decimal
    proposed_min: Decimal
    proposed_max: Decimal
    proposed_currency: str

    @classmethod
    def from_mapping(cls, row: Mapping[str, str]) -> "SalaryRepairRow":
        decision = row["review_decision"].strip().upper()
        if decision == "SKIP":
            return cls(
                decision=decision,
                source=row["source"].strip(),
                external_job_id=row["external_job_id"].strip(),
                source_salary=row["source_salary"].strip(),
                original_min=Decimal("0"),
                original_max=Decimal("0"),
                proposed_min=Decimal("0"),
                proposed_max=Decimal("0"),
                proposed_currency="",
            )
        return cls(
            decision=decision,
            source=row["source"].strip(),
            external_job_id=row["external_job_id"].strip(),
            source_salary=row["source_salary"].strip(),
            original_min=Decimal(row["original_min"]),
            original_max=Decimal(row["original_max"]),
            proposed_min=Decimal(row["proposed_min"]),
            proposed_max=Decimal(row["proposed_max"]),
            proposed_currency=row["proposed_currency"].strip(),
        )


def read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as review_file:
        rows = list(csv.DictReader(review_file))
    if not rows:
        raise ValueError(f"Review file is empty: {path}")
    return rows


LocationRow = Union[LocationRepairRow, Mapping[str, str]]
SalaryRow = Union[SalaryRepairRow, Mapping[str, str]]


def _location_row(row: LocationRow) -> LocationRepairRow:
    if isinstance(row, LocationRepairRow):
        return row
    return LocationRepairRow.from_mapping(row)


def _salary_row(row: SalaryRow) -> SalaryRepairRow:
    if isinstance(row, SalaryRepairRow):
        return row
    return SalaryRepairRow.from_mapping(row)


def review_location_repairs(
    cursor: Any,
    rows: Iterable[LocationRow],
) -> int:
    updated = 0
    for raw_row in rows:
        row = _location_row(raw_row)
        if row.decision == "SKIP":
            continue
        if row.decision != "APPROVE":
            raise ValueError(
                f"Invalid location decision for {row.raw_location!r}: "
                f"{row.decision!r}"
            )
        if not row.raw_location or not row.proposed_state:
            raise ValueError("Approved location row is missing its mapping.")

        cursor.execute(
            """
            SELECT name
            FROM malaysia_geo_reference
            WHERE type = 'STATE'
              AND country = 'Malaysia'
              AND LOWER(name) = LOWER(%s)
            """,
            (row.proposed_state,),
        )
        canonical_state = cursor.fetchone()
        if canonical_state is None:
            raise ValueError(
                f"Proposed state is not in the Malaysian state reference: "
                f"{row.proposed_state!r}"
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
            (row.raw_location,),
        )
        job_rows = cursor.fetchall()
        location_states = {
            location_id: state
            for _, location_id, state in job_rows
        }
        if len(job_rows) != row.job_count:
            raise RuntimeError(
                f"Job count changed for location {row.raw_location!r}; "
                "review is stale."
            )
        if len(location_states) != row.location_ids:
            raise RuntimeError(
                f"Location count changed for {row.raw_location!r}; review is stale."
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
                (location_ids, row.raw_location),
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(
                    f"Location rows for {row.raw_location!r} are shared with "
                    "other source locations; refusing an unsafe update."
                )

        expected_states = {
            value.strip()
            for value in row.current_states.split(";")
            if value.strip()
        }
        actual_states = {
            state if state is not None else "[missing]"
            for state in location_states.values()
        }
        if actual_states != expected_states and actual_states != {proposed_state}:
            raise RuntimeError(
                f"Current state changed for {row.raw_location!r}; review is stale."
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


def review_salary_repairs(
    cursor: Any,
    baseline_cursor: Any,
    rows: Iterable[SalaryRow],
) -> int:
    updated = 0
    for raw_row in rows:
        row = _salary_row(raw_row)
        if row.decision == "SKIP":
            continue
        if row.decision != "RESTORE":
            raise ValueError(
                f"Invalid salary decision for {row.external_job_id}: "
                f"{row.decision!r}"
            )

        parsed_min, parsed_max, parsed_period = parse_salary(row.source_salary)
        currency = detect_salary_currency(row.source_salary)
        if (
            parsed_min is None
            or parsed_max is None
            or parsed_min > parsed_max
            or currency is None
        ):
            raise ValueError(
                f"Salary candidate is no longer safely parseable: "
                f"{row.external_job_id}"
            )
        if (
            row.proposed_min != Decimal(str(parsed_min))
            or row.proposed_max != Decimal(str(parsed_max))
            or row.proposed_currency != currency
        ):
            raise RuntimeError(
                f"Parser output changed for salary candidate "
                f"{row.external_job_id}; review is stale."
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
            (row.source, row.external_job_id),
        )
        baseline = baseline_cursor.fetchone()
        if (
            baseline is None
            or baseline[0] != row.source_salary
            or baseline[1] is None
            or baseline[2] is None
            or baseline[1] <= baseline[2]
            or row.original_min != Decimal(str(baseline[1]))
            or row.original_max != Decimal(str(baseline[2]))
        ):
            raise RuntimeError(
                f"Original salary does not match the reviewed backup for "
                f"{row.external_job_id}; refusing to restore."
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
            (row.source, row.external_job_id),
        )
        current = cursor.fetchone()
        if current is None or current[1] != row.source_salary:
            raise RuntimeError(
                f"Current source salary changed for "
                f"{row.external_job_id}; review is stale."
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
                f"{row.external_job_id}; refusing to overwrite it."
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


def refresh_state_summary(cursor: Any) -> None:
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
