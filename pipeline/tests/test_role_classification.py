from enrichment.classify_roles import classify_role
from enrichment.constant import TECH_ROLE_NAMES


def test_classifies_relevant_titles_using_title_only() -> None:
    assert classify_role("Senior Software Engineer") == (
        "Software Engineer",
        1.0,
    )
    assert classify_role("Cloud Engineer") == ("DevOps Engineer", 1.0)
    assert classify_role("Data Scientist") == ("Data Scientist", 1.0)
    assert classify_role("Network Engineer") == ("Network Engineer", 1.0)
    assert classify_role(".NET Developer") == ("Software Engineer", 1.0)
    assert classify_role("Mobile App Developer") == ("Software Engineer", 1.0)
    assert classify_role("Salesforce Developer") == ("Software Engineer", 1.0)
    assert classify_role("IT Officer") == ("IT Operations", 1.0)
    assert classify_role("Front-End Web Designer") == (
        "Frontend Developer",
        1.0,
    )
    assert classify_role("Software Quality Assurance Engineer") == (
        "QA Engineer",
        1.0,
    )
    assert classify_role("Software Architect") == ("Software Architect", 1.0)
    assert classify_role("Technical Product Owner") == (
        "Technical Product Owner",
        1.0,
    )
    assert classify_role("Software Application Specialist") == (
        "Software Application Specialist",
        1.0,
    )


def test_technical_lead_requires_technical_title_context() -> None:
    assert classify_role("Technical Lead (.NET)") == ("Technical Lead", 1.0)
    assert classify_role("Technical Lead, API Development") == (
        "Technical Lead",
        1.0,
    )
    assert classify_role("Technical Lead") == (None, 0.0)
    assert classify_role("Technical Lead - Foundry") == (None, 0.0)


def test_business_analyst_is_not_in_tech_role_filter() -> None:
    role, confidence = classify_role("Business Analyst")

    assert role == "Business Analyst"
    assert confidence == 1.0
    assert role not in TECH_ROLE_NAMES


def test_ambiguous_titles_require_explicit_technical_context() -> None:
    assert classify_role("Product Manager") == (None, 0.0)
    assert classify_role("Product Manager | Digital Experience Platform") == (
        "Technical Product Manager",
        1.0,
    )
    assert classify_role("Product Manager - Technical Marketing") == (
        None,
        0.0,
    )
    assert classify_role("Business Analyst - Wealth & Personal Banking") == (
        "Business Analyst",
        1.0,
    )
    assert classify_role("Digital Business Analyst") == (
        "Business Analyst",
        1.0,
    )
    assert classify_role("IT Business Analyst") == (
        "Technology Business Analyst",
        1.0,
    )


def test_only_explicit_software_qa_qc_titles_are_included() -> None:
    assert classify_role("QA/QC Engineer") == (None, 0.0)
    assert classify_role("Software QA/QC Engineer") == ("QA Engineer", 1.0)


def test_description_terms_cannot_classify_an_unrelated_title() -> None:
    assert classify_role("Account Executive") == (None, 0.0)


def test_role_keywords_must_match_whole_words() -> None:
    assert classify_role("Senior Software Engineering Coordinator") == (
        None,
        0.0,
    )


def test_unrelated_application_and_quality_titles_are_not_tech_roles() -> None:
    assert classify_role("Application Engineer") == (None, 0.0)
    assert classify_role("Quality Assurance Specialist (Finance)") == (
        None,
        0.0,
    )
    assert classify_role("Quality System Engineer") == (None, 0.0)
    assert classify_role("Audit Executive") == (None, 0.0)
