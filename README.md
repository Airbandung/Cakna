# CAKNA - Malaysia Tech Jobs Data Pipeline

An end-to-end Python data pipeline for ingesting Malaysian job listings,
normalizing locations and salaries, enriching listings with roles, skills,
requirements and benefits, and presenting the result through a Streamlit
dashboard backed by FastAPI.

## What it includes

- Kaggle, HeadcountLabs API and local-CSV ingestion
- PostgreSQL/PostGIS storage
- Malaysian state and district boundary loading
- Location alias and state resolution
- Salary parsing and work-arrangement normalization
- Technology-role classification with title matching and QA description context
- Technical skill extraction
- Language and education requirement extraction
- Benefits extraction
- State job summaries, skill trends, and GeoJSON export
- FastAPI dashboard, search, analytics, and skill-match endpoints (with PostgreSQL connection pooling)
- Interactive Streamlit map, statistics dashboard, and nationwide job search
- Optional local launchd refresh with backup and health reporting

## Architecture

```text
Kaggle dataset, HeadcountLabs API or local CSV
          |
          v
Bronze: raw_jobs (JSONB)
          |
          v
Silver: companies, locations, jobs
          |
          +--> job_roles / job_role_mapping
          +--> skills / job_skills
          +--> job_requirements
          +--> benefits / job_benefits
          |
          v
Gold: state_job_summary
          |
          v
FastAPI + Streamlit dashboard
```

Detailed guides:

- [System architecture](docs/architecture.md)
- [ETL pipeline](docs/etl-pipeline.md)
- [Database design](docs/database-design.md)
- [Neon setup](docs/neon.md)
- [Role classification](docs/role-classification.md)
- [Location normalization](docs/location-normalization.md)
- [Analytics and dashboard](docs/analytics.md)
- [Scheduled operations](docs/scheduled-operations.md)
- [Changelog](CHANGELOG.md)

## Technology

| Area | Technology |
| --- | --- |
| Language | Python |
| DataFrame processing | pandas |
| Database | PostgreSQL |
| Spatial data | PostGIS, GeoPandas, Shapely |
| API | FastAPI, Uvicorn |
| Dashboard | Streamlit, Folium, Plotly |
| Containers | Docker Compose |
| Source | Kaggle JobStreet archive, HeadcountLabs API or local CSV |

## Prerequisites

- Python 3.10–3.14 (the CI test matrix)
- PostgreSQL 15+ with PostGIS
- Docker or a local PostgreSQL/PostGIS installation
- Kaggle access only when downloading the default dataset

## Start PostgreSQL with Docker

The included Compose file creates a `job_market` database:

```bash
docker compose up -d db
docker compose ps
```

The database accepts connections only from this computer. Its default password
is public, so change it with `ALTER ROLE` and update `DB_PASSWORD` in
`pipeline/.env` if you store anything private.

Create a clean database schema from the target schema:

```bash
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/schema.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/002_add_skill_alias_catalog.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/003_add_web_development_skills.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/004_add_enrichment_catalogs.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/005_add_networking_skills.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/006_add_dotnet_cpp_skills.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/007_expand_role_catalog.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/008_add_job_url.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/009_add_headcount_sync_state.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/010_add_headcount_baseline.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/012_add_job_search_indexes.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/013_add_mobile_observability_skills.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/014_expand_role_catalog_specialties.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/015_add_excel_context_match.sql
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/migrations/016_add_api_performance_indexes.sql
```

For fresh databases, you can also run `bash pipeline/database/apply_schema.sh "postgresql://admin:admin123@localhost:5432/job_market"` to apply `schema.sql` and the ordered migrations in one step.

The schema file is a clean-schema definition, not a migration script. Apply
the migrations after creating a new schema; apply them in order to an existing
database as well. Back up existing databases before migrating. Migration 004
is required before running the updated ETL or dashboard. Migrations 005, 006,
and 013 add networking, programming, mobile, CI/CD, and observability skills;
they can be tested on `job_market_smoke` before applying them to production.
Apply the same migrations to `job_market_smoke` before running database smoke tests.
Migrations 009 and 010 add the opt-in Headcount update and resumable-baseline
state tables. Migration 011 is retained for databases that used the former
changes-feed cursor, but it is not required by the current poller.

## Install dependencies

Create the project virtual environment inside `pipeline/`:

```bash
cd pipeline
python -m venv venv
venv/bin/python -m pip install --upgrade pip
venv/bin/python -m pip install -r requirement.txt
```

Use the equivalent `venv\Scripts\python` command on Windows.
Direct dependencies are pinned in `requirement.txt` (for Python 3.10–3.14 CI).
A Python 3.14 runtime snapshot with transitive dependencies is also provided
in `pipeline/requirements.lock`.

## Configure database access

Create `pipeline/.env` or export these variables:

```dotenv
DB_HOST=localhost
DB_PORT=5432
DB_NAME=job_market
DB_USER=admin
DB_PASSWORD=admin123
```

Copy [`.env.example`](.env.example) as a starting point:

```bash
cp .env.example pipeline/.env
```

The dashboard also accepts `DASHBOARD_API_URL` and defaults to
`http://127.0.0.1:8000`.

Set `DB_NAME` explicitly for pipeline and dashboard commands to avoid
connecting to the wrong database.

For hosted Neon (Lakebase Postgres), `pipeline/database/connection.py` also
supports `DATABASE_URL_UNPOOLED` (preferred for pipeline/ETL work) and
`DATABASE_URL` (preferred for the FastAPI connection pool). See
[Neon setup](docs/neon.md) for project details, branching, and backup restore
steps.

To ingest HeadcountLabs listings, set `HEADCOUNTLABS_API_KEY` in
`pipeline/.env` and run the pipeline with `--source headcountlabs`. The API key
is required only for this source.
The source is filtered to Malaysian records and searches data engineer,
analytics engineer, software engineer, software developer and backend developer
titles (including back-end spelling variants), then follows cursor pagination.
Use `--limit` to cap accepted records;
the API may return and charge for additional records due to local filtering and
full-page pagination.
For resumable baseline collection, saved review records, and opt-in update
polling, see [ETL pipeline](docs/etl-pipeline.md#resumable-headcount-baseline).

## Load geography and run the pipeline

From `pipeline/`:

```bash
DB_NAME=job_market venv/bin/python ingestion/load_geo_boundaries.py
DB_NAME=job_market venv/bin/python main.py --input-csv tests/fixtures/smoke_jobs.csv
DB_NAME=job_market venv/bin/python main.py --source headcountlabs --limit 100
```

Without `--input-csv`, the entry point downloads:

```text
azraimohamad/jobstreet-all-job-dataset
```

Useful options:

```bash
DB_NAME=job_market venv/bin/python main.py --limit 25
DB_NAME=job_market venv/bin/python main.py --input-csv path/to/jobs.csv
DB_NAME=job_market venv/bin/python main.py --input-csv path/to/jobs.csv --reprocess
```

- `--limit` limits input rows. It does not limit pending raw jobs or later
  database-wide enrichment.
- `--reprocess` marks matching input job IDs pending and re-runs
  transformation. Use it after transformation-rule changes.
- Unchanged records are left as-is; changed raw records are re-transformed.
- Conflicting duplicate job IDs in one input are rejected.
- Avoid running overlapping refreshes against one database.

## Scheduled local refresh

The macOS launchd setup backs up the database before each daily refresh,
checks job counts, pending records and the running API and dashboard, and emails
the outcome. See [scheduled operations](docs/scheduled-operations.md) for
Resend configuration, installation, backup restoration and limitations.

## Refreshing benefits

A normal benefit run adds detected tags and preserves existing tags.
To replace every benefit tag using the current rules:

```bash
DB_NAME=job_market venv/bin/python -m enrichment.extract_benefits --rebuild
```

Back up the database first. `--rebuild` removes manually added benefit tags
as well as extracted tags.

## Start the dashboard

```bash
cd pipeline
DB_NAME=job_market bash run_dashboard.sh
```

The script exports the state GeoJSON, starts FastAPI on `127.0.0.1:8000`, and
starts Streamlit. It does not classify jobs or extract tags: run the ETL first
to refresh those results. Press `Ctrl+C` to stop both processes.

If the default ports are in use, run a separate instance with:

```bash
DB_NAME=job_market_smoke DASHBOARD_API_PORT=8002 DASHBOARD_PORT=8502 \
  bash run_dashboard.sh
```

Then open `http://127.0.0.1:8502`. The launcher defaults `DASHBOARD_API_URL`
to its API port; an explicitly set `DASHBOARD_API_URL` takes precedence.

For the environment switch buttons, run both instances separately. The
production dashboard (`job_market`) shows its button only when
`DEVELOPER_DASHBOARD_URL` is set. The developer dashboard (`job_market_smoke`)
links to `PRODUCTION_DASHBOARD_URL`, or `http://127.0.0.1:8501` by default. Set
these in the shell that starts the dashboard. The buttons open the
other dashboard in a new tab; they do not start it or change its database.

Job cards show the source stored in the database. Smoke-test fixture jobs use
the `jobstreet_kaggle` source label even though they are synthetic. Restart
the dashboard and its API after updating their code.

The API provides:

- `GET /health`
- `GET /api/dashboard`
- `GET /api/filters`
- `GET /api/jobs`
- `GET /api/statistics`
- `GET /api/insights`
- `GET /api/match`

## Testing

For developer tools, install `pipeline/requirement-dev.txt`. From the
repository root, `make lint` checks for selected Python correctness errors and
`make test-roles` runs the database-free role tests. The full suite can be run
with `DB_NAME=job_market_smoke make test` after preparing the smoke database.
Set `PYTHON` to an alternative Python executable if needed; the default is
`venv/bin/python` relative to `pipeline/`.

Database smoke tests require the dedicated `job_market_smoke` database.
Create it and apply the target schema if needed, then run:

```bash
cd pipeline
DB_NAME=job_market_smoke venv/bin/python -m pytest -q \
  tests/test_geo_boundaries.py \
  tests/test_location_resolution.py \
  tests/test_enrichment_catalogs.py \
  tests/test_headcount_source.py \
  tests/test_pipeline_smoke.py
```

Run the full unit and integration suite with the smoke database configured:

```bash
cd pipeline
DB_NAME=job_market_smoke venv/bin/python -m pytest -q tests
```

## Project structure

```text
pipeline/
  ingestion/        Kaggle, HeadcountLabs and CSV loaders plus boundaries
  transformation/    salary, location, and work-arrangement transforms
  enrichment/        role, skill, requirement, and benefit extraction
  analytics/        state summaries and GeoJSON export
  api/              FastAPI dashboard API
  dashboard/        Streamlit UI
  database/         PostgreSQL connection, schema, and migrations
  operations/       macOS launchd scheduling and health reports
  utils/            logging helpers
  tests/            unit and database smoke tests
  main.py           pipeline entry point
  requirement.txt   Python dependencies
data/
  geo/              source GeoJSON boundaries
  processed/        generated dashboard GeoJSON
docs/               project documentation
docker-compose.yml  PostgreSQL/PostGIS service
```

## Important behavior notes

- Role filtering is title-based. Description-only keyword matches do not make a
  listing a recognized technology role.
- Skill badges mean a skill was mentioned, not necessarily required.
- Benefit extraction only searches recognized benefits sections. An absent
  benefit tag does not prove that benefits are unavailable.
- Education and language statuses are `required`, `preferred`, or `unclear`,
  with extracted evidence.
- Multi-value employment types may contribute to more than one dashboard
  category.
- Monthly counts reflect observed archive postings; gaps are not forecasts.
- Headcount listing visibility is controlled by the dashboard's `time_window`
  selector across sources rather than a hardcoded 30-day cap; filtering does
  not change stored `is_active` / `expired_at` values or confirm whether a job
  is closed.
- Old Headcount listings are not rechecked, to save API quota. An `open` label
  means the job was listed when last fetched, so it may have closed since.

## Contributing

1. Create a focused branch.
2. Add or update tests for changed behavior.
3. Run the smallest relevant test suite.
4. Open a pull request with setup and verification details.

## License

This repository's code and documentation are licensed under the
[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE).

This license does not cover third-party datasets or external API data
(including the Kaggle JobStreet archive, HeadcountLabs API data, and Malaysian
administrative boundary files in `data/geo/mys_admin_boundaries`), which remain
subject to their respective terms and licenses.
