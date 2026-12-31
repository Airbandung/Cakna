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
        ("Software Engineer Internship - Testing", "", None, "Internship"),
        ("Software Engineer I (Contract)", "", None, "Contract/Temp"),
        ("Engineer", "Job Schedule: Part time", None, "Part time"),
        ("Engineer", "Employment Type: Permanent", None, "Full time"),
        ("Engineer", "**Job Type**\nRegular", None, "Full time"),
        ("Engineer", "Schedule: Full Time", None, "Full time"),
        ("Engineer", "**Position Type:** Full-Time, Remote  ", None, "Full time"),
        ("Engineer", "Job Type: Experienced", None, None),
        ("Engineer", "Employment Type: FTE", None, "Full time"),
        ("Engineer", "**Work Type: Full-Time(Onsite)**", None, "Full time"),
        ("Engineer", "About us. Job Type: Full Time Location: KL", None, "Full time"),
        ("Engineer", "This is a full-time, on-site role.", None, "Full time"),
        ("Engineer", "Apply. Job Type: Permanent or Contract", None, None),
        ("Engineer", "One year of full-time industry experience.", None, None),
        ("Data Intern", "This is a full-time role.", None, "Internship"),
        ("Freelance Developer", "", None, "Contract/Temp"),
        ("Engineer", "", "Contract/Temp", "Contract/Temp"),
        ("Engineer", "Full-time regular", None, "Full time"),
        ("Engineer", "This is a flexible full-time role in KL.", None, "Full time"),
        ("Engineer", "This role is offered on a full time basis.", None, "Full time"),
        ("Data Engineer", "Relevant project or internship experience.", None, None),
        ("Data Engineer", "Must possess permanent residency in Malaysia.", None, None),
        ("Engineer", "Job Schedule\nFull time", "Contract", "Contract/Temp"),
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
        ("Minimum 3-9 years of experience", 3),
        ("6 to 10 years of experience", 6),
        ("At least 3 years\u2019 experience as an ETL developer", 3),
        ("**Experience:** 4-6 years", 4),
        ("Typical Experience\n\n* 6 to 12 years", 6),
        ("Relevant YoE: 4-6 years", 4),
        ("3\\+ years building applications for the web", 3),
        ("Minimum 2 year(s) of working experience", 2),
        ("CCNA + 1 years required, 3 years preferred of hands on", 1),
        # A candidate must meet every minimum, so the highest one counts.
        ("2-3 years of experience and 5+ years of leadership experience", 5),
        ("45 years of industry history; no experience requirement", None),
        ("With over 40 years of experience in semiconductors", None),
        ("We bring over 15 years of industry experience to our clients", None),
        ("1 to 2 years experience preferred", None),
        ("A leading CDN provider with over 20 years of experiences", None),
        ("Minimum Experience - 5 years & Maximun Experience - 15 years", 5),
        ("A four (4) year engineering degree", None),
        ("2 year extendable contract", None),
        ("Annual leave: 2-5 years: 18 days", None),
        ("", None),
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
