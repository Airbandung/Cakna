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
| `/api/dashboard` | totals, title-matched tech jobs, state counts, skills, roles (supports `source`, `time_window`) |
| `/api/filters` | distinct facet options for nationwide job search |
| `/api/jobs` | paginated nationwide or state-filtered multi-facet job search (supports `include_descriptions=false` for slim previews) |
| `/api/jobs/{job_id}` | single job detail including full `description` and `original_description` |
| `/api/statistics` | roles, skills, requirements, job types, work arrangements, benefits, and posting trend (supports `state`, `source`, `time_window`, `role`) |
| `/api/insights` | salary percentiles (role/state/experience/work arrangement), skill trends, role-conditional skills, skill co-occurrence, skill salary premium, work arrangements, and benefits |
| `/api/match` | ranks jobs by skill overlap %, showing matched/missing skills and top skill gaps |

`/api/jobs` accepts optional multi-value filters (`state`, `role`, `skill` with
`skill_match=all|any`, `work_arrangement`, `employment_type`, `education`,
`language`, `source`), numeric range filters (`salary_min`, `salary_max`,
`salary_listed`, `experience_min`, `experience_max`), `freshness` (`very_fresh`,
`fresh`, `recent`, `aging`, `old`, or `unknown`), `status` (`open`, `closed`,
or `archived`), and `sort` (`relevance`,
`newest`, or `salary_high`). Salary filters and sorting are monthly: yearly pay
is divided by 12. Filtering happens before pagination. Omitting
`state` searches nationwide, including unlocated tech roles. Each listing
includes `state`, `role`, `freshness_category`, `listing_status`,
`last_confirmed_at`, and `relevance_score`.

When `search` is provided, the API uses PostgreSQL full-text search
(`websearch_to_tsquery` over `jobs.search_vector` when migration `012` is
applied) combined with `ILIKE` and `pg_trgm` fuzzy similarity when available,
ranked with a freshness boost. If migration `012` has not been applied yet, the
API computes `to_tsvector` dynamically without the GIN/trigram indexes.

Dashboard API calls are filtered to primary roles with confidence `1.0` whose
names belong to the technology-role catalog (`role_catalog`). Description-only
keyword matches do not qualify a listing as a technology role.
The dashboard's all-listings total deduplicates by non-empty URL
(case-insensitive, trimmed). Tech-job queries deduplicate in two stages: first
by URL, then by normalized title, company, and location. Each stage keeps the
newest row by `posted_at`, breaking ties by `job_id`. A missing URL falls
back to the job ID for the first stage; a missing title, company, or location
falls back to the job ID for the second. The underlying `jobs` and `raw_jobs`
rows are not deleted. Job search applies its filters after global tech-job
deduplication, while source-filtered dashboard, statistics, insights, and match
queries filter by source before deduplicating.
Posting-date visibility (including for Headcount listings) is controlled by
the `time_window` query parameter across sources rather than a hardcoded
30-day cap. The underlying jobs and their `is_active` and `expired_at` values
are not modified. The separately exported all-job state summary and GeoJSON
are not filtered by this dashboard rule.
The API loads the technology-role allowlist from `role_catalog`; migration
`004_add_enrichment_catalogs.sql` must be applied before startup.

With migration 016, the dashboard, statistics, insights, and match endpoints
can use `mv_tech_jobs` for queries without a source filter. Source-filtered
queries use live tables so filtering happens before deduplication. Without
the view, these endpoints use the live-table query. The normal ETL refreshes
the view after role classification; see the [ETL guide](etl-pipeline.md#run-sequence)
for refresh behavior after other database changes.

Successful GET responses from `/api/dashboard`, `/api/filters`,
`/api/statistics`, and `/api/insights` are also cached in each API process.
The default TTL is 300 seconds and the cache holds at most 256 entries. Set
`API_CACHE_TTL_SECONDS` to a non-negative integer to change the TTL; zero
disables the cache. An invalid value falls back to 300 seconds. Cached
responses include `X-Cache: HIT` or `MISS` and a `Cache-Control` max-age.
The cache is not invalidated by an ETL refresh; restarting the API clears it.
Streamlit has its own five-minute data cache, so the two layers can extend
how long a dashboard shows older data.

The launcher sets `DASHBOARD_API_URL` to the selected API port unless it is
explicitly supplied. Streamlit uses that URL for all API requests. Production
and developer instances can provide `DEVELOPER_DASHBOARD_URL` and
`PRODUCTION_DASHBOARD_URL` to switch environments through the dashboard.

## Dashboard controls

- Use the global **Data source** and **Time window** selectors to separate
  live Headcount postings from the historical Kaggle archive.
- Use the **Jump to state** dropdown, map clicks, or **Zoom out** button
  interchangeably; all three stay synchronized through `selected_state`.
- Use the **Job Search** tab to search nationwide or across multiple states by
  keywords, role, skills (`all`/`any`), salary, work arrangement, employment
  type, experience, education, language, source, freshness, and sort order.
  Only open jobs are shown unless **Include archived and closed jobs** is on.
  `Job Search` uses its own filters independent of the top global Data source /
  Time window selectors. The `More filters` expander shows the active filter
  count, **Reset filters** clears all search controls in one click, and
  pagination supports **Prev / Next** buttons alongside the page input.
- Use the **Insights & Salary** tab to inspect p25/median/p75 salary ranges
  (grouped separately by `(currency, period)` so monthly, annual, and hourly
  pay never share an x-axis), rising and declining skills (powered by
  `skill_trends` restricted to deduplicated tech roles, ranked by monthly
  **% share** change in percentage points to reduce archive-burst skew),
  role-conditional skills, skill co-occurrence (via a searchable **Focus
  skill** dropdown), salary premiums by skill (with outside value labels),
  work arrangements, and benefits.
- Use the **Skill Match** tab to select your skills, rank jobs by overlap %,
  inspect matched vs missing skills per job, and see top skill gaps rendered
  with progress bars.
- Listing cards show clean skill badges (without a repeated `"mentioned"`
  suffix) and load full descriptions on demand with a loading spinner.
- Overview cards use animated counts and loading placeholders, with reduced
  motion when requested by the user's system.
- Hover a state to highlight it and show its tech-job count.
- Click a state to zoom and browse matching listings.
- Use **Zoom out** to return to the full Malaysia view.
- Search the selected state's listings by title or company.
- Filter listings by freshness; each listing shows its category and date.
- Change pagination in the state sidebar.
- View role, skill, requirement, employment-type, and posting statistics.

## Dashboard implementation structure

The Streamlit dashboard is split by responsibility so `pipeline/dashboard/app.py`
remains the application composition and entry point:

- `constants.py` contains project paths, API settings, source/time filters,
  freshness labels, and chart colors.
- `api_client.py` owns cached FastAPI requests and response parsing; `app.py`
  re-exports selected helpers for compatibility with existing callers.
- `formatters.py` handles salary text, description markup, experience tags,
  employment types, and source badges.
- `map_view.py` builds the Folium state map and resolves map clicks.
- `listings.py` renders listing cards, state browsing, and nationwide search.
- `charts.py` builds shared Plotly layout and chart renderers.
- `insights.py` renders the skill-match and market-insights tabs.

When changing dashboard behavior, keep API response parsing and cache loaders
separate from Streamlit widget rendering. Re-export a public helper from
`app.py` only when backward compatibility requires a stable import name.

## Interpretation notes

- Freshness is based on the stored posting date and the current calendar date
  in Malaysia: very fresh 0–3 days, fresh 4–7, recent 8–14, aging 15–30,
  and old over 30 days. Future dates count as very fresh; missing dates are
  unknown. API and Streamlit caches can delay visible updates independently.
- Listing status is derived when jobs are read. Kaggle listings are always
  `archived`, because the dataset is a fixed snapshot. Other listings are
  `closed` when `is_active` is false or `expired_at` has passed, and `open`
  otherwise. Old Headcount listings are deliberately not rechecked, to save API
  quota, so `open` means the job was listed when last fetched and may be out of
  date. `last_confirmed_at` is Headcount's own latest check of a listed posting;
  the dashboard shows **Not confirmed recently** once it is over 30 days old,
  and the API status stays `open`. Map, Insights, and Skill Match include every status.
- Freshness does not guarantee a listing is still available. Some Headcount
  records use the first-seen date when the source posting date is absent.
- Filtering by `time_window` hides older or undated postings from the view,
  but does not establish that a job is closed. With `time_window=all`, older
  Headcount postings remain visible.
- Skill counts represent mentioned skills, not required skills.
- Benefit tags indicate detected benefit-section text.
- Employment-type values are split and normalized for counting, so one listing
  can contribute to multiple categories.
- Education and language requirements retain extracted status and evidence.
- Posting-month points show observed archive volume. Missing months are gaps,
  not forecasted zero-demand periods.