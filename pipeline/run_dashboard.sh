#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${DB_NAME:-}" ]]; then
    echo "Set DB_NAME before running the dashboard." >&2
    echo "Example: DB_NAME=job_market_kaggle_smoke bash run_dashboard.sh" >&2
    exit 1
fi

cd "$(dirname "$0")"

venv/bin/python -m enrichment.classify_roles
venv/bin/python -m enrichment.extract_benefits
venv/bin/python -m analytics.state_geojson

venv/bin/python -m uvicorn api.app:app \
    --host 127.0.0.1 \
    --port 8000 &
api_pid=$!

cleanup() {
    if kill -0 "$api_pid" 2>/dev/null; then
        kill "$api_pid"
        wait "$api_pid" || true
    fi
}
trap cleanup EXIT

api_ready=0
for _ in {1..50}; do
    if curl --fail --silent http://127.0.0.1:8000/health >/dev/null; then
        api_ready=1
        break
    fi
    if ! kill -0 "$api_pid" 2>/dev/null; then
        echo "The dashboard API stopped before becoming ready." >&2
        wait "$api_pid" || true
        exit 1
    fi
    sleep 0.2
done

if [[ "$api_ready" != 1 ]]; then
    echo "The dashboard API did not become ready at 127.0.0.1:8000." >&2
    exit 1
fi

venv/bin/python -m streamlit run dashboard/app.py
