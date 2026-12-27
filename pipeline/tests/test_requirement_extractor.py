import re

from enrichment.extract_requirements import (
    JobRequirement,
    RequirementPattern,
    extract_requirements_from_text as extract_from_text,
)

PATTERNS = [
    RequirementPattern("language", "Mandarin", re.compile(r"(?<!\w)mandarin(?!\w)", re.I), False),
    RequirementPattern("language", "English", re.compile(r"(?<!\w)english(?!\w)", re.I), False),
    RequirementPattern("language", "Malay", re.compile(r"(?<!\w)bahasa malaysia(?!\w)", re.I), False),
    RequirementPattern("education", "Bachelor's degree", re.compile(r"(?<!\w)bachelors?(?:['’]s)?(?:\s+degree)?(?!\w)", re.I), False),
    RequirementPattern("education", "Diploma", re.compile(r"(?<!\w)diploma(?!\w)", re.I), False),
    RequirementPattern("education", "SPM", re.compile(r"(?<!\w)spm(?!\w)", re.I), False),
    RequirementPattern("education", "Degree", re.compile(r"(?<!\w)degree(?!\s+of)(?!\w)", re.I), True),
]


def extract_requirements_from_text(text):
    return extract_from_text(text, PATTERNS)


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


def test_required_qualification_heading_applies_to_following_line() -> None:
    assert extract_requirements_from_text(
        "Qualifications required\nDegree/Diploma in Computer Science."
    ) == [
        JobRequirement(
            "education",
            "Degree",
            "required",
            "Qualifications required: Degree/Diploma in Computer Science",
        ),
        JobRequirement(
            "education",
            "Diploma",
            "required",
            "Qualifications required: Degree/Diploma in Computer Science",
        ),
    ]


def test_qualification_and_experience_requirements_heading_applies_to_following_line() -> None:
    assert extract_requirements_from_text(
        "Qualification & Experience Requirements\n"
        "- Bachelor's Degree/Post Graduate Diploma in Finance/Analyst or equivalent."
    ) == [
        JobRequirement(
            "education",
            "Bachelor's degree",
            "required",
            "Qualification & Experience Requirements: "
            "- Bachelor's Degree/Post Graduate Diploma in Finance/Analyst or equivalent",
        ),
        JobRequirement(
            "education",
            "Diploma",
            "required",
            "Qualification & Experience Requirements: "
            "- Bachelor's Degree/Post Graduate Diploma in Finance/Analyst or equivalent",
        ),
    ]


def test_inline_qualifications_heading_marks_degree_required() -> None:
    assert extract_requirements_from_text(
        "**Qualifications** Bachelor’s degree in Computer Science or related field "
        "(Fresh graduates encouraged to apply)."
    ) == [
        JobRequirement(
            "education",
            "Bachelor's degree",
            "required",
            "Qualifications: Bachelor’s degree in Computer Science or related field "
            "(Fresh graduates encouraged to apply)",
        ),
    ]


def test_qualifications_and_experience_heading_carries_through_education_subheading() -> None:
    assert extract_requirements_from_text(
        "Qualifications & experience\n"
        "Education: Bachelor's degree in Computer Science, Information Technology, "
        "Business, or a related field.\n"
        "Fresh graduates encouraged to apply."
    ) == [
        JobRequirement(
            "education",
            "Bachelor's degree",
            "required",
            "Qualifications & experience: Bachelor's degree in Computer Science, "
            "Information Technology, Business, or a related field",
        ),
    ]


def test_heading_status_respects_explicit_cues_and_section_boundaries() -> None:
    assert extract_requirements_from_text(
        "##Requirements\n"
        "- Diploma in IT\n"
        "- English preferred\n"
        "## Benefits\n"
        "Free Mandarin classes."
    ) == [
        JobRequirement("education", "Diploma", "required", "Requirements: - Diploma in IT"),
        JobRequirement("language", "English", "preferred", "- English preferred"),
        JobRequirement("language", "Mandarin", "unclear", "Free Mandarin classes"),
    ]


def test_nested_and_inline_headings_carry_status() -> None:
    assert extract_requirements_from_text(
        "## Requirements\n### Education\nDiploma in IT\n"
        "### Preferred qualifications\nBachelor degree in IT\n"
        "## Benefits\nEnglish classes."
    ) == [
        JobRequirement("education", "Bachelor's degree", "preferred",
                       "Preferred qualifications: Bachelor degree in IT"),
        JobRequirement("education", "Diploma", "required", "Requirements: Diploma in IT"),
        JobRequirement("language", "English", "unclear", "English classes"),
    ]
    assert extract_requirements_from_text("Requirements: Diploma in IT") == [
        JobRequirement("education", "Diploma", "required", "Requirements: Diploma in IT"),
    ]


def test_unqualified_qualifications_heading_does_not_imply_required() -> None:
    assert extract_requirements_from_text("Qualifications:\nDiploma") == [
        JobRequirement("education", "Diploma", "unclear", "Diploma"),
    ]


def test_unknown_heading_still_preserves_education_mention() -> None:
    assert extract_requirements_from_text("Diploma:") == [
        JobRequirement("education", "Diploma", "unclear", "Diploma"),
    ]


def test_heading_does_not_imply_completed_degree_for_students() -> None:
    requirements = extract_requirements_from_text(
        "Requirements:\nCurrently pursuing Diploma or Bachelor degree."
    )
    assert [(item.requirement_value, item.requirement_status) for item in requirements] == [
        ("Bachelor's degree", "unclear"),
        ("Diploma", "unclear"),
    ]
    assert extract_requirements_from_text(
        "JOB REQUIREMENTS:\nFinal Year Degree Student in IT."
    )[0].requirement_status == "unclear"


def test_heading_does_not_imply_degree_is_mandatory_when_experience_is_an_alternative() -> None:
    requirements = extract_requirements_from_text(
        "Requirements:\nBachelor degree in IT or equivalent work experience."
    )
    assert [(item.requirement_value, item.requirement_status) for item in requirements] == [
        ("Bachelor's degree", "unclear"),
    ]
    assert extract_requirements_from_text(
        "Requirements:\nBachelor degree or recognized professional qualification."
    )[0].requirement_status == "unclear"
    assert extract_requirements_from_text(
        "Requirements:\nAlternatively, a Diploma in IT."
    )[0].requirement_status == "unclear"


def test_resolves_required_label_communication_cues_and_non_language_false_positive() -> None:
    assert extract_requirements_from_text(
        "POSITION REQUIREMENTS\nFORMAL EDUCATION:\nRequired:\nBachelor's degree in CS."
    ) == [
        JobRequirement(
            "education",
            "Bachelor's degree",
            "required",
            "Required: Bachelor's degree in CS",
        ),
    ]
    assert extract_requirements_from_text(
        "Strong verbal and written English communication skills."
    ) == [
        JobRequirement(
            "language",
            "English",
            "required",
            "Strong verbal and written English communication skills",
        ),
    ]
    assert extract_requirements_from_text(
        "Insurances as English labor law and health care."
    ) == []
    assert extract_requirements_from_text(
        "Job Summary Build systems. Job Requirements • Bachelors degree in CS."
    ) == [
        JobRequirement(
            "education",
            "Bachelor's degree",
            "required",
            "Job Requirements: Bachelors degree in CS",
        ),
    ]
