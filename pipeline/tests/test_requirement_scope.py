import os

import pytest

from database.connection import get_db_connection
from enrichment import extract_requirements


class UncommittedConnection:
    """Let the extractor use a real connection without committing or closing it."""

    def __init__(self, conn) -> None:
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def cursor(self):
        return self.conn.cursor()

    def close(self) -> None:
        pass


def _insert_job(cursor, external_id: str, title: str) -> int:
    cursor.execute(
        "INSERT INTO raw_jobs (source, external_job_id, raw_data) "
        "VALUES ('requirement_scope_test', %s, '{}') RETURNING raw_job_id",
        (external_id,),
    )
    raw_job_id = cursor.fetchone()[0]
    cursor.execute(
        "INSERT INTO jobs (raw_job_id, source, external_job_id, title, description, url) "
        "VALUES (%s, 'requirement_scope_test', %s, %s, 'English is required.', "
        "'https://example.com/same-ad') "
        "RETURNING job_id",
        (raw_job_id, external_id, title),
    )
    job_id = cursor.fetchone()[0]
    cursor.execute(
        "INSERT INTO job_requirements VALUES "
        "(%s, 'language', 'Stale', 'required', 'stale evidence')",
        (job_id,),
    )
    return job_id


@pytest.mark.parametrize(
    ("tech_only", "expected_other"), [(True, ["Stale"]), (False, ["English"])]
)
def test_tech_only_keeps_requirements_of_other_jobs(
    monkeypatch, tech_only: bool, expected_other: list
) -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            tech_id = _insert_job(cursor, "tech", "Software Engineer")
            duplicate_id = _insert_job(cursor, "tech-copy", "Software Engineer")
            other_id = _insert_job(cursor, "other", "Chef")
            cursor.execute(
                "INSERT INTO job_role_mapping (job_id, role_id, role_type, confidence) "
                "SELECT unnest(%s), role_id, 'primary', 1.0 FROM job_roles "
                "WHERE name = 'Software Engineer'",
                ([tech_id, duplicate_id],),
            )
            assert cursor.rowcount == 2

            monkeypatch.setattr(
                extract_requirements,
                "get_db_connection",
                lambda: UncommittedConnection(conn),
            )
            extract_requirements.extract_job_requirements(tech_only=tech_only)

            def values(job_id: int) -> list:
                cursor.execute(
                    "SELECT requirement_value FROM job_requirements WHERE job_id = %s",
                    (job_id,),
                )
                return [row[0] for row in cursor.fetchall()]

            assert values(tech_id) == ["English"]
            # The API may show either copy of an ad, so both need requirements.
            assert values(duplicate_id) == ["English"]
            assert values(other_id) == expected_other
    finally:
        conn.rollback()
        conn.close()
