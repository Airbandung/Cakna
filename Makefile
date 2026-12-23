PYTHON ?= venv/bin/python

.PHONY: lint test test-roles dashboard geojson

lint:
	cd pipeline && $(PYTHON) -m ruff check .

test:
	@test "$${DB_NAME:-}" = job_market_smoke || { echo "Set DB_NAME=job_market_smoke before running the full suite." >&2; exit 1; }
	cd pipeline && $(PYTHON) -m pytest -q tests

test-roles:
	cd pipeline && $(PYTHON) -m pytest -q tests/test_role_classification.py tests/test_role_workflow.py

dashboard:
	@test -n "$${DB_NAME:-}" || { echo "Set DB_NAME before launching the dashboard." >&2; exit 1; }
	cd pipeline && bash run_dashboard.sh

geojson:
	@test -n "$${DB_NAME:-}" || { echo "Set DB_NAME before exporting GeoJSON." >&2; exit 1; }
	cd pipeline && $(PYTHON) -m analytics.state_geojson
