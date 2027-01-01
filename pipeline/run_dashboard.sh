#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${DB_NAME:-}" && -z "${DATABASE_URL:-}" && -z "${DATABASE_URL_UNPOOLED:-}" ]]; then
    echo "Set DB_NAME (local) or DATABASE_URL/DATABASE_URL_UNPOOLED (Neon) before running the dashboard." >&2
    echo "Local example: DB_NAME=job_market bash run_dashboard.sh" >&2
    echo "Neon example:  set -a; source ../.env.local; set +a; bash run_dashboard.sh" >&2
    exit 1
fi

cd "$(dirname "$0")"

# Choose which Python to use: PYTHON if set, then the project's own copy.
if [[ -n "${PYTHON:-}" ]]; then
    python_bin="$PYTHON"
elif [[ -x venv/bin/python ]]; then
    python_bin="venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    python_bin="python3"
else
    python_bin="python"
fi

api_port="${DASHBOARD_API_PORT:-8000}"
dashboard_port="${DASHBOARD_PORT:-8501}"

# Exported even when off, so a value in .env cannot turn the demo on.
export DEMO_ARCHIVE="${DEMO_ARCHIVE:-0}"
if [[ "$DEMO_ARCHIVE" == 1 ]]; then
    # Local only, so the network cannot skip the login on the Cloudflare tunnel.
    export STREAMLIT_SERVER_ADDRESS=127.0.0.1
fi

# Make sure both ports are free before starting anything.
"$python_bin" - "$api_port" "$dashboard_port" <<'PY'
import socket
import sys

sockets = []
try:
    for label, value in zip(("API", "dashboard"), sys.argv[1:]):
        if not value.isdecimal() or not 1 <= int(value) <= 65535:
            raise SystemExit(f"Invalid {label} port: {value}")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sockets.append(sock)
        try:
            sock.bind(("127.0.0.1", int(value)))
        except OSError as exc:
            raise SystemExit(
                f"The {label} port {value} is unavailable: {exc}. "
                "Stop the existing service or choose different ports using "
                "DASHBOARD_API_PORT and DASHBOARD_PORT."
            ) from exc
finally:
    for sock in sockets:
        sock.close()
PY

export DASHBOARD_API_URL="${DASHBOARD_API_URL:-http://127.0.0.1:$api_port}"

# Refresh the map file.
"$python_bin" -m analytics.state_geojson

# Start the API in the background, and stop it when this script ends.
"$python_bin" -m uvicorn api.app:app \
    --host 127.0.0.1 \
    --port "$api_port" &
api_pid=$!

cleanup() {
    if kill -0 "$api_pid" 2>/dev/null; then
        kill "$api_pid"
        wait "$api_pid" || true
    fi
}
trap cleanup EXIT

# Wait for the API to be ready, up to 50 tries.
api_ready=0
for _ in {1..50}; do
    if ! kill -0 "$api_pid" 2>/dev/null; then
        echo "The dashboard API stopped before becoming ready." >&2
        wait "$api_pid" || true
        exit 1
    fi
    if health_response=$(curl --fail --silent --max-time 2 "http://127.0.0.1:$api_port/health"); then
        if ! printf '%s' "$health_response" | "$python_bin" -c \
            'import json, sys; data = json.load(sys.stdin); sys.exit(0 if data.get("status") == "ok" and data.get("pid") == int(sys.argv[1]) else 1)' \
            "$api_pid"; then
            echo "Another API responded on port $api_port; refusing to use it." >&2
            exit 1
        fi
        api_ready=1
        break
    fi
    sleep 0.2
done

if [[ "$api_ready" != 1 ]]; then
    echo "The dashboard API did not become ready at 127.0.0.1:$api_port." >&2
    exit 1
fi

# The dashboard is public, so keep tracebacks in this terminal only.
"$python_bin" -m streamlit run dashboard/app.py --server.port "$dashboard_port" \
    --client.showErrorDetails none
