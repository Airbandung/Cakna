from enrichment.extract_benefits import (
    extract_benefit_section,
    extract_benefits_from_text,
)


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
