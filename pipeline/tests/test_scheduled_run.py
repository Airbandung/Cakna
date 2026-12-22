import os
import subprocess
import time
from pathlib import Path

import pytest

from operations import scheduled_run


@pytest.fixture
def runner(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "PIPELINE_DIR", tmp_path / "pipeline")
    (tmp_path / "pipeline").mkdir()
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path / "backups")
    for name in (
        "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD",
        "RESEND_API_KEY", "EMAIL_FROM", "EMAIL_TO",
    ):
        monkeypatch.setenv(name, "configured")
    monkeypatch.setenv("SKIP_KAGGLE_REFRESH", "false")
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "false")
    counts = {"raw_jobs": 3, "jobs": 3, "pending": 0}
    monkeypatch.setattr(scheduled_run, "database_counts", lambda: counts.copy())
    monkeypatch.setattr(scheduled_run, "backup_database", lambda: Path("/backup.dump"))
    monkeypatch.setattr(scheduled_run, "check_services", lambda counts: None)
    monkeypatch.setattr(scheduled_run, "prune_backups", lambda: None)
    commands = []
    monkeypatch.setattr(
        scheduled_run.subprocess, "run",
        lambda command, **kwargs: commands.append(command),
    )
    reports = []
    monkeypatch.setattr(
        scheduled_run, "send_report", lambda subject, body: reports.append((subject, body))
    )
    return counts, commands, reports


def test_success_runs_backup_pipeline_and_checks(runner):
    _, commands, reports = runner
    assert scheduled_run.run() == 0
    assert len(commands) == 2
    assert commands[0][1] == "main.py"
    assert "SUCCESS" in reports[0][0]
    assert "Verified backup" in reports[0][1]
    assert "pending" in reports[0][1]


def test_scheduled_run_skips_kaggle_and_caps_headcount_sync(runner, monkeypatch):
    _, commands, reports = runner
    monkeypatch.setenv("SKIP_KAGGLE_REFRESH", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_MAX_RECORDS", "100")

    assert scheduled_run.run() == 0

    assert len(commands) == 2
    assert commands[0][1:5] == [
        "-m", "operations.headcount_sync", "--max-records", "100",
    ]
    assert commands[1][1:3] == ["-m", "analytics.state_geojson"]
    assert "Kaggle refresh: skipped" in reports[0][1]
    assert "Headcount sync: enabled (max_records=100)" in reports[0][1]


def test_headcount_sync_budget_cannot_exceed_hard_cap(runner, monkeypatch):
    _, commands, reports = runner
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_MAX_RECORDS", "101")

    assert scheduled_run.run() == 1
    assert not commands
    assert "must be between 1 and 100" in reports[0][1]


def test_backup_failure_prevents_pipeline(runner, monkeypatch):
    _, commands, reports = runner

    def fail():
        raise RuntimeError("backup failed")

    monkeypatch.setattr(scheduled_run, "backup_database", fail)
    assert scheduled_run.run() == 1
    assert not commands
    assert "FAILURE" in reports[0][0]
    assert "backup failed" in reports[0][1]


@pytest.mark.parametrize("problem", ["pending", "empty", "service"])
def test_post_run_failures_are_reported(runner, monkeypatch, problem):
    counts, _, reports = runner
    if problem == "pending":
        counts["pending"] = 1
    elif problem == "empty":
        counts["jobs"] = 0
    else:
        def fail(_counts):
            raise RuntimeError("service unavailable")
        monkeypatch.setattr(scheduled_run, "check_services", fail)
    assert scheduled_run.run() == 1
    assert "FAILURE" in reports[0][0]


def test_email_failure_is_failure(runner, monkeypatch):
    def fail(*args):
        raise OSError("Resend unavailable")
    monkeypatch.setattr(scheduled_run, "send_report", fail)
    assert scheduled_run.run() == 1


def test_send_report_uses_resend(monkeypatch):
    sent = {}
    monkeypatch.setenv("RESEND_API_KEY", "test-key")
    monkeypatch.setenv("EMAIL_FROM", "Alerts <alerts@example.com>")
    monkeypatch.setenv("EMAIL_TO", "recipient@example.com")
    monkeypatch.setattr(
        scheduled_run.resend.Emails,
        "send",
        lambda payload: sent.update(payload),
    )

    scheduled_run.send_report("Pipeline report", "All checks passed")

    assert scheduled_run.resend.api_key == "test-key"
    assert sent == {
        "from": "Alerts <alerts@example.com>",
        "to": "recipient@example.com",
        "subject": "Pipeline report",
        "text": "All checks passed",
    }


def test_pipeline_failure_still_checks_and_reports(runner, monkeypatch):
    _, _, reports = runner
    checks = []
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "main.py")
    monkeypatch.setattr(scheduled_run.subprocess, "run", fail)
    monkeypatch.setattr(scheduled_run, "check_services", lambda counts: checks.append(counts))
    assert scheduled_run.run() == 1
    assert checks
    assert "Refresh failed" in reports[0][1]


def test_backup_failure_removes_partial(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    for name in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        monkeypatch.setenv(name, "configured")
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "pg_dump")
    monkeypatch.setattr(scheduled_run.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        scheduled_run.backup_database()
    assert list(tmp_path.iterdir()) == []


def test_backup_archive_is_checked_and_private(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    for name in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        monkeypatch.setenv(name, "configured")
    commands = []
    monkeypatch.setattr(
        scheduled_run.subprocess, "run",
        lambda command, **kwargs: commands.append(command),
    )
    backup = scheduled_run.backup_database()
    assert backup.exists()
    assert backup.stat().st_mode & 0o777 == 0o600
    assert len(commands) == 2
    assert "--list" in commands[1]


def test_dashboard_api_count_may_be_lower_than_database_count(monkeypatch):
    responses = iter([
        b'{"status": "ok"}',
        b'{"total_listings": 2, "tech_jobs": 1, "state_counts": {}, '
        b'"unlocated_jobs": 0, "top_skills": [], "role_counts": []}',
        b"ok",
    ])
    monkeypatch.setattr(scheduled_run, "read_url", lambda url: next(responses))
    scheduled_run.check_services({"jobs": 3})


def test_dashboard_api_count_cannot_exceed_database_count(monkeypatch):
    responses = iter([
        b'{"status": "ok"}',
        b'{"total_listings": 4, "tech_jobs": 1, "state_counts": {}, '
        b'"unlocated_jobs": 0, "top_skills": [], "role_counts": []}',
    ])
    monkeypatch.setattr(scheduled_run, "read_url", lambda url: next(responses))
    with pytest.raises(RuntimeError, match="listing count exceeds database count"):
        scheduled_run.check_services({"jobs": 3})


def test_retention_only_removes_old_scheduled_backups(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    old = tmp_path / "scheduled-job-market-old.dump"
    recent = tmp_path / "scheduled-job-market-new.dump"
    other = tmp_path / "manual.dump"
    for path in (old, recent, other):
        path.touch()
    timestamp = time.time() - 15 * 24 * 60 * 60
    for path in (old, other):
        os.utime(path, (timestamp, timestamp))
    scheduled_run.prune_backups()
    assert not old.exists()
    assert recent.exists() and other.exists()
