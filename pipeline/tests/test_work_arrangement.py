import pytest

from transformation.work_arrangement import parse_work_arrangement


@pytest.mark.parametrize(
    "text",
    [
        "Working Mode: Hybrid (3 days office; 2 days home)",
        "3 days on-site and 2-day WFH/remotely.",
        "2 days WFH and 3 days in office each week.",
        "Partial remote setup available.",
        "Great work environment with flexible working options.",
        "You can work both from home and at the office.",
        "Remote status: Hybrid",
        "Hybrid work.",
    ],
)
def test_detects_hybrid_before_remote(text: str) -> None:
    assert parse_work_arrangement(text) == "Hybrid"


@pytest.mark.parametrize(
    "text",
    [
        "Remote work.",
        "This is a fully remote role.",
        "100% remote position based in Malaysia.",
        "Work from home (within Malaysia).",
        "WFH option provided for developers.",
        "We are a remote-first engineering team.",
        "Flexible remote working arrangement.",
    ],
)
def test_detects_remote_work_arrangements(text: str) -> None:
    assert parse_work_arrangement(text) == "Remote"


@pytest.mark.parametrize(
    "text",
    [
        "This is a full-time on-site role located in Shah Alam.",
        "Onsite development position.",
        "Office-based role in Kuala Lumpur.",
        "Must be willing to work in the office.",
        "Working mode: on-site",
    ],
)
def test_detects_onsite_work_arrangements(text: str) -> None:
    assert parse_work_arrangement(text) == "On-site"


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "Configuration (Includes LAN, Remote, Port Forwarding etc.)",
        "Ability to resolve issues remotely.",
        "Familiar with remote management and monitoring tools.",
        "Experience providing remote support and remote desktop assistance.",
        "Build hybrid cloud solutions using AWS and Azure.",
        "Develop hybrid mobile applications using Flutter.",
        "Travel to customer/nodes for onsite support and troubleshooting.",
        "Troubleshoot hardware issue via phone and on-site.",
        "Managing projects using onsite, onshore and offshore models.",
        "We offer flexible working hours.",
    ],
)
def test_ignores_false_positive_phrases(text) -> None:
    assert parse_work_arrangement(text) == "Unknown"


def test_uses_title_when_description_is_ambiguous() -> None:
    assert (
        parse_work_arrangement(
            "Including a mix of office and work from home days depending on role.",
            title="Senior Software Engineer - Android (Hybrid Working)",
        )
        == "Hybrid"
    )
    assert (
        parse_work_arrangement(
            "Build Python APIs.",
            title="Backend Developer (WFH Only)",
        )
        == "Remote"
    )
