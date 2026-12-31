# ETL Pipeline

## Processing sequence

The normal one-shot pipeline follows this sequence. The resumable baseline
and filtered update poller have additional state and recovery behavior
described below.

```mermaid
sequenceDiagram
    actor Operator
    participant Source as Kaggle, HeadcountLabs, or CSV
    participant ETL as Python pipeline
    participant DB as PostgreSQL / PostGIS

    Operator->>ETL: Start import
    ETL->>Source: Extract listings
    Source-->>ETL: Source records
    ETL->>DB: Validate enrichment catalogs
    ETL->>DB: Load new or changed raw jobs
    opt Reprocess requested
        ETL->>DB: Mark matching raw jobs pending
    end
    ETL->>DB: Transform pending jobs and dimensions
    ETL->>DB: Classify roles
    opt Materialized tech-job view exists
        ETL->>DB: Refresh the view concurrently
    end
    ETL->>DB: Extract skills, requirements, and benefits
    ETL->>DB: Rebuild skill trends and state summary
    ETL-->>Operator: Log completion or error
```

## Entry point

Run `pipeline/main.py` from `pipeline/`:

```bash
DB_NAME=job_market venv/bin/python main.py --limit 25
DB_NAME=job_market venv/bin/python main.py --max-api-records 100
DB_NAME=job_market venv/bin/python main.py --input-csv tests/fixtures/smoke_jobs.csv
DB_NAME=job_market venv/bin/python main.py --limit 25 --reprocess
```

`--source jobstreet_kaggle` downloads the `azraimohamad/jobstreet-all-job-dataset`
KaggleHub dataset and reads the first discovered CSV. `--limit` is applied
after download. CSV imports use the same label unless `--source` is set.
The default `headcountlabs` source uses `HEADCOUNTLABS_API_KEY` from
`pipeline/.env` and follows the API's cursor pagination. IDs remain strings and
are stored under the source-specific identity `headcountlabs`.
Headcount requests reuse connections and retry HTTP 429 and 5xx responses with
backoff, honoring `Retry-After`. Connection and read failures can each be
retried up to two times, subject to the overall limit of three retries per
request. Retries may incur additional API charges and are not included in the
record budget.
The HeadcountLabs request is limited to Malaysian jobs and uses one broad title
query (`TITLE_QUERY`, at most 200 characters): software, developer, programmer,
DevOps, cybersecurity and full stack; data engineers, scientists and analysts;
and analytics, cloud, network, security, AI, QA, backend and frontend engineers.
Unrelated matches are stored, but the dashboard shows only recognized tech
roles. Results are
filtered against those title terms locally because the API can return unrelated
search results. The page size is fixed per request sequence, up to 50 records;
`--limit` caps accepted records, not API records retrieved or billed. Local
filtering and the final full page can cause additional records to be retrieved.
Each one-shot import or update poll logs `fetched_total`, `accepted_total`, and
`yield_pct` (accepted normalized jobs divided by fetched records), including on
incomplete runs. A yield is `n/a` when no records were fetched. A limit or an
error can leave fetched records unprocessed, reducing yield independently of
title filtering. Resumable baseline collection uses a separate processing path
and does not emit these extraction totals.
For a budgeted one-shot import, use `--max-api-records` instead of `--limit`. It
reserves page capacity, including locally filtered records. If pagination
exceeds the budget, fetched matches are processed, the command fails, and
the baseline is incomplete. The cursor is not saved: retrying starts over and
can consume quota for the same records. The logged baseline start timestamp is
useful for an overlapping update poll only after a complete baseline.
If a returned matching job cannot be normalized, the baseline also stops and
reports the error after processing valid jobs collected so far. The invalid
job is not imported.
This is a paginated initial load, not an incremental changes-feed sync.
Known and derived Headcount values are normalized before raw
loading, and listed postings are checked for the latest available date and
usable application and salary details.

## Resumable Headcount baseline

Apply migration `010_add_headcount_baseline.sql` before using this opt-in
baseline. From `pipeline/`, run one batch at a time:

```bash
DB_NAME=job_market venv/bin/python -m operations.headcount_baseline --max-records 100
DB_NAME=job_market venv/bin/python -m operations.headcount_baseline --process-only
```

Each run reserves at most the specified number of requested API records
(default 100). The page size is fixed at 50 for the whole baseline, so the
budget must be at least 50 and any remainder under 50 is unused. Each full
response page and its next cursor are committed together before processing.
The next run processes any saved pages first, then resumes from that cursor.
`--process-only` processes saved pages without an API request. Processing runs
the normal enrichment steps over the whole database.

`headcount_baseline_state` stores one row for the Headcount scope, not one row
per job. Check collection progress and review counts without an API request:

```sql
SELECT s.started_at, s.complete, s.blocked_reason,
       COUNT(p.page_id) AS saved_pages,
       COALESCE(SUM(jsonb_array_length(p.payload->'data')), 0) AS saved_records,
       COUNT(p.page_id) FILTER (WHERE p.processed_at IS NULL) AS pending_pages,
       COALESCE(SUM(jsonb_array_length(p.review)), 0) AS review_records
FROM headcount_baseline_state s
LEFT JOIN headcount_baseline_pages p ON p.scope = s.scope
WHERE s.scope = 'headcountlabs'
GROUP BY s.scope, s.started_at, s.complete, s.blocked_reason;
```

`complete` means the API returned its final page; it does not mean all saved
pages were processed or review records resolved. An incomplete collection or
unresolved review records produce exit code 2.
Saved response pages contain all returned jobs, including locally filtered
ones. A missing employer or other unnormalizable matching record is retained
in its saved page for review; the baseline does not insert it into `jobs`, so
it will not appear in dashboard listings unless imported separately. Inspect
reviews in PostgreSQL with:

```sql
SELECT p.page_id, r.item->>'error' AS error,
       p.payload->'data'->((r.item->>'index')::integer) AS source_job
FROM headcount_baseline_pages p
CROSS JOIN LATERAL jsonb_array_elements(p.review) AS r(item)
WHERE p.scope = 'headcountlabs'
ORDER BY p.page_id, (r.item->>'index')::integer;
```

Review records require a separate manual resolution; they are not automatically
retried or marked resolved. Do not treat collection completion as a fully
imported baseline while reviews remain. Different Headcount job IDs may point
to the same source posting; verify the source and posting identity before
importing or merging them. Do not infer missing employers from an opaque source
identifier.

The page cursor is bound to the query, `updated` sort, and page size; changed
scope is refused. Rejected cursors require investigation, not an automatic
restart. The API can charge for a response lost before the database commit, or
for a failed request; the budget is not a monthly spending guarantee.
Jobs can change during pagination. The baseline start time is stored in
`headcount_baseline_state` for an overlapping catch-up after collection; no
catch-up is started automatically. Filtered update polling cannot guarantee
gap-free reconciliation. Baseline and poller runs
share an advisory lock. Every ETL run also takes the lock described in
[Run sequence](#run-sequence).

## Headcount filtered update polling

Apply migration `009_add_headcount_sync_state.sql` before using this opt-in
poller. Migration `011_add_headcount_changes_cursor.sql` is only a legacy
checkpoint schema and is not required for the current poller. After an initial
baseline, choose a timezone-aware start time that overlaps the baseline and
run:

```bash
DB_NAME=job_market venv/bin/python -m operations.headcount_sync --since 2026-12-01T00:00:00Z
DB_NAME=job_market venv/bin/python -m operations.headcount_sync
```

Only the first run accepts `--since`. Subsequent runs use the last successful
window end with one hour of overlap for the fresh-job list. A changed
title-query scope requires a new baseline; do not silently reuse its
checkpoint. To start one, rename the old scope in `headcount_baseline_state` and
`headcount_baseline_pages`, run `operations.headcount_baseline` until complete,
delete the `headcount_sync_state` row, then run the poller with `--since` set to
one hour before the new baseline's `started_at`.

Each poller run requests at most 100 fresh API records by default. Set
`--max-records` to a different positive limit if needed. Fresh-job page
capacity includes records filtered out locally. This is not a monthly quota
limit: earlier requests, failed requests, retries, other clients, and API
billing behavior can affect total usage.

Before fetching, the poller asks the free `/v1/jobs/count` endpoint how many
records the window holds. If a backlog would exceed the budget, it ends the
window earlier so the run takes the oldest changes first, advances the
checkpoint to that point, and leaves the rest for later runs. One run covers
one window. It fails without advancing only if more records than the budget
changed within about a minute of the checkpoint; run it manually with a higher
`--max-records` in that case. Connection failures are retried for about nine
minutes in addition to the per-request retries.

If pagination still exceeds the budget, or a matching job cannot be normalized,
the poller processes the jobs it already fetched, reports an error, and does
not advance the checkpoint.
When a window has no accepted jobs, the poller skips the normal enrichment
pipeline but still advances the checkpoint after a successful extraction.
The poller runs skill, requirement, and benefit enrichment with `--tech-only`.
To refresh those for other jobs, run the three `enrichment.extract_*` modules
without that flag. Monitor API usage and back up the database.
If another ETL run is in progress, the poller fails after fetching, without
advancing the checkpoint.

Headcount list requests return current matching jobs. The poller does not
request the global changes feed or detect closed jobs, and does not guarantee
gap-free updates. Existing changes-feed checkpoints remain stored but are not
advanced. Dashboard visibility across sources is controlled by the
`time_window` selector rather than a hardcoded 30-day Headcount cap; this does
not change stored active status or prove jobs are closed. Scheduled polling is
disabled by default; see [scheduled operations](scheduled-operations.md) to
enable it after initializing the checkpoint.

## Run sequence

Only one run can process jobs in a database at a time. A second run stops with
`Another pipeline run is already in progress`; start it again once the first
finishes. Running an individual step module directly does not take this lock.

1. Read a DataFrame from Kaggle, HeadcountLabs, or local CSV.
2. Load unique raw records into `raw_jobs`.
3. Mark matching IDs pending when `--reprocess` is used.
4. Transform pending raw records into `jobs`, `companies`, and `locations`.
5. Classify primary roles from titles, with description context for selected
   ambiguous titles.
6. Extract technical skills using cached regexes, `excel_context` /
   `go_language` / `network_context` disambiguation, and batched `UNNEST`
   diff writes.
7. Extract language and education requirements.
8. Extract benefits from recognized benefits sections.
9. Rebuild monthly `skill_trends` counts from `job_skills` and `jobs.posted_at`
   restricted to the deduplicated tech jobs the API shows.
10. Rebuild the all-job state summary.

The normal enrichment steps run across the database, not only over the current
input. `--limit` therefore does not limit enrichment or summary scope.
`--tech-only` limits skill, requirement, and benefit enrichment to recognized
tech jobs, duplicates included because the API may show any copy; role classification and summary generation still run normally.
Existing tags and requirements of other jobs are left unchanged.

After role classification, the pipeline concurrently refreshes `mv_tech_jobs`
if migration 016 is installed. Updates made outside the normal pipeline do not
automatically refresh it; after such changes, refresh the view explicitly
before relying on unscoped dashboard results:

```sql
REFRESH MATERIALIZED VIEW CONCURRENTLY public.mv_tech_jobs;
```

## Raw loading

Raw rows are converted to JSON while preserving non-NaN values. Characters that
PostgreSQL cannot store in JSON (NUL and broken emoji halves) are removed. Duplicate IDs
inside one input are checked for exact agreement. Conflicts raise
`ValueError` and no records are loaded.

An existing `(source, external_job_id)` row is updated only when its JSON
differs. The update resets `processing_status` to `pending` and clears
processed and error timestamps.

## Transformation

Transformations include:

- company dimensions
- state/district/city/location dimensions
- normalized salary minimum, maximum, period, and currency
- work-arrangement detection
- employment type from a labeled job schedule or type, an explicit intern,
  contract or freelance title, or a clear phrase; unrecognized labels are left
  empty, and contract, temporary and freelance share `Contract/Temp`
- seniority markers from titles and the highest required minimum
  years of experience from descriptions
- source posting metadata
- raw-to-normalized job linking

Salary parsing supports space-grouped thousands and limits an "up to"
qualifier to the salary expression, rather than a following bonus note.
Dollar symbols alone do not identify a currency.
In a range such as `RM 3 - 5k`, the `k` applies to both numbers.
Ambiguous experience ranges are left unset. Transformation does not fetch URLs
stored in metadata, so URL-only details require a separate enrichment step.

### Module responsibilities

The transformation and source modules are split by responsibility while
preserving their existing public entry points:

- `transformation/transform_jobs.py` coordinates pending raw jobs and per-job
  parsing.
- `transformation/job_transform_repository.py` contains SQL reads/writes for
  raw jobs, companies, locations, normalized jobs, and stale enrichment tags.
- `ingestion/sources/headcount_source.py` coordinates title filtering,
  pagination, record budgets, extraction totals, and public source exceptions.
- `ingestion/sources/headcount_client.py` owns HeadcountLabs HTTP parameters,
  authentication, timestamps, and response validation.
- `ingestion/sources/headcount_normalizer.py` owns record and location
  normalization shared by live extraction and baseline processing.
- `enrichment/extract_requirements.py` coordinates requirement extraction jobs
  and database persistence.
- `enrichment/requirement_parser.py` contains database-independent clause,
  heading, match, evidence, and status parsing.
- `enrichment/requirement_repository.py` loads requirement patterns and
  creates/replaces requirement-table records.
- `enrichment/classify_roles.py` coordinates role classification;
  `role_classifier.py` holds matching rules and `role_repository.py` owns
  catalog and mapping queries.
- `database/apply_reviewed_repairs.py` owns repair CLI arguments and transaction
  orchestration.
- `database/reviewed_repairs.py` contains typed CSV rows, stale-review checks,
  repair SQL, and state-summary refresh behavior.

These boundaries keep extraction and parsing testable without PostgreSQL and
allow database-backed modules to reuse the same implementation as the live
pipeline. Existing module-level public functions remain the compatibility
surface for the CLI, scheduled operations, and tests.

### Reviewed database repairs

The reviewed location and salary repair script requires the local review CSVs
in `data/review/`, an independently restored copy of the pre-repair database,
and a separate restore of the original salary baseline. With `DB_HOST`,
`DB_PORT`, `DB_USER`, and `DB_PASSWORD` set for the database server, run:

```bash
venv/bin/python -m database.apply_reviewed_repairs \
  --target-database restored_target --baseline-database restored_baseline \
  --location-review /path/to/locations.csv \
  --salary-review /path/to/salaries.csv
```

The two review-path options are optional and default to the dated CSVs under
`data/review/`. Relative paths are resolved from the current directory.
The default is a dry run that rolls back. To test the actual commit on the
restored target, add `--apply --confirm-live restored_target`; rerun the dry
run to check that no updates remain. Do not apply to a live database until the
restored test succeeds, a fresh backup is available, and other writers are
stopped. The confirmation value must always exactly match the target database.

When a description changes, transformation deletes existing technical skill
and benefit tags for that listing before the normalized record is updated.
Normal refreshes preserve benefit tags for unchanged descriptions.

## Enrichment

### Roles

The role classifier primarily scans titles. Each supported role has include,
exclusion, and optional context rules in `role_catalog`. For QA titles, the
classifier also checks the job description for software-testing context to
avoid misclassifying manufacturing or quality-control roles. It writes at most
one primary `job_role_mapping` row with confidence `1.0`. IT technician titles
can also use description context. See the
[role-classification guide](role-classification.md) for precedence, catalog
updates, and replacement behavior.

### Skills

Technical skills are extracted from both `jobs.title` and `jobs.description`
using `skill_aliases`. Technical tags that no longer match are removed. The
database cannot distinguish manually added technical tags from extracted tags.
Ambiguous networking aliases use nearby networking terms within the same
sentence.

### Requirements

Language and education mentions are grouped by requirement value and status.
Status is `required`, `preferred`, or `unclear`; `evidence` contains the source
clause used for the extraction. Matching patterns are read from
`requirement_patterns`; status matching logic remains in Python. Recognized
required/preferred headings provide a status when the mention has no explicit
status cue, and the heading is included in its evidence. A required heading
does not imply a completed degree when the text says it is being pursued or
accepts equivalent work experience.

### Benefits

Benefit extraction starts at database-backed `benefit_headers` and applies
keywords from `benefit_catalog`. A normal run adds detected tags. `--rebuild`
deletes and recreates all tags and also removes manual tags.

## Processing status

| Status | Meaning |
| --- | --- |
| `pending` | New or changed raw record awaiting transformation, or one the database rejected (see `error_message`) |
| `processed` | Transformation completed |

Rejected jobs stay `pending`, and later pipeline runs for the same source retry
them automatically. A Headcount sync that finds no new jobs, or a `--reprocess`
run on other jobs, does not retry them. To re-run a job already marked `processed`, use
`--reprocess`.