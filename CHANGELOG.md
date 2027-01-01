# Changelog

All notable changes to CAKNA are documented in this file.

## Unreleased

### Added
- **Private archive demo** ([`pipeline/run_dashboard.sh`](pipeline/run_dashboard.sh), [`pipeline/api/sql.py`](pipeline/api/sql.py)):
  - `DEMO_ARCHIVE=1` shows the Kaggle archive on a dashboard that opens only on this computer, with a warning banner. It is off by default. It can run on port 8501, which must stay behind a login.
- **Larger skill catalog** ([`pipeline/database/migrations/020_expand_skill_catalog.sql`](pipeline/database/migrations/020_expand_skill_catalog.sql)):
  - Recognize Angular, Node.js, Spring, Linux, Jenkins, LLM and many other common skills, plus variants such as HTML5 and k8s. Stop tagging "optimization" and "querying". Skills need re-extracting after the migration.
- **Data credits** ([`pipeline/dashboard/app.py`](pipeline/dashboard/app.py)):
  - The footer and README credit Headcount Labs, GeoNames, OpenStreetMap, Overture Maps, and the boundary source, with licence links.
  - Both link to GitHub issues for reporting or removing a listing.
- **Weekly closed-job check** ([`pipeline/operations/headcount_closed_check.py`](pipeline/operations/headcount_closed_check.py)):
  - The scheduled run marks saved Headcount jobs closed once a week when Headcount no longer lists them. The update poll only sees current jobs, so closed ones stayed open.
- **Survey link** ([`pipeline/dashboard/app.py`](pipeline/dashboard/app.py)):
  - Link to a short anonymous form at the top of the dashboard, asking whether visitors want a full release.
- **Read-only API login** ([`pipeline/database/migrations/018_add_read_only_api_role.sql`](pipeline/database/migrations/018_add_read_only_api_role.sql), [`pipeline/database/connection.py`](pipeline/database/connection.py)):
  - Added the `cakna_api` role and optional `DB_API_USER`/`DB_API_PASSWORD` settings, so the public API can read data but not change it.
- **Listing status** ([`pipeline/api/sql.py`](pipeline/api/sql.py), [`pipeline/dashboard/listings.py`](pipeline/dashboard/listings.py)):
  - Label listings open, closed, or archived, with Headcount's last confirmation date, and add a `status` filter to `/api/jobs`.
  - Job Search shows only open jobs unless archived and closed jobs are included.
  - Show **Not confirmed recently** on open jobs last confirmed over 30 days ago. This uses stored data and no extra Headcount requests.
- **API response cache** ([`pipeline/api/middleware.py`](pipeline/api/middleware.py)):
  - Cache successful GET responses for dashboard, filters, statistics, and insights in-process for 300 seconds by default, with a 256-entry limit.
  - Added `API_CACHE_TTL_SECONDS` and `X-Cache` hit/miss headers; setting the TTL to zero disables the cache.
  - Apply gzip and CORS per request, including cache hits, and keep distinct query strings separate.
- **API performance migration** ([`pipeline/database/migrations/016_add_api_performance_indexes.sql`](pipeline/database/migrations/016_add_api_performance_indexes.sql)):
  - Added an index for primary technology-role mappings and a materialized view of deduplicated tech jobs with supporting indexes.
  - The ETL refreshes the view after role classification when it exists.
- **Two-stage sequential deduplication** ([`pipeline/api/sql.py`](pipeline/api/sql.py), [`pipeline/api/query_helpers.py`](pipeline/api/query_helpers.py)):
  - Added `DEDUP_JOB_KEY_SQL` (`LOWER(BTRIM(title))` + `company_id` + `location_id`, falling back to `job_id` when any part is missing/NULL) alongside the existing `DEDUP_URL_KEY_SQL`.
  - Updated `TECH_JOBS_CTE` and `_build_tech_jobs_cte()` to run sequentially (`url_deduped_tech_jobs` → `composite_deduped_tech_jobs` → `tech_jobs`), keeping newest `posted_at` with deterministic `job_id` tie-breaking while preserving all underlying `jobs` / `raw_jobs` rows.
  - On `job_market`: `5,382` raw tech rows → `5,264` after exact URL dedup (`-118`) → `4,733` after composite-key dedup (`-531`).
- **`--tech-only` enrichment flag** ([`pipeline/main.py`](pipeline/main.py), [`pipeline/enrichment/extract_skills.py`](pipeline/enrichment/extract_skills.py), [`pipeline/enrichment/extract_requirements.py`](pipeline/enrichment/extract_requirements.py), [`pipeline/enrichment/extract_benefits.py`](pipeline/enrichment/extract_benefits.py)):
  - Added optional `--tech-only` mode (preserving default behavior) to enrich only deduplicated recognized tech roles (`4,733` vs `69,569` jobs; `extract_skills --tech-only` ran in ~1.7s on `job_market`).
- **Migration `015_add_excel_context_match.sql`** ([`pipeline/database/migrations/015_add_excel_context_match.sql`](pipeline/database/migrations/015_add_excel_context_match.sql)):
  - Extended `skill_aliases_match_type_ck` (and [`schema.sql`](pipeline/database/schema.sql) / [`apply_schema.sh`](pipeline/database/apply_schema.sh)) to allow `'excel_context'` and switched the `excel` alias to `excel_context`.
- **API middleware** ([`pipeline/api/middleware.py`](pipeline/api/middleware.py)):
  - Added `CORSMiddleware` configured via `CORS_ALLOWED_ORIGINS` (defaults to `http://127.0.0.1:8501` and `http://localhost:8501`, `GET`/`OPTIONS`, `allow_credentials=False`).
  - Added `GZipMiddleware` for responses over 1 KB.
  - Added request-context HTTP middleware for validated `X-Request-ID` propagation, request timing logs, and security headers (`X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`).
  - Added structured exception handlers returning `503` for `psycopg2.Error` and `500` for unhandled exceptions with `request_id` and no leaked tracebacks or SQL details.
  - Added unit tests in [`pipeline/tests/test_api_middleware.py`](pipeline/tests/test_api_middleware.py).
- **Runtime dependency lockfile** ([`pipeline/requirements.lock`](pipeline/requirements.lock)):
  - Pinned 59 exact runtime and transitive dependency versions for Python 3.14 (macOS arm64), while preserving [`pipeline/requirement.txt`](pipeline/requirement.txt) for the Python 3.10–3.14 CI matrix.
- **Unambiguous location aliases** ([`pipeline/transformation/constant.py`](pipeline/transformation/constant.py)):
  - Added 19 unambiguous Malaysian neighborhood/town aliases (16 in Kuala Lumpur, 2 in Perlis, 1 in Perak). Intentionally left `Ampang` unmapped because it straddles Selangor and W.P. Kuala Lumpur.
  - A read-only dry run against `job_market` showed unlocated jobs would drop from 783 to 446 (0.64% of 69,569 listings) once re-resolved.

### Removed
- **Unused summaries** ([`pipeline/database/migrations/023_drop_unused_summaries.sql`](pipeline/database/migrations/023_drop_unused_summaries.sql)):
  - Drop `mv_tech_jobs`, `skill_trends` and `state_job_summary`, and the code that rebuilt them on every run. They were copies; the API calculates the same kinds of numbers live. Update the code before applying the migration.
  - The exported map file holds only the state shapes. Its job totals were never shown.
- **Unused tables and columns** ([`pipeline/database/migrations/024_drop_unused_tables_and_columns.sql`](pipeline/database/migrations/024_drop_unused_tables_and_columns.sql)):
  - Drop `job_statistics`, `location_mapping` and the script that filled it, and eight columns the pipeline never filled in `companies`, `jobs` and `headcount_sync_state`. Apply it after migration 017.
- The unused Headcount changes-feed functions in [`pipeline/ingestion/sources`](pipeline/ingestion/sources).

### Fixed
- **Salary ranges with one "k"** ([`pipeline/transformation/salary_parser.py`](pipeline/transformation/salary_parser.py)):
  - Read `RM 3 - 5k` as RM 3,000 to 5,000. Previously the minimum was RM 3.
- **Closed jobs in Skill Match** ([`pipeline/api/routers/match.py`](pipeline/api/routers/match.py)):
  - Leave closed jobs out of the ranking and the skill gaps. They had no label there.
- **Kaggle import on by default** ([`pipeline/operations/scheduled_run.py`](pipeline/operations/scheduled_run.py)):
  - The scheduled run downloads the Kaggle archive only when `SKIP_KAGGLE_REFRESH=false`. Previously a missing setting imported it.
- **Jobs left without skills** ([`pipeline/api/sql.py`](pipeline/api/sql.py)):
  - `--tech-only` enrichment covers every tech job, including duplicates, instead of choosing duplicates with its own copy of the API's rule. `skill_trends` now uses the API's rule.
- **One bad character could block the sync** ([`pipeline/ingestion/load_raw_jobs.py`](pipeline/ingestion/load_raw_jobs.py)):
  - Remove characters PostgreSQL cannot store in JSON (NUL and broken emoji halves) before saving jobs or baseline pages.
- **Posting dates one day early** ([`pipeline/api/sql.py`](pipeline/api/sql.py)):
  - Read stored UTC posting dates as Malaysian dates in listings, freshness labels, time windows, and monthly charts.
- **Closed-job check stuck on large backlogs** ([`pipeline/operations/headcount_closed_check.py`](pipeline/operations/headcount_closed_check.py)):
  - Check up to 500 missing jobs per run instead of stopping when there are more. An empty Headcount list still stops it.
- **Open jobs hidden by closed duplicates** ([`pipeline/api/sql.py`](pipeline/api/sql.py), [`pipeline/api/query_helpers.py`](pipeline/api/query_helpers.py)):
  - When duplicate listings are removed, keep an open one over a newer closed one, so it still appears in search.
- **Non-tech titles** ([`pipeline/database/migrations/021_exclude_non_tech_topic_titles.sql`](pipeline/database/migrations/021_exclude_non_tech_topic_titles.sql)):
  - Marketing, teaching, and sales titles that mention cybersecurity are no longer counted as tech jobs. Jobs need reclassifying after the migration.
  - Cybersecurity audit and risk management titles are excluded too ([`022_exclude_security_audit_risk_titles.sql`](pipeline/database/migrations/022_exclude_security_audit_risk_titles.sql)).
- **Errors under load** ([`pipeline/api/database.py`](pipeline/api/database.py)):
  - Requests wait for a free database connection instead of failing with a 503 when more than 10 arrive at once.
- **More filters closing by itself** ([`pipeline/dashboard/listings.py`](pipeline/dashboard/listings.py)):
  - The Job Search filter section stays open when the number of active filters in its title changes.
- **Unclear Insights messages** ([`pipeline/dashboard/charts.py`](pipeline/dashboard/charts.py)):
  - When too few jobs list a salary, suggest a longer time window. With only one month of data, the skill and posting trend charts ask for a longer one instead of drawing loose dots.
- **Charts stuck after dragging** ([`pipeline/dashboard/charts.py`](pipeline/dashboard/charts.py)):
  - Every chart now shows a reset button, because dragging zooms it and there was no visible way to undo that.
- **Headcount salaries** ([`pipeline/ingestion/sources/headcount_normalizer.py`](pipeline/ingestion/sources/headcount_normalizer.py), [`pipeline/transformation/salary_parser.py`](pipeline/transformation/salary_parser.py)):
  - Read Headcount's structured pay, which was ignored, skip pay with no period or an implausibly wide range, detect USD, and stop reading "10-15% hike" as a salary. Existing Headcount jobs need reprocessing.

### Changed
- **Salary charts** ([`pipeline/api/routers/analytics.py`](pipeline/api/routers/analytics.py), [`pipeline/api/sql.py`](pipeline/api/sql.py)):
  - Show a salary range only for groups of at least 20 salaried jobs, and a skill difference only with 20 jobs on each side. Smaller groups gave misleading figures.
  - Require at least 5 employers in each group too, none with over half its jobs, so one employer's pay does not stand in for the market.
  - Count ringgit salaries of 1,500 to 30,000 with no stated period as monthly.
- **More salaries from descriptions** ([`pipeline/transformation/salary_parser.py`](pipeline/transformation/salary_parser.py)):
  - Read unlabelled ringgit ranges that look like pay, "RM 6,000 basic salary", "below", "ranging from" and amounts with no space such as "RM10,000". Allowances, bonuses and other amounts are still ignored. Existing Headcount jobs need reprocessing.
- **Clearer card labels** ([`pipeline/dashboard/formatters.py`](pipeline/dashboard/formatters.py)):
  - Show pay as "MYR 4,500 - 7,000 per month", with "Up to" or "From" when only one end is known, and leave out the work arrangement when it is unknown.
- **Better experience extraction** ([`pipeline/transformation/job_details_parser.py`](pipeline/transformation/job_details_parser.py)):
  - Read "3 years' experience", "Experience: 3-5 years", "3+ years building..." and similar, take the lower end of "6 to 10 years", and ignore company history, stated maximums and preferred-only experience. When an ad asks for several, the highest minimum counts. Existing Headcount jobs need reprocessing.
- **Job facts instead of descriptions** ([`pipeline/dashboard/listings.py`](pipeline/dashboard/listings.py), [`pipeline/api/routers/jobs.py`](pipeline/api/routers/jobs.py)):
  - Listing cards show extracted skills, experience, education, languages, benefits, and salary, with a link to the full ad.
  - The API no longer serves description text, which can contain recruiters' contact details and belongs to the employers. Removed `/api/jobs/{job_id}` and `include_descriptions`; added `language_values` and `language_statuses`. The text stays in the database for search and extraction.
- **Headcount is the default source** ([`pipeline/main.py`](pipeline/main.py)):
  - Running the pipeline without `--source` imports from Headcount instead of downloading Kaggle. CSV imports keep the `jobstreet_kaggle` label unless `--source` is set.
- **Kaggle archive hidden** ([`pipeline/api/sql.py`](pipeline/api/sql.py)):
  - The API and dashboard serve only Headcount jobs. Kaggle jobs stay in the database but are never shown or counted.
- **Cleaner employment types** ([`pipeline/transformation/job_details_parser.py`](pipeline/transformation/job_details_parser.py)):
  - Merge Contract into Contract/Temp and FTE into Full time, stop storing labels such as "Experienced" as types, and read more ways of stating the type. Existing Headcount jobs need reprocessing.
- **More recognized tech titles** ([`pipeline/database/migrations/019_recognize_more_tech_titles.sql`](pipeline/database/migrations/019_recognize_more_tech_titles.sql)):
  - Recognize general developer titles, software engineering and development, and more cloud, AI, data, network, mobile, frontend, security and QA titles. Property, business and product developers stay excluded.
- **Wider Headcount search** ([`pipeline/ingestion/sources/headcount_source.py`](pipeline/ingestion/sources/headcount_source.py), [`pipeline/operations/scheduled_run.py`](pipeline/operations/scheduled_run.py)):
  - Search broad tech title words instead of seven exact titles, and allow up to 1,000 records per scheduled sync. Existing databases need a new Headcount baseline before the next sync.
- **Migration `017_align_constraints_with_schema.sql`** ([`pipeline/database/migrations/017_align_constraints_with_schema.sql`](pipeline/database/migrations/017_align_constraints_with_schema.sql)):
  - Bring older databases in line with `schema.sql`: allow secondary roles, include district and locality in location uniqueness, require a unique `raw_job_id`, stop requiring unique company names, and add missing checks and indexes. No rows are changed.
- **Headcount sync scope** ([`pipeline/operations/headcount_sync.py`](pipeline/operations/headcount_sync.py)):
  - Extract skills, requirements, and benefits only for deduplicated tech roles instead of every job.
- **One pipeline run at a time** ([`pipeline/main.py`](pipeline/main.py)):
  - Stop a manual, scheduled, or Headcount run if another is already processing jobs in the same database.
- **Requirement saving speed** ([`pipeline/enrichment/requirement_repository.py`](pipeline/enrichment/requirement_repository.py)):
  - Insert language and education requirements in bulk instead of one row at a time.
- **Salary search** ([`pipeline/api/sql.py`](pipeline/api/sql.py), [`pipeline/api/query_helpers.py`](pipeline/api/query_helpers.py), [`pipeline/dashboard/listings.py`](pipeline/dashboard/listings.py)):
  - Salary filters and the highest-salary sort divide yearly pay by 12, and the inputs say "per month". Hourly, daily, and unlabelled pay still counts as monthly.
- **Environment switch** ([`pipeline/dashboard/app.py`](pipeline/dashboard/app.py)):
  - Production shows **Switch to Developer** only when `DEVELOPER_DASHBOARD_URL` is set, so public visitors no longer get a local link.
- **Scheduled run reliability** ([`pipeline/operations/scheduled_run.py`](pipeline/operations/scheduled_run.py)):
  - Run daily at 20:00 instead of 02:00, local time.
  - Wait for a sleeping Mac to wake, then keep it from idling to sleep during the run.
  - Report a closed API or dashboard without failing the run, prune expired backups after every run (always keeping the newest three), and retry failed emails.
- **Headcount sync catch-up** ([`pipeline/operations/headcount_sync.py`](pipeline/operations/headcount_sync.py)):
  - Split a backlog larger than the record budget across runs, oldest changes first, and retry dropped connections.
- **Headcount request retries** ([`pipeline/ingestion/sources/headcount_source.py`](pipeline/ingestion/sources/headcount_source.py)):
  - Allow up to two connection and two read retries within the existing total retry limit of three.
- **API and dashboard structure** ([`pipeline/api/routers/`](pipeline/api/routers/), [`pipeline/dashboard/api_client.py`](pipeline/dashboard/api_client.py)):
  - Split the API into endpoint routers and moved cached dashboard HTTP loaders into a shared client module.
- **Dashboard presentation** ([`pipeline/dashboard/app.py`](pipeline/dashboard/app.py)):
  - Added animated overview cards, loading placeholders, and interface transitions with reduced-motion support.
- **Architecture guides** ([`docs/architecture.md`](docs/architecture.md)):
  - Added diagrams for runtime components, deployment, database relationships, ETL, dashboard requests, and local recovery.
- **API query performance** ([`pipeline/api/query_helpers.py`](pipeline/api/query_helpers.py)):
  - Uses the materialized tech-job view when available for unscoped queries; source-filtered queries deduplicate within the selected source.
  - Rolls back failed API database transactions before returning connections to the pool.
- **Skill extraction performance** ([`pipeline/enrichment/skill_extractor.py`](pipeline/enrichment/skill_extractor.py), [`pipeline/enrichment/extract_skills.py`](pipeline/enrichment/extract_skills.py)):
  - Precompiled alias regexes with `@lru_cache` (`whole_word_pattern`, `SENTENCE_SPLIT_PATTERN`, `SWITCH_VERB_PATTERN`) and added `compile_skill_aliases()` / `extract_skill_ids_from_compiled()`.
  - Added a lowercase substring pre-check before regex matching, lazy single-pass sentence splitting for `network_context` aliases, and early skipping for already-matched `skill_id`s.
  - Replaced per-job `DELETE` + per-skill `INSERT` queries with a single-query snapshot of existing `technical` mappings, in-memory set diff, and chunked `UNNEST(%s::bigint[], %s::bigint[])` batch `DELETE`/`INSERT` (`BATCH_SIZE = 10_000`) in one transaction.
- **Dashboard UI upgrades** ([`pipeline/dashboard/listings.py`](pipeline/dashboard/listings.py), [`pipeline/dashboard/insights.py`](pipeline/dashboard/insights.py), [`pipeline/dashboard/charts.py`](pipeline/dashboard/charts.py)):
  - Switched Insights `Focus skill` from free-text `st.text_input` to a searchable `st.selectbox` populated from `load_filter_options()["skills"]`.
  - Converted `% of target jobs` in the Skill Gaps table to `st.column_config.ProgressColumn`.
  - Removed the repeated ` · mentioned` suffix from skill badges and noted it once in the sidebar and `Job Search` captions.
  - Added a **Reset filters** button (`on_click` callback), an active filter count on the `More filters` expander label, a scope clarification caption, `← Prev` / `Next →` pagination buttons in `Job Search`, and a spinner during lazy description loading.
  - Added outside value labels to the Skill Salary Premium chart, `% of total` share to Requirements chart hover tooltips, and currency prefixes to Salary Explorer axis/hover labels when all rows share one currency.

### Fixed
- **Bad jobs blocking the sync** ([`pipeline/transformation/transform_jobs.py`](pipeline/transformation/transform_jobs.py), [`pipeline/transformation/job_details_parser.py`](pipeline/transformation/job_details_parser.py)):
  - Skip a job the database rejects instead of failing the whole batch. It stays `pending` with the reason in `raw_jobs.error_message`, and later runs retry it.
  - Ignore employment types longer than 50 characters, which overflowed the column.
- **Backup target** ([`pipeline/operations/scheduled_run.py`](pipeline/operations/scheduled_run.py)):
  - Stop the scheduled run when `DATABASE_URL` or `DATABASE_URL_UNPOOLED` is set, because its backup only covers the `DB_*` database.
- **Salary parser tests** ([`pipeline/tests/test_salary_parser.py`](pipeline/tests/test_salary_parser.py)):
  - Move the 38 salary and currency examples into the test suite; pytest did not collect them before.
- **`--tech-only` requirement loss** ([`pipeline/enrichment/extract_requirements.py`](pipeline/enrichment/extract_requirements.py), [`pipeline/enrichment/requirement_repository.py`](pipeline/enrichment/requirement_repository.py)):
  - Replace requirements only for the tech jobs being processed. Previously a tech-only run deleted every job's requirements and rebuilt only the tech ones.
- **Job detail responses** ([`pipeline/api/schemas.py`](pipeline/api/schemas.py)):
  - Accept date values for `posted_at` and the posting trend, so **Load full description** no longer fails for jobs with a posting date.
- **Job description formatting** ([`pipeline/dashboard/formatters.py`](pipeline/dashboard/formatters.py), [`pipeline/dashboard/listings.py`](pipeline/dashboard/listings.py)):
  - Recognize more section headings, bold headings, and bullet glyphs; drop script and style blocks; keep line breaks; and stop `$` amounts rendering as math.
  - Load full descriptions through a button callback, and render the overview cards with `st.iframe`.
- **Sync smoke test** ([`pipeline/tests/test_pipeline_smoke.py`](pipeline/tests/test_pipeline_smoke.py)):
  - Stub the Headcount count request, so the test no longer needs an API key or contacts the live service.
- **Work arrangement classification** ([`pipeline/transformation/work_arrangement.py`](pipeline/transformation/work_arrangement.py), [`pipeline/transformation/transform_jobs.py`](pipeline/transformation/transform_jobs.py)):
  - Reordered precedence to check `Hybrid` before `Remote` (fixing hybrid jobs such as `"3 days on-site and 2-day WFH"` that were misclassified as `Remote`).
  - Added optional `title` support so job-title signals like `(Hybrid Working)` and `(WFH Only)` are scanned alongside descriptions.
  - Replaced bare substring matching with context-aware regexes so IT-support phrases (`remote support`, `remote access`, `remote desktop`, `remote management`, `onsite troubleshooting`, `onshore and offshore`) and tech terms (`hybrid cloud`, `hybrid mobile app`, `flexible working hours`) are no longer misclassified.
  - Added unit tests in [`pipeline/tests/test_work_arrangement.py`](pipeline/tests/test_work_arrangement.py).
- **Skill trend accuracy & Excel false positives** (`pipeline/enrichment/aggregate_skill_trends.py`, since removed, [`pipeline/enrichment/skill_extractor.py`](pipeline/enrichment/skill_extractor.py), [`pipeline/api/query_helpers.py`](pipeline/api/query_helpers.py), [`pipeline/dashboard/insights.py`](pipeline/dashboard/insights.py)):
  - Filtered `skill_trends` aggregation strictly to deduplicated recognized tech roles (`TECH_JOBS_CTE`), eliminating non-tech archive noise that inflated `Excel` to 11,938 mentions (only 300 were tech roles).
  - Added `excel_context` matching to reject plain-English verb uses (e.g., `"to excel"`, `"will excel"`; 1,336 hits in `job_market`) and require spreadsheet/office context.
  - Ranked rising/declining skills by **% share of tech job postings** (percentage-point delta, `prior_share_pct` / `recent_share_pct` / `share_change_pp`) instead of raw monthly averages skewed by Kaggle archive bursts. Kept legacy `prior_avg` / `recent_avg` / `change` fields in the API response.
  - Updated the Insights Rising/Declining tables to show **Prior share**, **Recent share**, **Δ pp**, and **Mentions**.
- **Salary Explorer mixed-period axis** ([`pipeline/dashboard/charts.py`](pipeline/dashboard/charts.py)):
  - Grouped salary range charts by `(currency, period)` sorted by sample size so `MYR/month`, `MYR/year`, and `MYR/hour` never share an x-axis, and clarified the empty-state hint for `Min salary sample size`.
- **Dashboard state-selector rerun conflict** ([`pipeline/dashboard/app.py`](pipeline/dashboard/app.py)):
  - Synced `st.session_state["state_quick_select"]` to `selected_state` before rendering the selectbox and moved dropdown updates into an `on_change` callback so map clicks and **Zoom out** are no longer overwritten back to the previous dropdown value.
- **Stale test assertions**:
  - Updated `Cheras` expectation in [`pipeline/tests/test_location_resolution.py`](pipeline/tests/test_location_resolution.py) to `("Cheras", None, None, "W.P. Kuala Lumpur", True)` to match commit `4ab305b`.
  - Updated `test_sample_csv_runs_through_main_and_is_idempotent` in [`pipeline/tests/test_pipeline_smoke.py`](pipeline/tests/test_pipeline_smoke.py) for lazy description loading (match by `company`, assert slim preview returns `""`, and verify `"Laravel"` via `/api/jobs/{job_id}`).
  - Updated [`pipeline/tests/test_skill_extractor.py`](pipeline/tests/test_skill_extractor.py) for batched diff SQL and added `test_extraction_skips_writes_when_nothing_changed`.

### Security
- **Local database access** ([`docker-compose.yml`](docker-compose.yml)):
  - Track the Compose file, and publish PostgreSQL on `127.0.0.1` only instead of every network interface.
- **Dashboard errors** ([`pipeline/run_dashboard.sh`](pipeline/run_dashboard.sh)):
  - Hide error details from visitors; tracebacks stay in the terminal.

## Previous Milestones

- `b56bbf9` / `8b73ebe`: Switched repository licensing from MIT to **GNU AGPL-3.0**, added verbatim [`LICENSE`](LICENSE), and excluded third-party datasets/API data from the code license in [`README.md`](README.md).
- `16e2c4c`: Added dynamic source selector, state quick-selector, chart labels, stacked requirements chart, and lazy descriptions in the dashboard.
