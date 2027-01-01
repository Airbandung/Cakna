# System Architecture

## Overview

The project is a medallion-style batch pipeline with a local analytics
frontend. PostgreSQL stores bronze raw data and silver normalized entities.
There is no gold summary layer: FastAPI calculates totals and trends live, and
Streamlit renders the interface.

![High-level project architecture](images/ETL-Architecture_Diagram.png)

## Runtime components

```mermaid
flowchart TD
    subgraph Sources
        K["Kaggle JobStreet archive"]
        H["HeadcountLabs API"]
        C["Local CSV"]
        G["Malaysia geographic boundaries"]
    end

    subgraph ETL["Python ETL pipeline"]
        I["Ingestion"]
        T["Transformation<br/>Location, salary, work arrangement"]
        E["Enrichment<br/>Roles, skills, requirements, benefits"]
    end

    subgraph DB["PostgreSQL / PostGIS"]
        B[("Bronze<br/>raw_jobs")]
        S[("Silver<br/>jobs, companies, locations, enrichments")]
        GEO[("Geographic reference")]
    end

    subgraph App["Dashboard application"]
        API["FastAPI<br/>Search, statistics, insights, matching"]
        FILE["Generated state GeoJSON"]
        UI["Streamlit dashboard<br/>Map, listings, charts"]
        U["User"]
    end

    K --> I
    H --> I
    C --> I
    I --> B --> T --> S --> E --> S
    G --> GEO
    GEO --> T
    GEO --> FILE
    S --> API
    API --> UI
    FILE --> UI
    U --> UI

    GH["GitHub Actions<br/>Weekly Headcount sync to Neon"] -.-> I
    LOCAL["Optional macOS scheduler<br/>Refresh, backup, health checks"] -.-> I
```

The database can run locally in Docker or on hosted Neon. Neon holds the current
Headcount jobs, and the local database also holds the Kaggle archive. The API and
dashboard run outside the local database container.

For more detail, see the [database relationships](database-design.md#core-entity-relationships),
[ETL sequence](etl-pipeline.md#processing-sequence), and
[local refresh recovery flow](scheduled-operations.md#failure-and-recovery-flow).

## Deployment options

The local dashboard launcher runs both application processes on the host.
Select either local PostgreSQL or Neon through database configuration; the
diagram does not imply a hosted dashboard deployment.

```mermaid
flowchart LR
    User["User's browser"]

    subgraph Host["Local machine"]
        UI["Streamlit"]
        API["FastAPI / Uvicorn"]
        ETL["ETL and GeoJSON export"]
        Scheduler["Optional macOS launchd"]
        File["Generated GeoJSON"]
        subgraph Docker["Docker Compose"]
            LocalDB[("PostgreSQL / PostGIS")]
        end
    end

    Neon[("Hosted Neon PostgreSQL / PostGIS")]
    Actions["GitHub Actions<br/>Weekly Headcount sync"]
    Source["HeadcountLabs API"]

    User --> UI
    UI --> API
    UI --> File
    ETL --> File
    API -. "local option" .-> LocalDB
    ETL -. "local option" .-> LocalDB
    API -. "Neon option" .-> Neon
    ETL -. "Neon option" .-> Neon
    Scheduler -. "optional refresh" .-> ETL
    Neon -. "weekly backup" .-> Scheduler
    Actions --> Source
    Actions --> Neon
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

There are no precomputed summary tables in use. The API
[calculates totals and trends live](analytics.md#where-the-numbers-come-from)
from the normalized tables. See
[why there are no gold tables](analytics.md#why-there-are-no-gold-tables).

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
  checks, and repair SQL
- `analytics/state_geojson.py`: boundary GeoJSON export
- `operations/headcount_baseline.py`: resumable, budgeted Headcount collection
- `operations/headcount_sync.py`: opt-in filtered Headcount update polling
- `operations/headcount_closed_check.py`: marks jobs Headcount no longer lists as
  closed, and reopens ones it lists again
- `operations/scheduled_run.py`: macOS refresh, local and weekly Neon backups, and
  health reporting
- `operations/install_schedule.py`: launchd schedule installation

## Dashboard flow

`run_dashboard.sh` exports the GeoJSON, starts Uvicorn on `127.0.0.1:8000`,
waits for `/health`, and starts Streamlit. Enrichment runs in the ETL, not
dashboard startup. Streamlit uses short-lived cached API calls and never opens
direct database connections. The API reads the tech-role filter from the
database catalog.

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit
    participant Cache as Streamlit data cache
    participant API as FastAPI
    participant DB as PostgreSQL / PostGIS

    User->>UI: Open dashboard or change filters
    UI->>Cache: Request dashboard data
    alt Cached data available
        Cache-->>UI: Cached result
    else Cache miss or expired
        Cache->>API: HTTP request with filters
        API->>DB: Execute parameterized queries
        DB-->>API: Query results
        API-->>Cache: JSON response
        Cache-->>UI: Result
    end
    UI-->>User: Render map, listings, and charts
    Note over UI: Map boundaries come from the generated GeoJSON file.
```

## Dashboard API implementation structure

The FastAPI application follows a thin-composition module layout:

- `pipeline/api/app.py` creates the FastAPI application, installs lifecycle
  handling, registers middleware, includes routes, and preserves public
  compatibility names used by callers and tests.
- `pipeline/api/middleware.py` attaches `CORSMiddleware` (via
  `CORS_ALLOWED_ORIGINS`, defaulting to local Streamlit origins),
  `GZipMiddleware`, request-context logging with `X-Request-ID` and security
  headers, and structured exception handlers (`503` for `psycopg2.Error`,
  `500` for unhandled exceptions). It also caches successful responses from
  selected GET endpoints in-process; see the [analytics guide](analytics.md#dashboard-api)
  for TTL and freshness details.
- `pipeline/api/database.py` owns the threaded PostgreSQL pool, connection
  context manager, and pool shutdown.
- `pipeline/api/sql.py` contains shared SQL fragments, constants, time-window
  types, and listing field definitions.
- `pipeline/api/query_helpers.py` builds parameterized query clauses and
  formats query results. Database-specific logic is kept out of route bodies.
- `pipeline/api/routes.py` aggregates the endpoint routers in
  `pipeline/api/routers/`, which handle HTTP requests and responses.

HTTP handlers should validate or normalize request inputs, open connections,
execute focused query helpers, and serialize responses. Reusable SQL,
formatting, and database lifecycle behavior belongs in the corresponding
support module rather than in route functions. Public imports in `app.py`
remain compatible, while route implementation can evolve independently.

Generated caches and OS metadata are not source files and should not be
committed in `pipeline/api/` or `pipeline/dashboard/`. Both folders use explicit
Python modules and package initializers rather than implementation files mixed
with cache directories.