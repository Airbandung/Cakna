# Malaysia Tech Jobs Data Pipeline

An end-to-end Python data pipeline for ingesting Malaysian job listings,
normalizing locations and salaries, enriching listings with roles, skills,
requirements and benefits, and presenting the result through a Streamlit
dashboard backed by FastAPI.

## What it includes

- Kaggle and local-CSV ingestion
- PostgreSQL/PostGIS storage
- Malaysian state and district boundary loading
- Location alias and state resolution
- Salary parsing and work-arrangement normalization
- Title-based technology-role classification
- Technical skill extraction
- Language and education requirement extraction
- Benefits extraction
- State job summaries and GeoJSON export
- FastAPI dashboard endpoints
- Interactive Streamlit map and listing explorer

## Architecture

```text
Kaggle dataset or local CSV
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
- [Location normalization](docs/location-normalization.md)
- [Analytics and dashboard](docs/analytics.md)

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
| Source | Kaggle JobStreet archive or local CSV |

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

Create a clean database schema from the target schema:

```bash
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/schema.sql
```

The schema file is a clean-schema definition, not a migration script.

## Install dependencies

Create the project virtual environment inside `pipeline/`:

```bash
cd pipeline
python -m venv venv
venv/bin/python -m pip install --upgrade pip
venv/bin/python -m pip install -r requirement.txt
```

Use the equivalent `venv\Scripts\python` command on Windows.
Direct dependencies are pinned; transitive dependencies are not locked.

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

## Load geography and run the pipeline

From `pipeline/`:

```bash
DB_NAME=job_market venv/bin/python ingestion/load_geo_boundaries.py
DB_NAME=job_market venv/bin/python main.py --input-csv tests/fixtures/smoke_jobs.csv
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

The script refreshes title classifications and exports the state GeoJSON, starts
FastAPI on `127.0.0.1:8000`, and starts Streamlit. Press `Ctrl+C` to stop both
the dashboard and API process.

The API provides:

- `GET /health`
- `GET /api/dashboard`
- `GET /api/jobs`
- `GET /api/statistics`

## Testing

Database smoke tests require the dedicated `job_market_smoke` database.
Create it and apply the target schema if needed, then run:

```bash
cd pipeline
DB_NAME=job_market_smoke venv/bin/python -m pytest -q \
  tests/test_geo_boundaries.py \
  tests/test_location_resolution.py \
  tests/test_pipeline_smoke.py
```

Run the full unit and integration suite with the smoke database configured:

```bash
cd pipeline
DB_NAME=job_market_smoke venv/bin/python -m pytest -q
```

## Project structure

```text
pipeline/
  ingestion/        Kaggle/CSV loaders and Malaysian boundary loader
  transformation/    salary, location, and work-arrangement transforms
  enrichment/        role, skill, requirement, and benefit extraction
  analytics/        state summaries and GeoJSON export
  api/              FastAPI dashboard API
  dashboard/        Streamlit UI
  database/         PostgreSQL connection and schema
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

## Contributing

1. Create a focused branch.
2. Add or update tests for changed behavior.
3. Run the smallest relevant test suite.
4. Open a pull request with setup and verification details.

## License

MIT
