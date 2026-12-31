import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest


LAUNCHER = Path(__file__).resolve().parents[1] / "run_dashboard.sh"


def available_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_launcher_rejects_an_occupied_api_port() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        env = {
            **os.environ,
            "DB_NAME": "job_market_smoke",
            "DASHBOARD_API_PORT": str(listener.getsockname()[1]),
            "DASHBOARD_PORT": str(available_port()),
        }
        result = subprocess.run(
            ["bash", str(LAUNCHER)],
            env=env,
            text=True,
            capture_output=True,
            timeout=10,
        )

    assert result.returncode != 0
    assert "API port" in result.stderr
    assert "unavailable" in result.stderr


def test_launcher_refuses_the_archive_demo_on_the_public_port() -> None:
    result = subprocess.run(
        ["bash", str(LAUNCHER)],
        env={
            **os.environ, "DB_NAME": "job_market_smoke",
            "DEMO_ARCHIVE": "1", "DASHBOARD_PORT": "8501",
        },
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode != 0
    assert "must stay private" in result.stderr


@pytest.mark.parametrize(("setting", "served"), [("", False), ("0", False), ("1", True)])
def test_archive_is_served_only_in_a_demo(setting: str, served: bool) -> None:
    result = subprocess.run(
        [sys.executable, "-c", "from api.sql import PUBLIC_SOURCE_SQL as s; print(s)"],
        cwd=LAUNCHER.parent,
        env={**os.environ, "DEMO_ARCHIVE": setting},
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )

    assert ("jobstreet_kaggle" in result.stdout) is served


def test_launcher_accepts_database_url_without_db_name() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        env = {**os.environ}
        env.pop("DB_NAME", None)
        env.pop("DATABASE_URL_UNPOOLED", None)
        env["DATABASE_URL"] = "postgresql://user:pass@ep-pooler.example/neondb"
        env["DASHBOARD_API_PORT"] = str(listener.getsockname()[1])
        env["DASHBOARD_PORT"] = str(available_port())
        result = subprocess.run(
            ["bash", str(LAUNCHER)],
            env=env,
            text=True,
            capture_output=True,
            timeout=10,
        )

    assert result.returncode != 0
    assert "API port" in result.stderr
    assert "unavailable" in result.stderr


def test_launcher_requires_database_selector() -> None:
    env = {**os.environ}
    env.pop("DB_NAME", None)
    env.pop("DATABASE_URL", None)
    env.pop("DATABASE_URL_UNPOOLED", None)
    result = subprocess.run(
        ["bash", str(LAUNCHER)],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode != 0
    assert "DB_NAME" in result.stderr
    assert "DATABASE_URL" in result.stderr


@pytest.mark.parametrize("owns_health", [False, True])
def test_launcher_requires_its_own_healthy_api(tmp_path, owns_health) -> None:
    launcher = tmp_path / "run_dashboard.sh"
    shutil.copyfile(LAUNCHER, launcher)
    python = tmp_path / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-m" ] && [ "$2" = "analytics.state_geojson" ]; then exit 0; fi\n'
        'if [ "$1" = "-m" ] && [ "$2" = "uvicorn" ]; then '
        'echo "$$" > "$FAKE_API_PID_FILE"; exec sleep 15; fi\n'
        'if [ "$1" = "-m" ] && [ "$2" = "streamlit" ]; then '
        'printf "dashboard=%s api=%s\\n" "$6" "$DASHBOARD_API_URL"; exit 0; fi\n'
        f'exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    python.chmod(0o755)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl = fake_bin / "curl"
    curl.write_text(
        "#!/bin/sh\n"
        '[ -f "$FAKE_API_PID_FILE" ] || exit 7\n'
        + (
            'printf \'{"status":"ok","pid":%s}\' "$(cat "$FAKE_API_PID_FILE")"\n'
            if owns_health
            else 'printf \'%s\' \'{"status":"ok","pid":-1}\'\n'
        ),
        encoding="utf-8",
    )
    curl.chmod(0o755)
    api_port = available_port()
    dashboard_port = available_port()
    while dashboard_port == api_port:
        dashboard_port = available_port()
    env = {
        **os.environ,
        "DB_NAME": "job_market_smoke",
        "DASHBOARD_API_PORT": str(api_port),
        "DASHBOARD_PORT": str(dashboard_port),
        "DASHBOARD_API_URL": f"http://127.0.0.1:{api_port}",
        "FAKE_API_PID_FILE": str(tmp_path / "api.pid"),
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
    }

    result = subprocess.run(
        ["bash", str(launcher)],
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )

    if owns_health:
        assert result.returncode == 0
        assert f"dashboard={dashboard_port}" in result.stdout
        assert f"api=http://127.0.0.1:{api_port}" in result.stdout
    else:
        assert result.returncode != 0
        assert "Another API responded" in result.stderr
