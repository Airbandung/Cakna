# Analytics and Dashboard

## State summary

`pipeline/analytics/state_summary.py` rebuilds `state_job_summary` after a
normal ETL run. It returns the number of listings that cannot be matched to a
Malaysian state boundary.

## State GeoJSON

`pipeline/analytics/state_geojson.py` exports state polygons and all-job state
totals as a GeoJSON `FeatureCollection`:

```bash
cd pipeline
DB_NAME=job_market venv/bin/python -m analytics.state_geojson
```

The default export is `data/processed/malaysia_job_heatmap.geojson`.
Use `--output path/to/file.geojson` for another destination.

The export includes `unlocated_job_count` for jobs whose location cannot be
matched to a state.

## Dashboard API

FastAPI is started locally at `127.0.0.1:8000`.

| Endpoint | Purpose |
| --- | --- |
| `/health` | verifies database connectivity |
| `/api/dashboard` | totals, title-matched tech jobs, state counts, skills, roles |
| `/api/jobs` | paginated listings for a selected state |
| `/api/statistics` | roles, skills, requirements, job types, and posting trend |

Dashboard API calls are filtered to primary roles with confidence `1.0` whose
names belong to `TECH_ROLE_NAMES`. Description-only keyword matches do not
qualify a listing as a technology role.
The API loads the technology-role allowlist from `role_catalog`; migration
`004_add_enrichment_catalogs.sql` must be applied before startup.

The launcher sets `DASHBOARD_API_URL` to the selected API port unless it is
explicitly supplied. Streamlit uses that URL for all API requests. Production
and developer instances can provide `DEVELOPER_DASHBOARD_URL` and
`PRODUCTION_DASHBOARD_URL` to switch environments through the dashboard.

## Dashboard controls

- Hover a state to highlight it and show its tech-job count.
- Click a state to zoom and browse matching listings.
- Use **Zoom out** to return to the full Malaysia view.
- Search the selected state's listings by title or company.
- Change pagination in the state sidebar.
- View role, skill, requirement, employment-type, and posting statistics.

## Interpretation notes

- Skill counts represent mentioned skills, not required skills.
- Benefit tags indicate detected benefit-section text.
- Employment-type values are split and normalized for counting, so one listing
  can contribute to multiple categories.
- Education and language requirements retain extracted status and evidence.
- Posting-month points show observed archive volume. Missing months are gaps,
  not forecasted zero-demand periods.