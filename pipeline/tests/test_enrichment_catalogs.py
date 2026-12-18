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
