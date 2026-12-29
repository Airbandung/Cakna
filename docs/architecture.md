# System Architecture

## Overview

The project is a medallion-style batch pipeline with a local analytics
frontend. PostgreSQL stores bronze raw data, silver normalized entities, and
gold summary data. FastAPI provides database-backed dashboard queries and
Streamlit renders the interface.

![High-level project architecture](images/ETL-Architecture_Diagram.png)

## Runtime components

```text
+----------------------+       +----------------------+
| Kaggle, HeadcountLabs |       | Malaysian GeoJSON    |
| or local CSV          |       | state/district files |
+----------+-----------+       +----------+-----------+
           |                             |
           v                             v
+---------------------+       +----------------------+
| ingestion.load_raw  |       | load_geo_boundaries  |
+----------+----------+       +----------+-----------+
           |                             |
           v                             v
+----------------------------------------------------+
| PostgreSQL / PostGIS                               |
| raw_jobs -> jobs/locations/companies -> enrichments|
| state_job_summary                                  |
+----------+-----------------------------------------+
           |
           v
+---------------------+       +----------------------+
| FastAPI             |<------| Streamlit            |
| /api/dashboard      |       | Malaysia map/listings|
| /api/filters        |       | nationwide search    |
| /api/jobs           |       | statistics/charts    |
| /api/statistics     |       | salary & skill trends|
| /api/insights       |       | skill match & gaps   |
| /api/match          |       |                      |
+---------------------+       +----------------------+
```

## Data layers

### Bronze

`raw_jobs` stores the source name, external job ID, complete input row as JSONB,
scrape time, processing status, and processing error. The
`source + external_job_id` key prevents duplicate source records.

### Silver

Normalized tables include `companies`, `locations`, `jobs`, `job_roles`,
`skills`, `benefits`, and their relationship tables. Geographic reference,
alias, and mapping tables support location resolution.

### Gold

`state_job_summary` contains a current total for every Malaysian state.
The dashboard also calculates title-filtered statistics directly from
normalized tables rather than persisting every chart result.

## Processing modules

- `ingestion/sources/kaggle_source.py`: Kaggle/CSV source extraction
- `ingestion/sources/headcount_source.py`: Malaysian HeadcountLabs API ingestion
- `ingestion/sources/headcount_client.py`: HeadcountLabs HTTP requests,
  authentication, timestamps, and API response validation
- `ingestion/sources/headcount_normalizer.py`: Headcount job/location
  normalization shared by live extraction and baseline processing
- `ingestion/load_raw_jobs.py`: incremental JSONB raw-data loading
- `ingestion/load_geo_boundaries.py`: PostGIS state/district boundary loading
- `transformation/transform_jobs.py`: per-job parsing and transformation
  orchestration
- `transformation/job_transform_repository.py`: raw-job queries and SQL writes
  for normalized jobs and dimensions
- `transformation/location_resolver.py`: state/district/city resolution
- `transformation/salary_parser.py`: salary parsing
- `transformation/work_arrangement.py`: context-aware Hybrid → Remote →
  On-site classification (excluding IT-support and tech-term false positives)
- `enrichment/classify_roles.py`: role classification workflow and
  compatibility imports
- `enrichment/role_classifier.py`: database-independent title matching and
  special-case description context
- `enrichment/role_repository.py`: catalog loading and role-mapping SQL
- `enrichment/extract_skills.py`: technical skill extraction using the
  database-backed `skills` and `skill_aliases` catalog
- `enrichment/extract_requirements.py`: language and education extraction using
  `requirement_patterns`
- `enrichment/requirement_parser.py`: requirement heading, clause, match, and
  status parsing independent of database access
- `enrichment/requirement_repository.py`: requirement catalog loading and
  persisted requirement-table operations
- `enrichment/extract_benefits.py`: benefit-section extraction using
  `benefit_catalog` and `benefit_headers`
- `database/apply_reviewed_repairs.py`: reviewed repair CLI, connection setup,
  confirmation, and transaction orchestration
- `database/reviewed_repairs.py`: typed reviewed-repair rows, stale-state
  checks, repairs, and state-summary refresh SQL
- `analytics/state_summary.py`: all-job state totals
- `analytics/state_geojson.py`: boundary GeoJSON export
- `operations/headcount_baseline.py`: resumable, budgeted Headcount collection
- `operations/headcount_sync.py`: opt-in filtered Headcount update polling
- `operations/scheduled_run.py`: backed-up macOS refresh and health reporting
- `operations/install_schedule.py`: launchd schedule installation

## Dashboard flow

`run_dashboard.sh` exports the GeoJSON, starts Uvicorn on `127.0.0.1:8000`,
waits for `/health`, and starts Streamlit. Enrichment runs in the ETL, not
dashboard startup. Streamlit uses short-lived cached API calls and never opens
direct database connections. The API reads the tech-role filter from the
database catalog.

## Dashboard API implementation structure

The FastAPI application follows a thin-composition module layout:

- `pipeline/api/app.py` creates the FastAPI application, installs lifecycle
  handling, registers middleware, includes routes, and preserves public
  compatibility names used by callers and tests.
- `pipeline/api/middleware.py` attaches `CORSMiddleware` (via
  `CORS_ALLOWED_ORIGINS`, defaulting to local Streamlit origins),
  `GZipMiddleware`, request-context logging with `X-Request-ID` and security
  headers, and structured exception handlers (`503` for `psycopg2.Error`,
  `500` for unhandled exceptions).
- `pipeline/api/database.py` owns the threaded PostgreSQL pool, connection
  context manager, and pool shutdown.
- `pipeline/api/sql.py` contains shared SQL fragments, constants, time-window
  types, and listing field definitions.
- `pipeline/api/query_helpers.py` builds parameterized query clauses and
  formats query results. Database-specific logic is kept out of route bodies.
- `pipeline/api/routes.py` defines HTTP routes and request/response orchestration.

HTTP handlers should validate or normalize request inputs, open connections,
execute focused query helpers, and serialize responses. Reusable SQL,
formatting, and database lifecycle behavior belongs in the corresponding
support module rather than in route functions. Public imports in `app.py`
remain compatible, while route implementation can evolve independently.

Generated caches and OS metadata are not source files and should not be
committed in `pipeline/api/` or `pipeline/dashboard/`. Both folders use explicit
Python modules and package initializers rather than implementation files mixed
with cache directories.