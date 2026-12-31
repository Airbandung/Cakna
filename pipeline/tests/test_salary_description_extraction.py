from transformation.salary_parser import parse_salary, parse_salary_from_description


def test_salary_range_accepts_space_grouped_thousands() -> None:
    assert parse_salary("RM 7000 - RM 11 000") == (7000.0, 11000.0, None)


def test_up_to_in_bonus_note_does_not_change_base_salary_range() -> None:
    assert parse_salary(
        "$6000.0 - $10000.0 p.m. + Salary up to $10k per mo"
    ) == (6000.0, 10000.0, "month")


def test_description_salary_accepts_space_grouped_thousands() -> None:
    assert parse_salary_from_description(
        "Salary: RM 7 000 - RM 11 000 per month"
    ) == (7000.0, 11000.0, "month", "MYR")


def test_extracts_explicit_expected_salary_range() -> None:
    assert parse_salary_from_description(
        "Expected salary: RM4,000 - RM6,000 per month"
    ) == (4000.0, 6000.0, "month", "MYR")


def test_extracts_basic_salary_without_allowance_as_salary() -> None:
    assert parse_salary_from_description(
        "Basic Salary: RM2000 plus RM500 allowance"
    ) == (2000.0, 2000.0, None, "MYR")


def test_extracts_salary_from_html_benefits_section() -> None:
    assert parse_salary_from_description(
        "<p>Salary &amp; Benefits:</p>"
        "<p>Monthly salary between RM1,700 – RM3,000</p>"
    ) == (1700.0, 3000.0, "month", "MYR")


def test_does_not_infer_salary_from_allowance_for_base_salary() -> None:
    description = (
        "Japanese Language Allowance (in addition to base salary)\n"
        "RM1,500/month\n"
        "JLPT N2: RM1,000/month"
    )

    assert parse_salary_from_description(description) == (
        None,
        None,
        None,
        None,
    )


def test_ignores_salary_questions_and_experience_numbers() -> None:
    description = (
        "What is your expected salary?\n"
        "Minimum 3 years of experience required."
    )

    assert parse_salary_from_description(description) == (
        None,
        None,
        None,
        None,
    )


def test_ignores_conflicting_salary_mentions() -> None:
    description = (
        "Salary 3,200.00-3,500.00\n"
        "Salary 3,500.00 - 4,200.00"
    )

    assert parse_salary_from_description(description) == (
        None,
        None,
        None,
        None,
    )


def test_ignores_percentage_raises() -> None:
    assert parse_salary_from_description("SALARY: 10-15% hike on current salary") == (
        None,
        None,
        None,
        None,
    )
