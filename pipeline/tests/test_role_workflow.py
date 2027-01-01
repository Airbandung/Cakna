from unittest.mock import MagicMock

import pytest

from enrichment import classify_roles, role_repository
from enrichment.role_classifier import classify_role
from enrichment.role_repository import load_role_catalog


def test_catalog_priority_and_matching_remain_ordered():
    cursor = MagicMock()
    cursor.fetchall.return_value = [
        (1, "First", ["developer"], [], []),
        (2, "Second", ["developer"], [], []),
    ]

    assert classify_role("Developer", load_role_catalog(cursor)) == ("First", 1.0)
    assert "ORDER BY catalog.priority" in cursor.execute.call_args.args[0]


@pytest.mark.parametrize("rows", [[], [(1, "Role", [" "], [], [])]])
def test_catalog_rejects_empty_or_invalid_rules(rows):
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
    with pytest.raises((RuntimeError, ValueError)):
        load_role_catalog(cursor)


def test_classification_writes_mappings_in_one_transaction(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [
        [(1, "Software Engineer", ["software engineer"], [], [])],
        [(10, "Software Engineer", None), (11, "Accountant", None)],
    ]
    monkeypatch.setattr(classify_roles, "get_db_connection", lambda: conn)
    save = MagicMock()
    monkeypatch.setattr(role_repository, "execute_values", save)

    assert classify_roles.classify_jobs() == 1
    queries = [call.args[0] for call in cursor.execute.call_args_list]
    assert "role_catalog" in queries[0]
    assert "DELETE FROM job_role_mapping" in queries[1]
    assert "SELECT job_id, title, description" in queries[2]
    assert save.call_args.args[2] == [(10, 1, "primary", 1.0)]
    conn.__exit__.assert_called_once_with(None, None, None)
    conn.close.assert_called_once_with()


def test_classification_propagates_write_failure(monkeypatch):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [
        [(1, "Software Engineer", ["software engineer"], [], [])],
        [(10, "Software Engineer", None)],
    ]
    monkeypatch.setattr(
        role_repository,
        "execute_values",
        MagicMock(side_effect=RuntimeError("write failed")),
    )
    monkeypatch.setattr(classify_roles, "get_db_connection", lambda: conn)

    with pytest.raises(RuntimeError, match="write failed"):
        classify_roles.classify_jobs()
    assert conn.__exit__.call_args.args[0] is RuntimeError
    conn.close.assert_called_once_with()
