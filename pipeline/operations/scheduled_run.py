"""Run a backed-up pipeline refresh and report its operational health."""
import resend
import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from dotenv import dotenv_values, load_dotenv
from psycopg2.extensions import parse_dsn

from database.connection import get_db_connection


PIPELINE_DIR = Path(__file__).resolve().parents[1]
BACKUP_DIR = PIPELINE_DIR.parent / "data" / "backups"
BACKUP_PREFIX = "scheduled-job-market-"
NEON_BACKUP_PREFIX = "scheduled-neon-"
HEADCOUNT_SYNC_MAX_RECORDS_CAP = 1000
BACKUP_RETENTION = timedelta(days=14)
MIN_BACKUPS_KEPT = 3
DUMP_TIMEOUT = timedelta(minutes=30)
WAKE_POLL_SECONDS = 30
EMAIL_RETRY_DELAYS = (30, 120)
# Just under a week, so a run that starts a little early still counts.
CLOSED_CHECK_INTERVAL = timedelta(days=6, hours=12)
load_dotenv(PIPELINE_DIR / ".env")


def required_env(name: str) -> str:
    """Read a setting that must not be empty."""
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} must be set")
    return value


def env_flag(name: str, default: bool = False) -> bool:
    """Read an on/off setting."""
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes", "on"):
        return True
    if normalized in ("false", "0", "no", "off"):
        return False
    raise ValueError(f"{name} must be set to true or false")


def headcount_sync_max_records() -> int:
    """Read how many Headcount records one run may fetch."""
    value = os.getenv("HEADCOUNT_SYNC_MAX_RECORDS", "100")
    try:
        max_records = int(value)
    except ValueError as exc:
        raise ValueError("HEADCOUNT_SYNC_MAX_RECORDS must be an integer") from exc
    if not 1 <= max_records <= HEADCOUNT_SYNC_MAX_RECORDS_CAP:
        raise ValueError(
            "HEADCOUNT_SYNC_MAX_RECORDS must be between 1 and "
            f"{HEADCOUNT_SYNC_MAX_RECORDS_CAP}"
        )
    return max_records


def command_output(*command: str) -> str:
    """Run a command and return what it prints."""
    return subprocess.run(
        command, capture_output=True, text=True, check=True, timeout=30
    ).stdout


def can_stay_awake() -> bool:
    """Tell whether the Mac is fully awake, or on power that can hold it awake.

    launchd also starts jobs during the few-second maintenance wakes of a sleeping
    Mac. On battery nothing can extend those, so work started there stalls.
    """
    capabilities = command_output("pmset", "-g", "systemstate")
    if "Capabilities" not in capabilities or "Graphics" in capabilities:
        return True
    return "AC Power" in command_output("pmset", "-g", "batt")


def keep_mac_awake() -> timedelta:
    """Block sleep until this process exits, then wait for a usable wake.

    Returns the time spent waiting. Closing the lid on battery still sleeps the Mac.
    """
    if sys.platform != "darwin":
        return timedelta(0)
    started = datetime.now(timezone.utc)
    try:
        subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())])
        while not can_stay_awake():
            time.sleep(WAKE_POLL_SECONDS)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Sleep handling unavailable: {exc}", file=sys.stderr, flush=True)
    return datetime.now(timezone.utc) - started


def headcount_checkpoint() -> str:
    """Return the time up to which Headcount changes have been loaded."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT last_successful_until FROM headcount_sync_state "
                "WHERE scope = 'headcountlabs'"
            )
            row = cursor.fetchone()
            return row[0].isoformat() if row else "none"
    finally:
        conn.close()


def closed_check_due(marker: Path) -> bool:
    """Tell whether it is time for the weekly check for closed jobs."""
    return (
        not marker.exists()
        or time.time() - marker.stat().st_mtime
        >= CLOSED_CHECK_INTERVAL.total_seconds()
    )


def database_counts() -> dict[str, int]:
    """Count the raw, cleaned and waiting jobs."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT (SELECT COUNT(*) FROM raw_jobs),
                       (SELECT COUNT(*) FROM jobs),
                       (SELECT COUNT(*) FROM raw_jobs
                        WHERE processing_status = 'pending')
                """
            )
            raw, jobs, pending = cursor.fetchone()
            return {"raw_jobs": raw, "jobs": jobs, "pending": pending}
    finally:
        conn.close()


def backup_database() -> Path:
    """Save a copy of the database and check that the file can be read."""
    # The pipeline prefers these URLs, but pg_dump below only backs up DB_*.
    if os.getenv("DATABASE_URL_UNPOOLED") or os.getenv("DATABASE_URL"):
        raise ValueError(
            "Unset DATABASE_URL and DATABASE_URL_UNPOOLED: scheduled backups only "
            "cover the DB_* database"
        )
    env = os.environ.copy()
    for db_name, pg_name in (
        ("DB_HOST", "PGHOST"),
        ("DB_PORT", "PGPORT"),
        ("DB_NAME", "PGDATABASE"),
        ("DB_USER", "PGUSER"),
        ("DB_PASSWORD", "PGPASSWORD"),
    ):
        env[pg_name] = required_env(db_name)
    return save_dump(
        BACKUP_PREFIX,
        env,
        os.getenv("PG_DUMP", "pg_dump"),
        os.getenv("PG_RESTORE", "pg_restore"),
    )


def neon_backup_due(now: datetime) -> bool:
    """Tell whether Neon still needs a backup since its last weekly sync."""
    # The sync is set for Monday 02:00 but GitHub can start it hours late, so count
    # from the Monday 20:00 run. A Sunday run delayed past midnight is then too early.
    week_start = (now - timedelta(days=now.weekday())).replace(
        hour=20, minute=0, second=0, microsecond=0
    )
    if week_start > now:
        week_start -= timedelta(days=7)
    return not any(
        datetime.fromtimestamp(path.stat().st_mtime) >= week_start
        for path in BACKUP_DIR.glob(NEON_BACKUP_PREFIX + "*.dump")
    )


def backup_neon(tools: Path) -> Path:
    """Save a copy of the Neon database named in the project's .env.local."""
    url = dotenv_values(PIPELINE_DIR.parent / ".env.local").get("DATABASE_URL_UNPOOLED")
    if not url:
        raise ValueError("DATABASE_URL_UNPOOLED must be set in .env.local")
    dsn = parse_dsn(url)
    # Passed as settings, because other programs can read command arguments.
    env = os.environ | {
        "PGHOST": dsn["host"],
        "PGPORT": dsn.get("port", "5432"),
        "PGDATABASE": dsn["dbname"],
        "PGUSER": dsn["user"],
        "PGPASSWORD": dsn["password"],
        "PGSSLMODE": dsn.get("sslmode", "require"),
    }
    return save_dump(
        NEON_BACKUP_PREFIX, env, str(tools / "pg_dump"), str(tools / "pg_restore")
    )


def save_dump(prefix: str, env: dict[str, str], pg_dump: str, pg_restore: str) -> Path:
    """Dump the database in env to a private file and check that it can be read."""
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    env["PGCONNECT_TIMEOUT"] = "10"
    env["PGAPPNAME"] = "scheduled_pipeline_backup"
    name = prefix + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    fd, temporary = tempfile.mkstemp(prefix=name, suffix=".partial", dir=BACKUP_DIR)
    os.close(fd)
    temporary = Path(temporary)
    target = BACKUP_DIR / (name + ".dump")
    try:
        subprocess.run(
            [pg_dump, "--format=custom", "--no-password", "--file", str(temporary)],
            env=env, check=True, timeout=DUMP_TIMEOUT.total_seconds(),
        )
        subprocess.run(
            [pg_restore, "--list", str(temporary)],
            stdout=subprocess.DEVNULL, check=True,
        )
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def prune_backups() -> int:
    """Delete expired scheduled backups, always keeping the newest few of each kind."""
    cutoff = datetime.now(timezone.utc).timestamp() - BACKUP_RETENTION.total_seconds()
    expired = []
    for prefix in (BACKUP_PREFIX, NEON_BACKUP_PREFIX):
        backups = sorted(
            (
                path for path in BACKUP_DIR.glob(prefix + "*.dump")
                if path.is_file() and not path.is_symlink()
            ),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        expired += [
            path for path in backups[MIN_BACKUPS_KEPT:] if path.stat().st_mtime < cutoff
        ]
    for path in expired:
        path.unlink()
    return len(expired)


def read_url(url: str) -> bytes:
    """Fetch a web address and return its content."""
    with urlopen(url, timeout=15) as response:
        return response.read()


def is_not_running(exc: Exception) -> bool:
    """Tell whether the error means the service is simply switched off."""
    return isinstance(exc, URLError) and isinstance(exc.reason, ConnectionRefusedError)


def check_services(counts: dict[str, int]) -> list[str]:
    """Check the API and dashboard, returning a status line for each.

    A closed service is reported but is not an error; a running one that is
    unhealthy or returns bad data raises.
    """
    statuses = []
    for name, check in (
        ("API", lambda: check_api(counts)),
        ("Dashboard", check_dashboard),
    ):
        try:
            check()
        except URLError as exc:
            if not is_not_running(exc):
                raise
            statuses.append(f"{name}: not running (check skipped)")
        else:
            statuses.append(f"{name} health: OK")
    return statuses


def check_api(counts: dict[str, int]) -> None:
    """Check that the API works and its numbers make sense."""
    api = os.getenv("DASHBOARD_API_URL", "http://127.0.0.1:8000").rstrip("/")
    health = json.loads(read_url(api + "/health"))
    if health.get("status") != "ok":
        raise RuntimeError("API health response is not ok")
    data = json.loads(read_url(api + "/api/dashboard"))
    required = ("tech_jobs", "state_counts", "unlocated_jobs", "top_skills", "role_counts")
    total_listings = data.get("total_listings")
    if (
        not isinstance(total_listings, int)
        or isinstance(total_listings, bool)
        or total_listings > counts["jobs"]
        or any(key not in data for key in required)
    ):
        raise RuntimeError(
            "Dashboard API data is incomplete or listing count exceeds database count"
        )


def check_dashboard() -> None:
    """Check that the dashboard says it is working."""
    dashboard = os.getenv("DASHBOARD_URL", "http://127.0.0.1:8501").rstrip("/")
    if read_url(dashboard + "/_stcore/health").strip() != b"ok":
        raise RuntimeError("Streamlit health response is not ok")


def send_report(subject: str, body: str) -> None:
    """Send the report by email."""
    resend.api_key = required_env("RESEND_API_KEY")
    resend.Emails.send({
        "from": required_env("EMAIL_FROM"),
        "to": required_env("EMAIL_TO"),
        "subject": subject,
        "text": body,
    })


def deliver_report(subject: str, body: str) -> None:
    """Send the report, trying again if it fails."""
    for delay in EMAIL_RETRY_DELAYS:
        try:
            return send_report(subject, body)
        except Exception as exc:
            print(
                f"Email attempt failed ({type(exc).__name__}); retrying in {delay}s",
                file=sys.stderr, flush=True,
            )
            time.sleep(delay)
    return send_report(subject, body)


def run() -> int:
    """Back up, update the jobs, check the results and email a report."""
    waited = keep_mac_awake()
    lines = [f"Started: {datetime.now(timezone.utc).isoformat()}"]
    if waited >= timedelta(minutes=1):
        minutes = int(waited.total_seconds() // 60)
        lines.append(f"Waited {minutes // 60}h {minutes % 60}m for the Mac to wake")
    errors = []
    lock_path = PIPELINE_DIR.parent / "logs" / "scheduled-pipeline.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    # The lock file stops two runs from working at the same time.
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            errors.append("Another scheduled run is already running")
        else:
            try:
                # Fail before touching the database if notification is not configured.
                for name in ("RESEND_API_KEY", "EMAIL_FROM", "EMAIL_TO"):
                    required_env(name)
                skip_kaggle = env_flag("SKIP_KAGGLE_REFRESH", default=True)
                headcount_sync_enabled = env_flag("HEADCOUNT_SYNC_ENABLED")
                max_records = (
                    headcount_sync_max_records() if headcount_sync_enabled else None
                )
                lines.append(f"Before: {database_counts()}")
                backup = backup_database()
                lines.append(f"Verified backup: {backup}")
                if skip_kaggle:
                    lines.append("Kaggle refresh: skipped")
                else:
                    subprocess.run(
                        [sys.executable, "main.py", "--source", "jobstreet_kaggle"],
                        cwd=PIPELINE_DIR,
                        check=True,
                    )
                if headcount_sync_enabled:
                    lines.append(f"Headcount sync: enabled (max_records={max_records})")
                    subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "operations.headcount_sync",
                            "--max-records",
                            str(max_records),
                        ],
                        cwd=PIPELINE_DIR,
                        check=True,
                    )
                    lines.append(f"Headcount synced through: {headcount_checkpoint()}")
                else:
                    lines.append("Headcount sync: disabled")
                subprocess.run(
                    [sys.executable, "-m", "analytics.state_geojson"],
                    cwd=PIPELINE_DIR, check=True,
                )
                closed_check_marker = lock_path.with_name("headcount-closed-check.done")
                if headcount_sync_enabled and closed_check_due(closed_check_marker):
                    subprocess.run(
                        [sys.executable, "-m", "operations.headcount_closed_check"],
                        cwd=PIPELINE_DIR, check=True,
                    )
                    closed_check_marker.touch()
                    lines.append("Headcount closed-job check: done")
            except Exception as exc:
                errors.append(f"Refresh failed: {type(exc).__name__}: {exc}")

            # Kept apart, so a Neon problem does not stop the local refresh.
            neon_tools = os.getenv("NEON_PG_BIN")
            try:
                if neon_tools and neon_backup_due(datetime.now()):
                    lines.append(f"Verified Neon backup: {backup_neon(Path(neon_tools))}")
            except Exception as exc:
                errors.append(f"Neon backup failed: {type(exc).__name__}: {exc}")

            try:
                counts = database_counts()
                lines.append(f"After: {counts}")
                if counts["jobs"] == 0:
                    errors.append("No jobs found")
                if counts["pending"]:
                    errors.append(f"Pending raw records: {counts['pending']}")
                lines.extend(check_services(counts))
            except Exception as exc:
                errors.append(f"Post-run check failed: {type(exc).__name__}: {exc}")

            try:
                removed = prune_backups()
                if removed:
                    lines.append(f"Old backups deleted: {removed}")
            except OSError as exc:
                errors.append(f"Backup retention failed: {exc}")

        status = "FAILURE" if errors else "SUCCESS"
        lines.extend(errors)
        lines.append(f"Finished: {datetime.now(timezone.utc).isoformat()}")
        report = "\n".join(lines)
        print(f"Scheduled pipeline {status}\n{report}", flush=True)
        try:
            deliver_report(f"Malaysia jobs pipeline: {status}", report)
        except Exception as exc:
            print(f"Email delivery failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    load_dotenv(PIPELINE_DIR / ".env", override=True)
    return run()


if __name__ == "__main__":
    sys.exit(main())
