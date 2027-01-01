from enrichment.extract_benefits import (
    BenefitRule,
    extract_benefits,
    extract_benefit_section as extract_section,
    extract_benefits_from_text as extract_from_text,
)
from unittest.mock import MagicMock

import pytest

HEADERS = ["benefits", "employee benefits", "perks and benefits"]
RULES = [
    BenefitRule(1, "Medical", ["medical", "medical coverage"]),
    BenefitRule(2, "Dental", ["dental"]),
    BenefitRule(3, "Vision", ["vision"]),
]


def extract_benefit_section(description):
    return extract_section(description, HEADERS)


def extract_benefits_from_text(section):
    return extract_from_text(section, RULES)


def test_extract_benefit_section_recognizes_employee_benefits_heading() -> None:
    section = extract_benefit_section(
        "Responsibilities: manage the team. "
        "Employee benefits: medical coverage and dental."
    )

    assert section.startswith("employee benefits")
    assert set(extract_benefits_from_text(section)) == {"Dental", "Medical"}


def test_extract_benefit_section_uses_the_earliest_heading() -> None:
    section = extract_benefit_section(
        "Benefits: medical coverage. Later: perks and benefits: dental."
    )

    assert section.startswith("benefits:")
    assert set(extract_benefits_from_text(section)) == {"Dental", "Medical"}


def test_extract_benefit_section_requires_a_recognized_heading() -> None:
    assert extract_benefit_section("Medical and dental coverage.") == ""


def test_vision_benefit_requires_a_standalone_word() -> None:
    section = extract_benefit_section(
        "Benefits: medical coverage. Work with minimal supervision."
    )
    assert set(extract_benefits_from_text(section)) == {"Medical"}

    section = extract_benefit_section("Benefits: vision and dental coverage.")
    assert set(extract_benefits_from_text(section)) == {"Vision", "Dental"}


def test_vision_includes_optical_coverage_not_optical_retail() -> None:
    section = extract_benefit_section(
        "Employee benefits: dental and optical coverage."
    )
    assert "Vision" in extract_benefits_from_text(section)

    section = extract_benefit_section(
        "Employee benefits: medical coverage. Work in optical retail."
    )
    assert "Vision" not in extract_benefits_from_text(section)


def test_full_benefit_rebuild_requires_explicit_opt_in(monkeypatch) -> None:
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [
        [(header,) for header in HEADERS],
        RULES,
        [],
        [(header,) for header in HEADERS],
        RULES,
        [],
    ]
    monkeypatch.setattr("enrichment.extract_benefits.get_db_connection", lambda: conn)
    monkeypatch.setattr("enrichment.extract_benefits.execute_values", MagicMock())

    extract_benefits()
    assert not any(
        "DELETE FROM job_benefits" in call.args[0]
        for call in cursor.execute.call_args_list
    )

    cursor.reset_mock()
    extract_benefits(rebuild=True)
    assert any(
        "DELETE FROM job_benefits" in call.args[0]
        for call in cursor.execute.call_args_list
    )


def test_empty_catalog_does_not_delete_benefits_on_rebuild(monkeypatch) -> None:
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [[], []]
    monkeypatch.setattr("enrichment.extract_benefits.get_db_connection", lambda: conn)

    with pytest.raises(RuntimeError, match="benefit catalog is empty"):
        extract_benefits(rebuild=True)

    assert not any(
        "DELETE FROM job_benefits" in call.args[0]
        for call in cursor.execute.call_args_list
    )


def test_benefits_for_all_jobs_are_saved_together(monkeypatch) -> None:
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [
        [(header,) for header in HEADERS],
        RULES,
        [(10, "Benefits: medical and dental"), (11, None), (12, "Benefits: dental")],
    ]
    save = MagicMock()
    monkeypatch.setattr("enrichment.extract_benefits.get_db_connection", lambda: conn)
    monkeypatch.setattr("enrichment.extract_benefits.execute_values", save)

    extract_benefits()

    save.assert_called_once()
    assert sorted(save.call_args.args[2]) == [(10, 1), (10, 2), (12, 2)]
