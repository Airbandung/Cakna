import os

from api.app import load_tech_role_names
from database.connection import get_db_connection
from enrichment.classify_roles import classify_role, load_role_catalog
from enrichment.extract_benefits import (
    extract_benefit_section,
    extract_benefits_from_text,
    load_benefit_catalog,
)
from enrichment.extract_requirements import (
    extract_requirements_from_text,
    load_requirement_patterns,
)
from enrichment.extract_skills import load_skill_aliases
from enrichment.skill_extractor import extract_skills_from_text


def test_networking_catalog_matches_context_in_smoke() -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            aliases = load_skill_aliases(cursor)
            assert extract_skills_from_text(
                "Troubleshoot networking equipment such as switches, "
                "routers and firewall.",
                aliases,
            ) == ["Firewalls", "Network Switches", "Networking", "Routers"]
            assert "Network Switches" not in extract_skills_from_text(
                "Repair light switches. Maintain network infrastructure.",
                aliases,
            )
    finally:
        conn.close()


def test_programming_catalog_matches_example_in_smoke() -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            aliases = load_skill_aliases(cursor)
            assert extract_skills_from_text(
                "ReactJS, TypeScript, C++ or Java/C#/.Net", aliases
            ) == [".NET", "C#", "C++", "Java", "React", "TypeScript"]
    finally:
        conn.close()


def test_expanded_skill_catalog_in_smoke() -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            aliases = load_skill_aliases(cursor)
            assert extract_skills_from_text(
                "Angular, NodeJS, Spring Boot, HTML5, Linux, k8s and data pipelines",
                aliases,
            ) == [
                "Angular", "Data Pipeline", "HTML", "Kubernetes", "Linux",
                "Node.js", "Spring",
            ]
            assert extract_skills_from_text(
                "Media optimization at Example plc, a swift team on SWIFT payments",
                aliases,
            ) == []
            for text in ("Kotlin, Swift", "iOS apps using Swift"):
                assert "Swift" in extract_skills_from_text(text, aliases)
    finally:
        conn.close()


def test_role_catalog_recognizes_wider_tech_titles_in_smoke() -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            rules = load_role_catalog(cursor)
    finally:
        conn.close()
    expected = {
        "OutSystems Developer (Johor Bahru)": "Software Engineer",
        "Sr. Manager, Software Engineering": "Software Engineer",
        "Android Native Developer": "Mobile Developer",
        "Full Stack Developer": "Full Stack Developer",
        "Senior Frontend Engineer": "Frontend Developer",
        "Lead Data Platform Engineer": "Data Engineer",
        "Cloud Support Engineer (L2)": "DevOps Engineer",
        "Software Product Owner": "Technical Product Owner",
        "Finance Manager | Property Developer": None,
        "Senior Product Developer (Savoury)": None,
        "Senior Lecturer - Software Engineering": None,
        "Assistant Marketing Communications Manager - Cybersecurity": None,
        "Associate Professor - Cybersecurity": None,
        "Regional Head, GCA - Cybersecurity Audit": None,
        "Vice President, GR NFRM TRM - Cybersecurity Risk Management": None,
        "Sales cum Software Consultant": None,
        "Cybersecurity Manager": "Cybersecurity",
        "Cybersecurity Pre-Sales Engineer": "Cybersecurity",
    }
    assert {title: classify_role(title, rules)[0] for title in expected} == expected


def test_catalog_changes_control_extraction_and_dashboard_filter() -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE role_catalog SET includes = array_append(includes, %s)
                WHERE role_id = (SELECT role_id FROM job_roles WHERE name = %s)
                """,
                ("custom developer", "Software Engineer"),
            )
            assert cursor.rowcount == 1
            assert classify_role("Custom Developer", load_role_catalog(cursor)) == (
                "Software Engineer",
                1.0,
            )

            cursor.execute(
                """
                UPDATE role_catalog SET is_tech = TRUE
                WHERE role_id = (SELECT role_id FROM job_roles WHERE name = %s)
                """,
                ("Business Analyst",),
            )
            assert cursor.rowcount == 1
            assert "Business Analyst" in load_tech_role_names(cursor)

            cursor.execute(
                "INSERT INTO benefit_headers(header) VALUES (%s)",
                ("custom perks",),
            )
            cursor.execute(
                """
                UPDATE benefit_catalog SET keywords = array_append(keywords, %s)
                WHERE benefit_id = (SELECT benefit_id FROM benefits WHERE name = %s)
                """,
                ("custom coverage", "Dental"),
            )
            assert cursor.rowcount == 1
            headers, benefits = load_benefit_catalog(cursor)
            section = extract_benefit_section("Custom perks: custom coverage", headers)
            assert extract_benefits_from_text(section, benefits) == ["Dental"]

            cursor.execute(
                """
                INSERT INTO requirement_patterns
                    (requirement_type, requirement_value, pattern, priority)
                VALUES (%s, %s, %s, %s)
                """,
                ("language", "Klingon", r"(?<!\w)klingon(?!\w)", 999),
            )
            requirements = extract_requirements_from_text(
                "Klingon is required", load_requirement_patterns(cursor)
            )
            assert [
                (item.requirement_value, item.requirement_status)
                for item in requirements
            ] == [("Klingon", "required")]
    finally:
        conn.rollback()
        conn.close()
