from unittest.mock import MagicMock

import pytest

from enrichment import extract_skills
from enrichment.skill_extractor import extract_skills_from_text


def test_extracts_matlab_case_insensitively() -> None:
    assert extract_skills_from_text("Experience with MATLAB") == ["MATLAB"]


def test_matlab_alias_requires_a_whole_word_match() -> None:
    assert extract_skills_from_text("The word matlabr is not the tool") == []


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
    assert "Go" in extract_skills_from_text(text)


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
    assert "Go" not in extract_skills_from_text(text)


def test_extraction_removes_only_stale_technical_go_tags(monkeypatch) -> None:
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [
        (1, "Go to market", True),
        (2, "Golang engineer", True),
        (3, "Go to market", False),
    ]
    monkeypatch.setattr(extract_skills, "get_db_connection", lambda: connection)
    monkeypatch.setattr(extract_skills, "get_or_create_skill", lambda *_: 7)
    insert = MagicMock()
    monkeypatch.setattr(extract_skills, "insert_job_skill", insert)

    extract_skills.extract_skills()

    deletes = [
        call for call in cursor.execute.call_args_list
        if "DELETE FROM job_skills" in call.args[0]
    ]
    assert len(deletes) == 1
    assert deletes[0].args[1] == (1,)
    insert.assert_called_once_with(cursor, 2, 7)
    connection.commit.assert_called()
