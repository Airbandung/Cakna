from enrichment.extract_requirements import (
    JobRequirement,
    extract_requirements_from_text,
)


def test_extracts_requirement_status_for_languages_and_education() -> None:
    assert extract_requirements_from_text(
        "Mandarin is preferred; English is required. "
        "A Bachelor's degree is required and a diploma is an advantage."
    ) == [
        JobRequirement(
            "education",
            "Bachelor's degree",
            "required",
            "A Bachelor's degree is required and a diploma is an advantage",
        ),
        JobRequirement(
            "education",
            "Diploma",
            "preferred",
            "A Bachelor's degree is required and a diploma is an advantage",
        ),
        JobRequirement(
            "language",
            "English",
            "required",
            "English is required",
        ),
        JobRequirement(
            "language",
            "Mandarin",
            "preferred",
            "Mandarin is preferred",
        ),
    ]


def test_unqualified_mentions_are_marked_unclear() -> None:
    assert extract_requirements_from_text(
        "Experience with English and Mandarin, with a degree in IT."
    ) == [
        JobRequirement(
            "education",
            "Degree",
            "unclear",
            "Experience with English and Mandarin, with a degree in IT",
        ),
        JobRequirement(
            "language",
            "English",
            "unclear",
            "Experience with English and Mandarin, with a degree in IT",
        ),
        JobRequirement(
            "language",
            "Mandarin",
            "unclear",
            "Experience with English and Mandarin, with a degree in IT",
        ),
    ]


def test_normalizes_malaysian_education_and_language_names() -> None:
    requirements = extract_requirements_from_text(
        "Candidates must possess a Diploma or SPM. "
        "Able to communicate in Bahasa Malaysia."
    )

    assert [
        (item.requirement_type, item.requirement_value, item.requirement_status)
        for item in requirements
    ] == [
        ("education", "Diploma", "required"),
        ("education", "SPM", "required"),
        ("language", "Malay", "required"),
    ]


def test_ignores_non_education_use_of_degree_and_empty_text() -> None:
    assert extract_requirements_from_text("A high degree of accuracy is needed.") == []
    assert extract_requirements_from_text(None) == []
