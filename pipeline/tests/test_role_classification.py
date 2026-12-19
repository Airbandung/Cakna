from unittest.mock import MagicMock

from enrichment.classify_roles import classify_role as classify_with_rules
from enrichment.classify_roles import load_role_catalog


def classify_role(title, description=None):
    cursor = MagicMock()
    cursor.fetchall.return_value = [
        (1, "DevOps Engineer", ["cloud engineer"], [], []),
        (2, "Data Scientist", ["data scientist"], [], []),
        (3, "Network Engineer", ["network engineer"], [], []),
        (4, "System Engineer", ["system engineer"], ["quality system engineer"], []),
        (5, "IT Operations", ["it officer"], [], []),
        (6, "Frontend Developer", ["front-end web designer"], [], []),
        (7, "QA Engineer", ["software quality assurance"], [], []),
        (8, "Technical Product Manager", ["product manager"], ["technical marketing"], ["digital", "technical"]),
        (9, "Technical Product Owner", ["technical product owner"], [], []),
        (10, "Software Architect", ["software architect"], [], []),
        (11, "Software Application Specialist", ["software application specialist"], [], []),
        (12, "Technical Lead", ["technical lead"], ["foundry"], [".net", "api"]),
        (13, "Technology Business Analyst", ["business analyst"], [], ["it"]),
        (14, "Business Analyst", ["business analyst"], [], []),
        (15, "Software Engineer", [
            "software engineer",
            "software engineering manager",
            "java engineer",
            ".net developer",
            "mobile app developer",
            "salesforce developer",
        ], [], []),
        (16, "IT Operations", [
            "it officer",
            "trainer for it",
            "executive, it",
        ], [], []),
        (17, "IT Support", ["it support", "it technician"], [], []),
        (18, "DevOps Engineer", [
            "cloud engineer",
            "cloud & it infra engineer",
        ], [], []),
        (19, "System Engineer", [
            "system engineer",
            "it infrastructure engineer",
        ], ["quality system engineer"], []),
    ]
    return classify_with_rules(title, load_role_catalog(cursor), description)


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


def test_classifies_recent_missed_technical_titles() -> None:
    assert classify_role("Trainer for IT / Hardware / Network/ Facility") == (
        "IT Operations",
        1.0,
    )
    assert classify_role("IT Infrastructure Engineer") == (
        "System Engineer",
        1.0,
    )
    assert classify_role(
        "Software Engineering Manager (Automation Industry)"
    ) == ("Software Engineer", 1.0)
    assert classify_role("Cloud & IT Infra Engineer") == (
        "DevOps Engineer",
        1.0,
    )
    assert classify_role("JAVA Engineer JAVA工程师") == (
        "Software Engineer",
        1.0,
    )
    assert classify_role("Executive, IT") == ("IT Operations", 1.0)


def test_generic_technician_requires_multiple_it_signals() -> None:
    description = (
        "Fix information technology issues, maintain network security, "
        "repair computer hardware, and support the IT helpdesk."
    )
    assert classify_role("Technician", description) == ("IT Support", 1.0)
    assert classify_role(
        "Technician",
        "Maintain production machinery and calibrate mechanical equipment.",
    ) == (None, 0.0)


def test_manufacturing_qa_title_requires_software_evidence() -> None:
    description = (
        "Develop quality control processes, conduct product inspections, "
        "verify output specifications, and support customer audits."
    )
    assert classify_role(
        "QA Engineer (Japanese Speaker)", description
    ) == (None, 0.0)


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
