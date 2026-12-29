from unittest.mock import MagicMock

import pytest

from enrichment import extract_skills
from enrichment.skill_extractor import SkillAlias, extract_skills_from_text


SKILL_ALIASES = [
    SkillAlias(1, "matlab", "MATLAB", "whole_word"),
    SkillAlias(2, "golang", "Go", "whole_word"),
    SkillAlias(2, "go", "Go", "go_language"),
]


def test_extracts_matlab_case_insensitively() -> None:
    assert extract_skills_from_text(
        "Experience with MATLAB",
        SKILL_ALIASES,
    ) == ["MATLAB"]


def test_matlab_alias_requires_a_whole_word_match() -> None:
    assert extract_skills_from_text(
        "The word matlabr is not the tool",
        SKILL_ALIASES,
    ) == []


@pytest.mark.parametrize(
    "text",
    [
        "Experience in Golang",
        "Backend programming using Python, Go or .NET",
        "Languages: Go, Rust",
        "Hiring a GO Developer",
        "Experience with go programming",
        "coding in Go",
    ],
)
def test_extracts_go_with_programming_context(text: str) -> None:
    assert "Go" in extract_skills_from_text(text, SKILL_ALIASES)


@pytest.mark.parametrize(
    "text",
    [
        "Go to market",
        "A go-getter who can go beyond expectations",
        "Support the go-live process",
        "Touch & Go monthly top-up",
        "Python experience; go to market",
        "Python, go to market",
        "Google Sheets",
    ],
)
def test_does_not_extract_ordinary_uses_of_go(text: str) -> None:
    assert "Go" not in extract_skills_from_text(text, SKILL_ALIASES)


NETWORK_ALIASES = [
    SkillAlias(10, "networking", "Networking", "network_context"),
    SkillAlias(10, "networking equipment", "Networking", "whole_word"),
    SkillAlias(10, "network infrastructure", "Networking", "whole_word"),
    SkillAlias(11, "switch", "Network Switches", "network_context"),
    SkillAlias(11, "switches", "Network Switches", "network_context"),
    SkillAlias(11, "network switches", "Network Switches", "whole_word"),
    SkillAlias(12, "router", "Routers", "whole_word"),
    SkillAlias(12, "routers", "Routers", "whole_word"),
    SkillAlias(13, "firewall", "Firewalls", "whole_word"),
    SkillAlias(13, "firewalls", "Firewalls", "whole_word"),
]


def test_extracts_network_equipment_from_description() -> None:
    assert extract_skills_from_text(
        "Support to setup, maintain and troubleshoot networking equipment "
        "such as switches, routers and firewall.",
        NETWORK_ALIASES,
    ) == ["Firewalls", "Network Switches", "Networking", "Routers"]


@pytest.mark.parametrize(
    "text",
    [
        "Repair light switches.",
        "Attend networking events.",
        "The employee switches between tasks on the network.",
    ],
)
def test_ambiguous_network_terms_require_local_context(text: str) -> None:
    skills = extract_skills_from_text(text, NETWORK_ALIASES)
    assert "Network Switches" not in skills
    assert "Networking" not in skills


def test_network_context_does_not_cross_sentences() -> None:
    assert extract_skills_from_text(
        "Repair light switches. Manage network infrastructure.",
        NETWORK_ALIASES,
    ) == ["Networking"]


def test_network_equipment_matches_plural_and_explicit_names() -> None:
    assert extract_skills_from_text(
        "Configure network switches, routers and firewalls.",
        NETWORK_ALIASES,
    ) == ["Firewalls", "Network Switches", "Routers"]


def test_programming_aliases_match_punctuation_without_matching_domains() -> None:
    aliases = [
        SkillAlias(20, "c++", "C++", "whole_word"),
        SkillAlias(21, "c#", "C#", "whole_word"),
        SkillAlias(22, ".net", ".NET", "whole_word"),
    ]
    assert extract_skills_from_text("ReactJS, C++ or Java/C#/.Net", aliases) == [
        ".NET", "C#", "C++",
    ]
    assert extract_skills_from_text("Contact example.net about C#script.", aliases) == []


def test_unknown_match_type_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported skill alias match type"):
        extract_skills_from_text(
            "MATLAB",
            [SkillAlias(1, "matlab", "MATLAB", "regex")],
        )


EXCEL_ALIASES = [SkillAlias(30, "excel", "Excel", "excel_context")]


@pytest.mark.parametrize(
    "text",
    [
        "Proficient in Microsoft Excel and Power BI.",
        "Strong Excel skills including pivot tables and VLOOKUP.",
        "Experience with MS Excel, Word, and PowerPoint.",
        "Build reporting dashboards using SQL and Excel.",
    ],
)
def test_extracts_excel_with_spreadsheet_context(text: str) -> None:
    assert extract_skills_from_text(text, EXCEL_ALIASES) == ["Excel"]


@pytest.mark.parametrize(
    "text",
    [
        "Looking for someone who wants to excel in a fast-paced team.",
        "You will excel with strong communication skills.",
        "Help customers excel at reporting.",
        "A driven engineer ready to excel.",
    ],
)
def test_does_not_extract_verb_uses_of_excel(text: str) -> None:
    assert extract_skills_from_text(text, EXCEL_ALIASES) == []


def test_extraction_uses_database_catalog_and_reconciles_tags(monkeypatch) -> None:
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchall.side_effect = [
        [
            (7, "golang", "Go", "whole_word"),
            (7, "go", "Go", "go_language"),
            (8, "python", "Python", "whole_word"),
        ],
        [
            (1, 7),
            (2, 7),
            (3, 7),
        ],
        [
            (1, "Product Lead", "Go to market"),
            (2, "Engineer", "Golang engineer"),
            (3, "Developer", "Python developer with Go to market"),
            (4, "Senior Python Engineer", None),
        ],
    ]
    monkeypatch.setattr(extract_skills, "get_db_connection", lambda: connection)

    extract_skills.extract_skills()

    executed = cursor.execute.call_args_list
    assert "FROM skill_aliases" in executed[0].args[0]
    assert "FROM job_skills" in executed[1].args[0]
    deletes = [call for call in executed if "DELETE FROM job_skills" in call.args[0]]
    assert len(deletes) == 1
    assert deletes[0].args[1] == ([1, 3], [7, 7])
    inserts = [call for call in executed if "INSERT INTO job_skills" in call.args[0]]
    assert len(inserts) == 1
    assert inserts[0].args[1] == ([3, 4], [8, 8])
    connection.commit.assert_called_once()


def test_extraction_skips_writes_when_nothing_changed(monkeypatch) -> None:
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchall.side_effect = [
        [(8, "python", "Python", "whole_word")],
        [(1, 8)],
        [(1, "Python Engineer", "Build APIs")],
    ]
    monkeypatch.setattr(extract_skills, "get_db_connection", lambda: connection)

    extract_skills.extract_skills()

    executed = cursor.execute.call_args_list
    assert not any("DELETE FROM job_skills" in call.args[0] for call in executed)
    assert not any("INSERT INTO job_skills" in call.args[0] for call in executed)
    connection.commit.assert_called_once()


def test_extraction_fails_if_database_catalog_is_empty(monkeypatch) -> None:
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = []
    monkeypatch.setattr(extract_skills, "get_db_connection", lambda: connection)

    with pytest.raises(RuntimeError, match="skill catalog is empty"):
        extract_skills.extract_skills()

    connection.close.assert_called_once()
