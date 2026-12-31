# Analytics and Dashboard

## Where the numbers come from

The API calculates every total, trend, and chart from the live tables on each
request (cached for a few minutes), so filters always apply. Nothing is
precomputed. Three precomputed summaries existed before migration 023:

| Removed | What it held | Where the numbers come from now |
| --- | --- | --- |
| `mv_tech_jobs` | Tech jobs without duplicates, from all sources | `_build_tech_jobs_cte` in `api/query_helpers.py` |
| `skill_trends` | Jobs per skill per month | `_compute_skill_trends` in `api/query_helpers.py`, served by `/api/insights` |
| `state_job_summary` | All jobs per state | `/api/dashboard` counts tech jobs per state |

They were copies, so no source data was lost. The private archive demo
(`DEMO_ARCHIVE=1`) never read them; it reads Kaggle jobs from `jobs`.

### Why there are no gold tables

Migration 023 (2026-12-31) removed the three summaries above because nothing
read them, yet the pipeline rebuilt them on every run. We decided not to
replace them, for these reasons:

- **Filters change the answer.** Which copy of a duplicate job is shown depends
  on the chosen source and time window, so a stored summary would cover only
  some combinations or disagree with the live numbers.
- **Some values change without new data.** Time windows and open or closed
  status depend on the current time, so stored results go stale between runs.
- **The data is small.** There were about 4,700 distinct tech jobs among 69,569
  listings when last recorded in the changelog, and API responses are cached.

Reconsider if one of these becomes true:

- **Uncached pages are slow.** Check the query plan for a missing index first.
  If that is not enough, add one materialized view that follows the current
  rules in `_build_tech_jobs_cte`, refreshed at the end of each pipeline run.
- **We want history that cannot be rebuilt**, such as open jobs per day. Job
  rows are updated in place, so this needs a small daily snapshot table.
- **Another tool reads the database directly** and needs stable tables.

Migration 024 also dropped `job_statistics`, an empty summary table no code used.

## State GeoJSON

`pipeline/analytics/state_geojson.py` exports state polygons as a GeoJSON
`FeatureCollection`. The dashboard adds the job counts from the API:

```bash
cd pipeline
DB_NAME=job_market venv/bin/python -m analytics.state_geojson
```

The default export is `data/processed/malaysia_job_heatmap.geojson`.
Use `--output path/to/file.geojson` for another destination.

## Dashboard API

FastAPI is started locally at `127.0.0.1:8000`.

| Endpoint | Purpose |
| --- | --- |
| `/health` | verifies database connectivity |
| `/api/dashboard` | totals, title-matched tech jobs, state counts, skills, roles (supports `source`, `time_window`) |
| `/api/filters` | distinct facet options for nationwide job search |
| `/api/jobs` | paginated nationwide or state-filtered multi-facet job search |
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
by URL, then by normalized title, company, and location. Each stage keeps an
open listing over a closed or archived one, then the newest row by `posted_at`,
breaking ties by `job_id`. A missing URL falls
back to the job ID for the first stage; a missing title, company, or location
falls back to the job ID for the second. The underlying `jobs` and `raw_jobs`
rows are not deleted. Job search applies its filters after global tech-job
deduplication, while source-filtered dashboard, statistics, insights, and match
queries filter by source before deduplicating.
Posting-date visibility (including for Headcount listings) is controlled by
the `time_window` query parameter across sources rather than a hardcoded
30-day cap. The underlying jobs and their `is_active` and `expired_at` values
are not modified.
The API loads the technology-role allowlist from `role_catalog`; migration
`004_add_enrichment_catalogs.sql` must be applied before startup.

`PUBLIC_SOURCE_SQL` in `api/sql.py` limits every endpoint to sources licensed
for public display, before deduplication.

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

- Use the global **Time window** selector to filter by posting date. Only
  Headcount jobs are served; the Kaggle archive stays in the database.
- Use the **Jump to state** dropdown, map clicks, or **Zoom out** button
  interchangeably; all three stay synchronized through `selected_state`.
- Use the **Job Search** tab to search nationwide or across multiple states by
  keywords, role, skills (`all`/`any`), salary, work arrangement, employment
  type, experience, education, language, source, freshness, and sort order.
  Only open jobs are shown unless **Include closed jobs** is on.
  `Job Search` uses its own filters independent of the top global Data source /
  Time window selectors. The `More filters` expander shows the active filter
  count, **Reset filters** clears all search controls in one click, and
  pagination supports **Prev / Next** buttons alongside the page input.
- Use the **Insights & Salary** tab to inspect p25/median/p75 salary ranges
  (grouped separately by `(currency, period)` so monthly, annual, and hourly
  pay never share an x-axis; a group needs at least 20 salaried jobs from 5 or
  more employers with none over half, and ringgit
  pay with no stated period counts as monthly), rising and declining skills (restricted
  to deduplicated tech roles, ranked by monthly
  **% share** change in percentage points to reduce archive-burst skew),
  role-conditional skills, skill co-occurrence (via a searchable **Focus
  skill** dropdown), salary premiums by skill (only skills with at
  least 20 salaried jobs both with and without them),
  work arrangements, and benefits.
- Use the **Skill Match** tab to select your skills, rank jobs by overlap %,
  inspect matched vs missing skills per job, and see top skill gaps rendered
  with progress bars.
- Listing cards list the skills, experience, education, languages, benefits, and
  salary extracted from the ad, and link to the original. Description text is
  never served.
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
- `formatters.py` handles salary text, employment types, and source badges.
- `map_view.py` builds the Folium state map and resolves map clicks.
- `theme.css` holds the page's colours, spacing, and animations.
- `listings.py` renders listing cards, state browsing, and nationwide search.
- `charts.py` builds shared Plotly layout and chart renderers.
- `insights.py` renders the skill-match and market-insights tabs.

When changing dashboard behavior, keep API response parsing and cache loaders
separate from Streamlit widget rendering. Re-export a public helper from
`app.py` only when backward compatibility requires a stable import name.

## Interpretation notes

- Posting dates are stored in UTC and read as Malaysian dates. Freshness compares
  them with the current calendar date in Malaysia: very fresh 0–3 days, fresh 4–7, recent 8–14, aging 15–30,
  and old over 30 days. Future dates count as very fresh; missing dates are
  unknown. API and Streamlit caches can delay visible updates independently.
- Listing status is derived when jobs are read. Kaggle listings are always
  `archived`, because the dataset is a fixed snapshot. Other listings are
  `closed` when `is_active` is false or `expired_at` has passed, and `open`
  otherwise. A weekly check closes Headcount jobs that are no longer listed, so
  `open` can be about a week out of date. `last_confirmed_at` is Headcount's own latest check of a listed posting;
  the dashboard shows **Not confirmed recently** once it is over 30 days old,
  and the API status stays `open`. Map and Insights include
  every status; Skill Match leaves out closed jobs.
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