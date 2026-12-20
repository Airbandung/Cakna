from unittest.mock import MagicMock

import pytest

from transformation.job_details_parser import (
    parse_employment_type,
    parse_required_experience_years,
    parse_seniority_level,
)
from transformation.transform_jobs import insert_job


@pytest.mark.parametrize(
    ("title", "description", "source_value", "expected"),
    [
        ("Software Engineer", "Job Schedule\nFull time", None, "Full time"),
        ("Data Engineer Intern", "", None, "Internship"),
        ("Engineer", "Job Schedule: Part time", None, "Part time"),
        ("Engineer", "Job Schedule\nFull time", "Contract", "Contract"),
        ("Engineer", "", "Unknown", None),
    ],
)
def test_parse_employment_type(title, description, source_value, expected):
    assert parse_employment_type(title, description, source_value) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Senior Software Engineer", "Senior"),
        ("Data Engineer Intern", "Intern"),
        ("Software Engineer 2", None),
    ],
)
def test_parse_seniority_level(title, expected):
    assert parse_seniority_level(title) == expected


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("3-5 years of related experience", 3),
        ("5+ years of software engineering experience", 5),
        ("Minimum 2 years of hands-on software development experiences", 2),
        ("2–3 years of related experience", 2),
        ("Minimum 3-9 years of experience", None),
        ("45 years of industry history; no experience requirement", None),
        ("2-3 years of experience and 5+ years of leadership experience", None),
    ],
)
def test_parse_required_experience_years(description, expected):
    assert parse_required_experience_years(description) == expected


def test_insert_job_persists_parsed_fields():
    cursor = MagicMock()
    cursor.fetchone.return_value = (42,)

    job_id = insert_job(
        cursor,
        1,
        "external-1",
        {
            "job_title": "Senior Engineer",
            "descriptions": "5+ years experience",
            "url": "https://example.com/jobs/external-1",
        },
        2,
        3,
        None,
        None,
        None,
        "On-site",
        None,
        "Full time",
        "Senior",
        5,
        source="headcountlabs",
    )

    statement, values = cursor.execute.call_args.args
    assert job_id == 42
    assert statement.count("%s") == len(values)
    assert "seniority_level" in statement
    assert "required_experience_years" in statement
    assert "WHEN EXCLUDED.is_active THEN NULL" in statement
    assert values[6] == "https://example.com/jobs/external-1"
    assert values[8] == "Full time"
    assert values[14:16] == ("Senior", 5)
