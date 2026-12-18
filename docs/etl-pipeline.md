# ETL Pipeline

## Entry point

Run `pipeline/main.py` from `pipeline/`:

```bash
DB_NAME=job_market venv/bin/python main.py
DB_NAME=job_market venv/bin/python main.py --source headcountlabs --limit 25
DB_NAME=job_market venv/bin/python main.py --input-csv tests/fixtures/smoke_jobs.csv
DB_NAME=job_market venv/bin/python main.py --limit 25 --reprocess
```

The default source downloads the `azraimohamad/jobstreet-all-job-dataset`
KaggleHub dataset and reads the first discovered CSV. `--limit` is applied
after download. The `headcountlabs` source uses `HEADCOUNTLABS_API_KEY` from
`pipeline/.env` and follows the API's cursor pagination. IDs remain strings and
are stored under the source-specific identity `headcountlabs`.
The HeadcountLabs request is limited to Malaysian jobs and uses title queries
for data engineer, software engineer and backend developer roles. Each API
page is normalized before raw loading.

## Run sequence

1. Read a DataFrame from Kaggle, HeadcountLabs, or local CSV.
2. Load unique raw records into `raw_jobs`.
3. Mark matching IDs pending when `--reprocess` is used.
4. Transform pending raw records into `jobs`, `companies`, and `locations`.
5. Classify primary roles from titles.
6. Extract technical skills.
7. Extract language and education requirements.
8. Extract benefits from recognized benefits sections.
9. Rebuild the all-job state summary.

The normal enrichment steps run across the database, not only over the current
input. `--limit` therefore does not limit enrichment or summary scope.

## Raw loading

Raw rows are converted to JSON while preserving non-NaN values. Duplicate IDs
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
- employment type from a labeled job schedule or an explicit intern title
- seniority markers from titles and minimum experience from unambiguous
  experience requirements
- source posting metadata
- raw-to-normalized job linking

Salary parsing supports space-grouped thousands and limits an "up to"
qualifier to the salary expression, rather than a following bonus note.
Dollar symbols alone do not identify a currency.
Ambiguous experience ranges are left unset. Transformation does not fetch URLs
stored in metadata, so URL-only details require a separate enrichment step.

### Reviewed database repairs

The reviewed location and salary repair script requires the local review CSVs
in `data/review/`, an independently restored copy of the pre-repair database,
and a separate restore of the original salary baseline. With `DB_HOST`,
`DB_PORT`, `DB_USER`, and `DB_PASSWORD` set for the database server, run:

```bash
venv/bin/python -m database.apply_reviewed_repairs \
  --target-database restored_target --baseline-database restored_baseline
```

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
one primary `job_role_mapping` row with confidence `1.0`.

### Skills

Technical skills are extracted from the full job description using
`skill_aliases`. Technical tags that no longer match are removed. The database
cannot distinguish manually added technical tags from extracted tags. Ambiguous
networking aliases use nearby networking terms within the same sentence.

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
| `pending` | New or changed raw record awaiting transformation |
| `processed` | Transformation completed |

Errors should be retried through a new or reprocessed raw record.