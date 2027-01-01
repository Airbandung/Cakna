"""Install the daily launchd schedule for the local pipeline."""

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values


PIPELINE_DIR = Path(__file__).resolve().parents[1]
LABEL = "local.malaysia-tech-jobs.pipeline"


def main() -> None:
    """Check that everything is ready, then schedule a run every day at 20:00."""
    if sys.platform != "darwin":
        raise RuntimeError("The launchd schedule requires macOS")
    config_path = PIPELINE_DIR / ".env"
    if not config_path.is_file():
        raise RuntimeError("Create pipeline/.env before installing the schedule")
    if config_path.stat().st_mode & 0o077:
        raise RuntimeError("Restrict pipeline/.env permissions with chmod 600")
    config = dotenv_values(config_path)
    for name in (
        "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD",
        "RESEND_API_KEY", "EMAIL_FROM", "EMAIL_TO",
    ):
        if not config.get(name):
            raise RuntimeError(f"Set {name} in pipeline/.env before installation")
    tools = {}
    for setting, default in (("PG_DUMP", "pg_dump"), ("PG_RESTORE", "pg_restore")):
        executable = config.get(setting) or default
        resolved = shutil.which(executable)
        if not resolved:
            raise RuntimeError(f"{setting} executable not found: {executable}")
        tools[setting] = str(Path(resolved).resolve())
    python = PIPELINE_DIR / "venv" / "bin" / "python"
    if not python.is_file():
        raise RuntimeError("Create pipeline/venv before installing the schedule")
    logs = PIPELINE_DIR.parent / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    plist = agents / f"{LABEL}.plist"
    if plist.exists():
        raise RuntimeError(f"Schedule already exists: {plist}; uninstall it first")
    job = {
        "Label": LABEL,
        "ProgramArguments": [str(python), "-m", "operations.scheduled_run"],
        "WorkingDirectory": str(PIPELINE_DIR),
        "EnvironmentVariables": {
            "PATH": os.pathsep.join(
                dict.fromkeys(
                    [str(Path(tool).parent) for tool in tools.values()]
                    + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
                )
            )
        },
        "StartCalendarInterval": {"Hour": 20, "Minute": 0},
        "StandardOutPath": str(logs / "scheduled-pipeline.log"),
        "StandardErrorPath": str(logs / "scheduled-pipeline-error.log"),
    }
    with plist.open("xb") as file:
        plistlib.dump(job, file)
    try:
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True)
    except (OSError, subprocess.CalledProcessError):
        plist.unlink()
        raise
    print(f"Installed {LABEL}; runs at 20:00 in the Mac's local time zone.")


if __name__ == "__main__":
    main()
