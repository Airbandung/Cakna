# ETL Pipeline

## Entry point

Run `pipeline/main.py` from `pipeline/`:

```bash
DB_NAME=job_market venv/bin/python main.py
DB_NAME=job_market venv/bin/python main.py --input-csv tests/fixtures/smoke_jobs.csv
DB_NAME=job_market venv/bin/python main.py --limit 25 --reprocess
```

The default source downloads the `azraimohamad/jobstreet-all-job-dataset`
KaggleHub dataset and reads the first discovered CSV. `--limit` is applied
after download.

## Run sequence

1. Read a DataFrame from Kaggle or local CSV.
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
- source posting metadata
- raw-to-normalized job linking

When a description changes, transformation deletes existing technical skill
and benefit tags for that listing before the normalized record is updated.
Normal refreshes preserve benefit tags for unchanged descriptions.

## Enrichment

### Roles

The role classifier scans titles only. Each supported role has include,
exclusion, and optional context rules. It writes at most one primary
`job_role_mapping` row with confidence `1.0`.

### Skills

Technical skills are extracted from the full job description. Existing `Go`
tags are removed if the current description no longer qualifies. The database
cannot distinguish manually added technical tags from extracted tags.

### Requirements

Language and education mentions are grouped by requirement value and status.
Status is `required`, `preferred`, or `unclear`; `evidence` contains the source
clause used for the extraction.

### Benefits

Benefit extraction starts at recognized benefits headers and applies mapping
keywords. A normal run adds detected tags. `--rebuild` deletes and recreates
all tags and also removes manual tags.

## Processing status

| Status | Meaning |
| --- | --- |
| `pending` | New or changed raw record awaiting transformation |
| `processed` | Transformation completed |

Errors should be retried through a new or reprocessed raw record.