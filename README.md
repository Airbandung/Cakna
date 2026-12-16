# Datapipeline CSJOBS Malaysia

A data pipeline to ingest, transform, normalize, and analyze job listings focused on computer science related field jobs in Malaysia. The project provides tools to load raw job data, resolve and normalize locations against Malaysian administrative boundaries, extract skills and roles, and produce analytics summaries.

## Table of contents
- [Features](#features)
- [Quickstart](#quickstart)
- [Usage](#usage)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Database & data](#database--data)
- [Development notes](#development-notes)
- [Contributing](#contributing)
- [License](#license)

## Features
- ✅ Ingest job listings from CSV / Kaggle sources
- ✅ Load Malaysian GeoJSON administrative boundaries
- ✅ Normalize location 
- ✅ Extract skills, title-based roles, and language/education requirements
- ✅Proper logging & storing 
    - 🚧 store logs in database
- 🚧 Analytics layer
- ✅ Local REST API for dashboard data
- ✅ Interactive Malaysia dashboard with state heatmap

## Architecture
This project uses the medallion architecture as the foundation for flow of the ETL. 

```Project Architecture(High Level)

Kaggle Dataset
      │
      ▼
Extraction
      │
      ▼
raw_jobs
      │
      ▼
Transformation
      │
      ├── companies
      ├── locations
      └── jobs
             │
             ├── skills
             └── job roles
                    │
                    ▼
                Analytics
```

## Technology Stack
```
| Category        | Technology                 |
| --------------- | -------------------------- |
| Language        | Python                     |
| Database        | PostgreSQL                 |
| Spatial Data    | PostGIS                    |
| Containers      | Docker                     |
| Version Control | Git                        |
| Data Processing | Pandas                     |
| Environment     | Virtual Environment (venv) |
```


## Quickstart
Prerequisites
- Python 3.8+ (3.10 recommended)
- pip
- PostgreSQL (optional for DB-backed workflows)

Install dependencies
```bash
python -m pip install -r requirement.txt
```

Environment
- Copy `.env` (if present) and set DB credentials and other variables used by `main.py`.

Run the pipeline (example)
```bash
python main.py
```

## Usage
- Ingestion: `ingestion/load_raw_jobs.py`, `ingestion/load_geo_boundaries.py`
- Transformation and normalization: `transformation/transform_jobs.py`, `transformation/location_resolver.py`
- Enrichment: `enrichment/skill_extractor.py`, `enrichment/role_classifier.py`
- Analytics: `analytics/state_summary.py`

## Testing
Run the sample end-to-end ETL test from the `pipeline` directory. It writes only to the `job_market_smoke` database:
```bash
cd pipeline
DB_NAME=job_market_smoke venv/bin/python -m pytest -q tests/test_geo_boundaries.py tests/test_location_resolution.py tests/test_pipeline_smoke.py
```

From the repository root, load the boundaries and run the sample through the pipeline entry point:
```bash
cd pipeline
DB_NAME=job_market_smoke venv/bin/python ingestion/load_geo_boundaries.py
DB_NAME=job_market_smoke venv/bin/python main.py --input-csv tests/fixtures/smoke_jobs.csv
```

Without `--input-csv`, `main.py` downloads the Kaggle dataset as before.
Use `--limit 25` to read only the first 25 CSV rows; Kaggle still downloads the
dataset archive before applying that row limit.
Use `--reprocess` with the same input to rerun transformations for its job IDs
and update their existing normalized records:

```bash
DB_NAME=job_market_kaggle_smoke venv/bin/python main.py --limit 25 --reprocess
```

### Refreshing job data

Back up the target database before a refresh, and set `DB_NAME` explicitly.
From the `pipeline` directory, load the latest available Kaggle dataset with:

```bash
DB_NAME=job_market_kaggle_smoke venv/bin/python main.py
```

To use a local export instead, add `--input-csv path/to/jobs.csv`. An existing
source and job ID is updated when its input changes; unchanged records are
left as-is. Changed listings are re-transformed and their tags refreshed.
When a description changes, existing technical skill and benefit tags for
that listing are replaced, including manually added tags, because their origin
is not stored. Conflicting records for the same job ID in a single input are rejected.
`--reprocess` also re-transforms unchanged records in the input; use it when
transformation rules change.

The pipeline then runs enrichment and rebuilds the state summary. A normal run
also processes any previously pending raw jobs, and enrichment operates across
the database; `--limit` limits input rows, not all subsequent work. Avoid
running overlapping refreshes against the same database. Run the
smoke test above to check repeat loading and reprocessing in the separate
`job_market_smoke` database.

Normal benefit extraction adds detected tags but preserves existing tags on
unchanged listings, including false positives. To deliberately replace all
benefit tags using the current rules, back up the database first and run:

```bash
DB_NAME=job_market_kaggle_smoke venv/bin/python -m enrichment.extract_benefits --rebuild
```

This removes manually added benefit tags too. It is separate from dashboard
startup and normal ETL runs.

## Dashboard
With the database running and populated, run this from the `pipeline`
directory to refresh role classifications, rebuild the state map data, and
start Streamlit:

```bash
cd pipeline
DB_NAME=job_market_kaggle_smoke bash run_dashboard.sh
```

The dashboard stays in the foreground; press `Ctrl+C` to stop it. Set
`DB_NAME` explicitly so the refresh does not accidentally use the default
database.
The script starts the REST API on `127.0.0.1:8000` and Streamlit locally; the
API is not exposed to other machines. Streamlit fetches dashboard data from
the API, while database connections remain inside the API service.

The ETL pipeline refreshes job-role classifications whenever it runs. The
classifier uses job titles only; description-only keyword matches are excluded.
The ETL also extracts language and education requirements from descriptions,
recording whether each is required, preferred, or unclear along with brief
evidence text.
Go skill detection requires "Golang" or programming context around "Go", so
ordinary phrases such as "go to market" are not counted. Skill extraction
also removes existing technical Go tags that no longer match; the database
does not distinguish manually added technical Go tags from extracted tags.
It detects mapped benefits from recognized benefits sections using keyword
rules; benefit tags represent detected mentions, and an absent tag does not
guarantee the job has no benefits.
Generic Product Manager and Business Analyst titles are excluded unless the
title explicitly identifies a technical context.
The audited title rules include specific roles such as Software Architect and
Technical Product Owner; Technical Lead titles require explicit software or
systems context to avoid counting manufacturing roles.
The dashboard uses the GeoJSON for state boundaries and calculates state and
skill counts from listings matching its recognized tech-role list. The
dashboard also shows the number of source listings excluded by that filter.
Hover over a state to highlight it and view its recognized tech-job count.
The hovered state temporarily changes to an orange accent; state outlines
otherwise use a consistent neutral color.
Click a state to zoom in and browse its matching listings in the sidebar;
use the top-right Zoom out button to return to the full Malaysia map.
Drag the map to pan; scroll-wheel and double-click zoom remain disabled.
Role, skill, language, and education statistics update below the map.
The state sidebar formats descriptions for readability without changing the
stored source text, and keeps the original description available in a separate
expander. Skill badges mean a skill was mentioned, not that it is required;
education badges retain their extracted required/preferred/unclear status, and
experience is shown only when explicitly stated.
Employment-type counts normalize inconsistent source formatting and can count
a multi-type listing in more than one category. Monthly posting counts show
observed archive volume only; missing months are gaps, and the chart is not a
market forecast.

## Project structure
Top-level layout (key folders):

```
pipeline/
├── ingestion/            # data loaders and source adapters
├── dashboard/            # Streamlit UI
├── transformation/       # normalization, mapping, and transformers
│   ├── location_resolver.py
│   ├── location_normalizer.py
│   └── malaysia_location.py
├── enrichment/           # skill extraction & role classification
├── database/             # DB connection helpers
├── analytics/            # reporting and aggregation
├── utils/                # logging, helpers
├── main.py               # pipeline entrypoint / orchestrator
├── requirement.txt       # python dependencies
└── tests/                # unit tests (test_*.py)
```

## Database & data
- The transformation code expects a `malaysia_geo_reference` table and a `location_aliases` table when using DB-backed lookups. See `database/connection.py` for connection helpers.
- GeoJSON boundary files are included under `data/geo/mys_admin_boundaries/`.


## Contributing
1. Fork the repo and create a branch
2. Add tests for new behavior
3. Open a PR with a clear description

## Project Background
This project was developed as a personal learning project to strengthen practical data engineering skills and apply concepts learned through coursework and self-study.


## License
MIT

---
