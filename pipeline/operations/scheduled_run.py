"""Run a backed-up pipeline refresh and report its operational health."""
import resend
import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

from dotenv import load_dotenv

from database.connection import get_db_connection


PIPELINE_DIR = Path(__file__).resolve().parents[1]
BACKUP_DIR = PIPELINE_DIR.parent / "data" / "backups"
BACKUP_PREFIX = "scheduled-job-market-"
HEADCOUNT_SYNC_MAX_RECORDS_CAP = 100
load_dotenv(PIPELINE_DIR / ".env")


def required_env(name):
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} must be set")
    return value


def env_flag(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes", "on"):
        return True
    if normalized in ("false", "0", "no", "off"):
        return False
    raise ValueError(f"{name} must be set to true or false")


def headcount_sync_max_records():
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


def database_counts():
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


def backup_database():
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = os.environ.copy()
    for db_name, pg_name in (
        ("DB_HOST", "PGHOST"),
        ("DB_PORT", "PGPORT"),
        ("DB_NAME", "PGDATABASE"),
        ("DB_USER", "PGUSER"),
        ("DB_PASSWORD", "PGPASSWORD"),
    ):
        env[pg_name] = required_env(db_name)
    env["PGCONNECT_TIMEOUT"] = "10"
    env["PGAPPNAME"] = "scheduled_pipeline_backup"
    pg_dump = os.getenv("PG_DUMP", "pg_dump")
    pg_restore = os.getenv("PG_RESTORE", "pg_restore")
    name = BACKUP_PREFIX + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    fd, temporary = tempfile.mkstemp(prefix=name, suffix=".partial", dir=BACKUP_DIR)
    os.close(fd)
    temporary = Path(temporary)
    target = BACKUP_DIR / (name + ".dump")
    try:
        subprocess.run(
            [pg_dump, "--format=custom", "--no-password", "--file", str(temporary)],
            env=env, check=True,
        )
        subprocess.run(
            [pg_restore, "--list", str(temporary)],
            stdout=subprocess.DEVNULL, check=True,
        )
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def prune_backups():
    cutoff = datetime.now(timezone.utc).timestamp() - timedelta(days=14).total_seconds()
    for path in BACKUP_DIR.glob(BACKUP_PREFIX + "*.dump"):
        if path.is_file() and not path.is_symlink() and path.stat().st_mtime < cutoff:
            path.unlink()


def read_url(url):
    with urlopen(url, timeout=15) as response:
        return response.read()


def check_services(counts):
    api = os.getenv("DASHBOARD_API_URL", "http://127.0.0.1:8000").rstrip("/")
    dashboard = os.getenv("DASHBOARD_URL", "http://127.0.0.1:8501").rstrip("/")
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
    if read_url(dashboard + "/_stcore/health").strip() != b"ok":
        raise RuntimeError("Streamlit health response is not ok")


def send_report(subject, body):
    resend.api_key = required_env("RESEND_API_KEY")
    resend.Emails.send({
        "from": required_env("EMAIL_FROM"),
        "to": required_env("EMAIL_TO"),
        "subject": subject,
        "text": body,
    })


def run():
    lines = [f"Started: {datetime.now(timezone.utc).isoformat()}"]
    errors = []
    lock_path = PIPELINE_DIR.parent / "logs" / "scheduled-pipeline.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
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
                skip_kaggle = env_flag("SKIP_KAGGLE_REFRESH")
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
                        [sys.executable, "main.py"], cwd=PIPELINE_DIR, check=True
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
                else:
                    lines.append("Headcount sync: disabled")
                subprocess.run(
                    [sys.executable, "-m", "analytics.state_geojson"],
                    cwd=PIPELINE_DIR, check=True,
                )
            except Exception as exc:
                errors.append(f"Refresh failed: {type(exc).__name__}: {exc}")

            try:
                counts = database_counts()
                lines.append(f"After: {counts}")
                if counts["jobs"] == 0:
                    errors.append("No jobs found")
                if counts["pending"]:
                    errors.append(f"Pending raw records: {counts['pending']}")
                check_services(counts)
                lines.append("API and dashboard health: OK")
            except Exception as exc:
                errors.append(f"Post-run check failed: {type(exc).__name__}: {exc}")

            if not errors:
                try:
                    prune_backups()
                except OSError as exc:
                    errors.append(f"Backup retention failed: {exc}")

        status = "FAILURE" if errors else "SUCCESS"
        lines.extend(errors)
        lines.append(f"Finished: {datetime.now(timezone.utc).isoformat()}")
        report = "\n".join(lines)
        print(f"Scheduled pipeline {status}\n{report}", flush=True)
        try:
            send_report(f"Malaysia jobs pipeline: {status}", report)
        except Exception as exc:
            print(f"Email delivery failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    load_dotenv(PIPELINE_DIR / ".env", override=True)
    return run()


if __name__ == "__main__":
    sys.exit(main())
