import os
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import URLError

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
    monkeypatch.delenv("NEON_PG_BIN", raising=False)
    monkeypatch.setenv("SKIP_KAGGLE_REFRESH", "false")
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "false")
    counts = {"raw_jobs": 3, "jobs": 3, "pending": 0}
    monkeypatch.setattr(scheduled_run, "database_counts", lambda: counts.copy())
    monkeypatch.setattr(scheduled_run, "backup_database", lambda: Path("/backup.dump"))
    monkeypatch.setattr(scheduled_run, "check_services", lambda counts: ["API health: OK"])
    monkeypatch.setattr(scheduled_run, "keep_mac_awake", lambda: timedelta(0))
    monkeypatch.setattr(scheduled_run, "headcount_checkpoint", lambda: "2026-12-30")
    monkeypatch.setattr(scheduled_run, "prune_backups", lambda: 0)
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
    assert commands[0][1:] == ["main.py", "--source", "jobstreet_kaggle"]
    assert "SUCCESS" in reports[0][0]
    assert "Verified backup" in reports[0][1]
    assert "pending" in reports[0][1]


def test_scheduled_run_skips_kaggle_and_caps_headcount_sync(runner, monkeypatch):
    _, commands, reports = runner
    monkeypatch.setenv("SKIP_KAGGLE_REFRESH", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_MAX_RECORDS", "100")

    assert scheduled_run.run() == 0

    assert len(commands) == 3
    assert commands[0][1:5] == [
        "-m", "operations.headcount_sync", "--max-records", "100",
    ]
    assert commands[1][1:3] == ["-m", "analytics.state_geojson"]
    assert commands[2][1:] == ["-m", "operations.headcount_closed_check"]
    assert "Kaggle refresh: skipped" in reports[0][1]
    assert "Headcount sync: enabled (max_records=100)" in reports[0][1]


def test_kaggle_is_skipped_when_the_setting_is_missing(runner, monkeypatch):
    _, commands, reports = runner
    monkeypatch.delenv("SKIP_KAGGLE_REFRESH")
    assert scheduled_run.run() == 0
    assert not any("jobstreet_kaggle" in command for command in commands)
    assert "Kaggle refresh: skipped" in reports[0][1]


def test_closed_check_runs_weekly_and_retries_after_a_failure(runner, monkeypatch, tmp_path):
    _, commands, _ = runner
    monkeypatch.setenv("SKIP_KAGGLE_REFRESH", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "true")
    record = scheduled_run.subprocess.run

    def checks_after_a_run():
        commands.clear()
        scheduled_run.run()
        return sum("operations.headcount_closed_check" in command for command in commands)

    def fail_closed_check(command, **kwargs):
        record(command, **kwargs)
        if "operations.headcount_closed_check" in command:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(scheduled_run.subprocess, "run", fail_closed_check)
    assert checks_after_a_run() == 1
    monkeypatch.setattr(scheduled_run.subprocess, "run", record)
    assert checks_after_a_run() == 1
    assert checks_after_a_run() == 0
    week_ago = time.time() - timedelta(days=7).total_seconds()
    os.utime(tmp_path / "logs" / "headcount-closed-check.done", (week_ago, week_ago))
    assert checks_after_a_run() == 1


def test_headcount_sync_budget_cannot_exceed_hard_cap(runner, monkeypatch):
    _, commands, reports = runner
    monkeypatch.setenv("HEADCOUNT_SYNC_ENABLED", "true")
    monkeypatch.setenv("HEADCOUNT_SYNC_MAX_RECORDS", "1001")

    assert scheduled_run.run() == 1
    assert not commands
    assert "must be between 1 and 1000" in reports[0][1]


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
    naps = []
    monkeypatch.setattr(scheduled_run.time, "sleep", naps.append)
    assert scheduled_run.run() == 1
    assert naps == list(scheduled_run.EMAIL_RETRY_DELAYS)


def test_email_is_retried_after_a_dropped_connection(runner, monkeypatch):
    results = iter([OSError("offline"), None])
    def send(*args):
        result = next(results)
        if result:
            raise result
    monkeypatch.setattr(scheduled_run, "send_report", send)
    monkeypatch.setattr(scheduled_run.time, "sleep", lambda seconds: None)
    assert scheduled_run.run() == 0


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
    monkeypatch.setattr(scheduled_run, "check_services", lambda counts: checks.append(counts) or [])
    assert scheduled_run.run() == 1
    assert checks
    assert "Refresh failed" in reports[0][1]


def test_backup_failure_removes_partial(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    for name in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        monkeypatch.setenv(name, "configured")
    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        monkeypatch.delenv(name, raising=False)
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "pg_dump")
    monkeypatch.setattr(scheduled_run.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        scheduled_run.backup_database()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["DATABASE_URL", "DATABASE_URL_UNPOOLED"])
def test_backup_refuses_when_pipeline_uses_a_database_url(monkeypatch, tmp_path, name):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    monkeypatch.setenv(name, "postgresql://example")
    with pytest.raises(ValueError, match="DATABASE_URL"):
        scheduled_run.backup_database()


def test_backup_archive_is_checked_and_private(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    for name in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        monkeypatch.setenv(name, "configured")
    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        monkeypatch.delenv(name, raising=False)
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
    assert scheduled_run.check_services({"jobs": 3}) == [
        "API health: OK", "Dashboard health: OK",
    ]


def test_closed_services_are_reported_without_failing(monkeypatch):
    def refuse(url):
        raise URLError(ConnectionRefusedError(61, "Connection refused"))
    monkeypatch.setattr(scheduled_run, "read_url", refuse)
    assert scheduled_run.check_services({"jobs": 3}) == [
        "API: not running (check skipped)",
        "Dashboard: not running (check skipped)",
    ]


def test_unresponsive_service_is_still_an_error(monkeypatch):
    def time_out(url):
        raise URLError(TimeoutError("timed out"))
    monkeypatch.setattr(scheduled_run, "read_url", time_out)
    with pytest.raises(URLError):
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
    for index in range(2):
        (tmp_path / f"scheduled-job-market-new-{index}.dump").touch()
    timestamp = time.time() - 15 * 24 * 60 * 60
    for path in (old, other):
        os.utime(path, (timestamp, timestamp))
    assert scheduled_run.prune_backups() == 1
    assert not old.exists()
    assert recent.exists() and other.exists()


def test_retention_keeps_newest_backups_even_when_expired(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    paths = [tmp_path / f"scheduled-job-market-{index}.dump" for index in range(5)]
    for index, path in enumerate(paths):
        path.touch()
        timestamp = time.time() - (20 + index) * 24 * 60 * 60
        os.utime(path, (timestamp, timestamp))
    assert scheduled_run.prune_backups() == 2
    assert [path.exists() for path in paths] == [True, True, True, False, False]


def test_failed_run_still_prunes_backups(runner, monkeypatch):
    _, _, reports = runner
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "main.py")
    monkeypatch.setattr(scheduled_run.subprocess, "run", fail)
    monkeypatch.setattr(scheduled_run, "prune_backups", lambda: 2)
    assert scheduled_run.run() == 1
    assert "Old backups deleted: 2" in reports[0][1]


@pytest.mark.parametrize("capabilities, power, expected", [
    ("CPU Graphics Audio Network", "Battery Power", True),
    ("CPU Network", "Battery Power", False),
    ("CPU Network", "AC Power", True),
])
def test_can_stay_awake(monkeypatch, capabilities, power, expected):
    outputs = {
        "systemstate": f"Current System Capabilities are: {capabilities}",
        "batt": f"Now drawing from '{power}'",
    }
    monkeypatch.setattr(
        scheduled_run, "command_output", lambda *command: outputs[command[-1]]
    )
    assert scheduled_run.can_stay_awake() is expected


def test_sleeping_mac_delays_the_run_until_it_wakes(monkeypatch):
    monkeypatch.setattr(scheduled_run.sys, "platform", "darwin")
    started = []
    monkeypatch.setattr(scheduled_run.subprocess, "Popen", started.append)
    states = iter([False, False, True])
    monkeypatch.setattr(scheduled_run, "can_stay_awake", lambda: next(states))
    naps = []
    monkeypatch.setattr(scheduled_run.time, "sleep", naps.append)
    scheduled_run.keep_mac_awake()
    assert started[0][0] == "caffeinate"
    assert naps == [scheduled_run.WAKE_POLL_SECONDS] * 2


def test_wait_for_wake_is_reported(runner, monkeypatch):
    _, _, reports = runner
    monkeypatch.setattr(
        scheduled_run, "keep_mac_awake", lambda: timedelta(hours=5, minutes=40)
    )
    assert scheduled_run.run() == 0
    assert "Waited 5h 40m for the Mac to wake" in reports[0][1]


def test_neon_is_backed_up_once_a_week(runner, monkeypatch, tmp_path):
    _, _, reports = runner
    backups = tmp_path / "backups"
    backups.mkdir()
    saved = backups / "scheduled-neon-1.dump"

    def save(tools):
        assert tools == Path("/tools")
        saved.touch()
        return saved

    monkeypatch.setattr(scheduled_run, "backup_neon", save)
    scheduled_run.run()
    assert not saved.exists()

    monkeypatch.setenv("NEON_PG_BIN", "/tools")
    for _ in range(2):
        assert scheduled_run.run() == 0
    last_week = time.time() - timedelta(days=7).total_seconds()
    os.utime(saved, (last_week, last_week))
    assert scheduled_run.run() == 0
    assert ["Verified Neon backup" in body for _, body in reports] == [
        False, True, False, True,
    ]


@pytest.mark.parametrize("now, due", [
    # Monday 4 January: a late Sunday run, before that week's sync.
    (datetime(2027, 1, 4, 0, 30), False),
    (datetime(2027, 1, 4, 20, 0), True),
    (datetime(2027, 1, 5, 9, 0), True),
])
def test_neon_backup_waits_for_the_monday_run(monkeypatch, tmp_path, now, due):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    saved = tmp_path / "scheduled-neon-1.dump"
    saved.touch()
    last_monday = datetime(2026, 12, 28, 20, 5).timestamp()
    os.utime(saved, (last_monday, last_monday))
    assert scheduled_run.neon_backup_due(now) is due


def test_stalled_dump_is_stopped(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(scheduled_run, "DUMP_TIMEOUT", timedelta(seconds=0.2))
    pg_dump = tmp_path / "pg_dump"
    pg_dump.write_text("#!/bin/sh\nexec sleep 30\n")
    pg_dump.chmod(0o700)
    with pytest.raises(subprocess.TimeoutExpired):
        scheduled_run.save_dump("test-", os.environ.copy(), str(pg_dump), "pg_restore")
    assert list((tmp_path / "backups").iterdir()) == []


def test_neon_backup_failure_is_reported_after_the_refresh(runner, monkeypatch):
    _, commands, reports = runner

    def fail(tools):
        raise RuntimeError("no connection")

    monkeypatch.setenv("NEON_PG_BIN", "/tools")
    monkeypatch.setattr(scheduled_run, "backup_neon", fail)
    assert scheduled_run.run() == 1
    assert commands
    assert "Neon backup failed: RuntimeError: no connection" in reports[0][1]


def test_neon_backup_keeps_the_password_out_of_the_command(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "PIPELINE_DIR", tmp_path / "pipeline")
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path / "backups")
    (tmp_path / ".env.local").write_text(
        'DATABASE_URL_UNPOOLED="postgresql://owner:s%40fe@neon.example/neondb?sslmode=verify-full"'
    )
    calls = []
    monkeypatch.setattr(
        scheduled_run.subprocess, "run",
        lambda command, **kwargs: calls.append((command, kwargs)),
    )

    backup = scheduled_run.backup_neon(Path("/tools"))

    command, options = calls[0]
    assert command[0] == "/tools/pg_dump"
    assert not any("s@fe" in part or "s%40fe" in part for part in command)
    assert options["env"]["PGPASSWORD"] == "s@fe"
    assert options["env"]["PGSSLMODE"] == "verify-full"
    assert calls[1][0][0] == "/tools/pg_restore"
    assert backup.name.startswith("scheduled-neon-")
    assert backup.stat().st_mode & 0o777 == 0o600


def test_retention_counts_neon_backups_separately(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduled_run, "BACKUP_DIR", tmp_path)
    expired = time.time() - timedelta(days=30).total_seconds()
    for prefix in ("scheduled-job-market-", "scheduled-neon-"):
        for number in range(4):
            path = tmp_path / f"{prefix}{number}.dump"
            path.touch()
            os.utime(path, (expired + number, expired + number))

    assert scheduled_run.prune_backups() == 2
    assert not (tmp_path / "scheduled-neon-0.dump").exists()
    assert (tmp_path / "scheduled-neon-1.dump").exists()
