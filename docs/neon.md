# Neon (Lakebase Postgres) Setup

This repository is linked to a Neon project for hosted Lakebase Postgres alongside the existing local Docker PostGIS setup.

## Project & Plan Details

| Setting | Value |
| --- | --- |
| Project | `Cakna` (`aged-leaf-51494563`) |
| Organization | `org-royal-dew-62367976` |
| Region | `aws-ap-southeast-1` |
| Postgres version | `18.7` |
| Database / owner | `neondb` / `neondb_owner` |
| Plan | `free_v3` (1024 MB branch logical size limit, up to 10 branches, 6 h history retention) |
| Default branch | `production` (`br-winter-thunder-bsb0j1zd`, schema + migrations `002`–`010`, `012`–`014`, geo boundaries, and live HeadcountLabs ingestion) |

Extensions enabled on `production`:

- `postgis` `3.6.4`
- `pg_trgm` `1.6`

## Repository Files

| File | Purpose | Git status |
| --- | --- | --- |
| [`neon.ts`](../neon.ts) | Declarative branch policy (`auth: false`, `7d` TTL for new non-default branches) | Tracked |
| [`package.json`](../package.json), `package-lock.json` | `@neon/config` (`^1.19.0`) and `@neon/env` (`^2.1.32`) | Tracked |
| `.neon` | Local project/branch pointer (`production`) | Ignored |
| `.env.local` | Pulled Neon env vars (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `NEON_BRANCH`, `NEON_BRANCH_ID`, `NEON_FUNCTION_HOST_SUFFIX`) | Ignored |
| `node_modules/` | Node dependencies for Neon config/env tooling | Ignored |

`pipeline/.env` continues to hold local Docker `DB_*` settings and is untouched.

## Python Connection Behavior

[`pipeline/database/connection.py`](../pipeline/database/connection.py) exposes `get_db_connect_kwargs(use_pooled: bool = False)`, reused by [`pipeline/api/database.py`](../pipeline/api/database.py):

| Caller | `use_pooled` | Priority order |
| --- | --- | --- |
| Pipeline / ETL / admin (`get_db_connection()`) | `False` | `DATABASE_URL_UNPOOLED` → `DATABASE_URL` → `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` |
| FastAPI pool (`_get_or_create_pool()`) | `True` | `DATABASE_URL` → `DATABASE_URL_UNPOOLED` → `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD` |

Notes:

- Local Docker and CI keep working unchanged when neither URL variable is set.
- Without a URL variable, the FastAPI pool uses `DB_API_USER`/`DB_API_PASSWORD` when `DB_API_USER` is set. With one, the login in the URL applies.
- `load_dotenv()` in `connection.py` loads `pipeline/.env`, **not** the root `.env.local`. Export the URL vars explicitly (or use `neon-env run`) when targeting Neon.
- [`pipeline/database/apply_reviewed_repairs.py`](../pipeline/database/apply_reviewed_repairs.py) and `backup_database()` in [`pipeline/operations/scheduled_run.py`](../pipeline/operations/scheduled_run.py) still expect discrete `DB_*` variables.
- Unit tests live in [`pipeline/tests/test_db_connection.py`](../pipeline/tests/test_db_connection.py).

## Restoring a Backup to a Neon Branch

The Mac's nightly job saves weekly backups; see
[Scheduled operations](scheduled-operations.md#behavior-and-recovery).

Because `postgis` and `pg_trgm` are pre-installed on the branch and Neon manages `spatial_ref_sys`, filter those entries out of `pg_restore`'s table-of-contents list and always restore over the **direct (unpooled)** connection string:

```bash
# 1. Create an isolated branch and enable extensions
neon branches create --name <branch-name> --no-secrets
neon psql <branch-name> -- -c \
  "CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public; \
   CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;"

# 2. Filter extension and spatial_ref_sys entries from the dump TOC
pg_restore --list path/to/backup.dump \
  | awk '!/EXTENSION - (pg_trgm|postgis)/ && !/COMMENT - EXTENSION (pg_trgm|postgis)/ && !/TABLE DATA public spatial_ref_sys /' \
  > /tmp/restore.list

# 3. Restore via direct/unpooled URL (never -pooler)
PG_URL="$(neon connection-string <branch-name>)"
case "$PG_URL" in *-pooler*) echo "Refusing pooled URL" >&2; exit 1;; esac
pg_restore --no-owner --no-privileges --use-list=/tmp/restore.list \
  --exit-on-error -j 2 --dbname="$PG_URL" path/to/backup.dump
```

## Switching Between Local and Neon

[`pipeline/run_dashboard.sh`](../pipeline/run_dashboard.sh) accepts either
`DB_NAME` (local) or `DATABASE_URL` / `DATABASE_URL_UNPOOLED` (Neon):

```bash
# Local Docker database (reads pipeline/.env)
cd pipeline
DB_NAME=job_market bash run_dashboard.sh

# Hosted Neon production branch (loads root .env.local)
cd pipeline
set -a; source ../.env.local; set +a
bash run_dashboard.sh
```

Ingest fresh HeadcountLabs listings directly into Neon `production`:

```bash
cd pipeline
set -a; source ../.env.local; set +a
venv/bin/python main.py --source headcountlabs --limit 100
```

## Production Snapshot (`production`, 2026-12-27)

Initialized cleanly without archived Kaggle data so `production` only receives
fresh HeadcountLabs listings (`schema.sql` + migrations `002`–`010`,
`012`–`014`, and `ingestion.load_geo_boundaries`).

- **Database size**: **27 MB** (**52 MB / 1024 MB** branch logical size)
- **Synced Headcount data**: `raw_jobs` 118 (`0` pending) · `jobs` 118 (`102` unique by URL) · `companies` 49 · `locations` 42 · `job_role_mapping` 118 (`0` unmapped) · `job_skills` 721 · `job_benefits` 52 · `job_requirements` 141 · `skill_trends` 245 · `state_job_summary` 16
- **Seeded catalogs**: `role_catalog` 29 · `job_roles` 29 · `skills` 71 · `skill_aliases` 94 · `benefits` 11 · `benefit_catalog` 11 · `benefit_headers` 5 · `requirement_patterns` 29
- **Sync checkpoint**: `headcount_sync_state` 1 row (`last_successful_until = 2026-12-27T09:19:46.782Z`)
- **Posting dates**: `2024-11-08` to `2026-12-26` (`0` missing `posted_at`, `74` older than 30 days)
- **Data quality**: `missing_company` 4 · `missing_state` 19 · `missing_description` 11 · `has_salary` 2 · `zero_skills` 7 (5 with description) · `duplicate_url_rows` 16
- **PostGIS**: `malaysia_geo_reference` has `160 / 160` valid geometries (`ST_IsValid`)

*(The temporary `dev-neon-migration` branch used to verify restoring the Dec 25
archive — 69,550 jobs, 740 MB / 1024 MB, 160/160 valid geometries, FastAPI
`/health` and `/api/statistics` 200 — has been deleted.)*

### Storage & Egress Watchouts

- During the deleted `dev-neon-migration` Kaggle archive test, `jobs` reached
  **459 MB** of the 1024 MB `free_v3` branch limit; audit index sizes and
  retention before any large Kaggle backfill. Current Headcount-only
  `production` is **27 MB** (52 MB logical size).
- `/api/jobs` does not return description text. Keep `page_size` small to conserve Free plan network transfer quota.

## Common Commands

```bash
neon status                                   # Show live branch state
neon config plan                              # Dry-run neon.ts policy
neon branches list                            # List branches
neon inspect db table-sizes --branch production
neon psql production                          # Direct psql session
```

## GitHub Actions CI Integration

CI keeps the fast 5-version Docker matrix (`postgis/postgis:15-3.4`) in
[`.github/workflows/tests.yml`](../.github/workflows/tests.yml) and runs a
separate ephemeral-branch verification workflow in
[`.github/workflows/neon-verify.yml`](../.github/workflows/neon-verify.yml).

### How `neon-verify.yml` works

- Runs only when started by hand (**Neon Verify → Run workflow**), because each
  run uses Neon's free compute. Run it before applying migrations to
  `production`. `tests.yml` runs the full suite on every change, without Neon.
- Creates an ephemeral branch (`ci-<run_id>-<run_attempt>`) with a 2-hour
  expiry safety net (`--expires-at`).
- Creates a dedicated `job_market_smoke` database inside that branch so it
  never collides with `neondb` (even after `production` is populated) and
  satisfies existing `DB_NAME=job_market_smoke` test guards.
- Runs [`pipeline/database/apply_schema.sh`](../pipeline/database/apply_schema.sh)
  (`schema.sql` and the ordered migrations listed in that script) over the masked
  direct (`DATABASE_URL_UNPOOLED`) URL, then runs `tests/test_db_connection.py` with both
  `DATABASE_URL` (pooled) and `DATABASE_URL_UNPOOLED` (direct) exported.
- Deletes the ephemeral branch in `if: always()`.
- If `NEON_API_KEY` is not yet configured, it logs a warning and skips cleanly.
- Verified end-to-end with the full suite, before it was reduced, via dry run on `ci-dryrun-verify` (deleted after run):
  Postgres `18.7` / PostGIS `3.6.4`, **265/265 pytest tests passed** (5m41s
  over remote connection).

### Enabling `neon-verify.yml`

1. Create a **project-scoped** Neon API key restricted to your Neon project in
   the Neon Console (**Settings → API keys**) or via the CLI.
2. Add it as a GitHub repository secret named `NEON_API_KEY`.
3. Add a GitHub repository variable named `NEON_PROJECT_ID` (under **Settings →
   Secrets and variables → Actions → Variables**). Both `neon-verify.yml` and
   `headcount-sync.yml` require this variable and skip cleanly if it is unset.

### Scheduled Headcount Sync (`headcount-sync.yml`)

[`.github/workflows/headcount-sync.yml`](../.github/workflows/headcount-sync.yml)
runs every Monday at
**02:00 Asia/Kuala_Lumpur (`0 18 * * 0` UTC)** against Neon `production`:

- Reuses the existing `NEON_API_KEY` secret to fetch the **direct**
  (`DATABASE_URL_UNPOOLED`) connection string (required for
  `pg_try_advisory_lock`).
- Runs `python -m operations.headcount_sync --max-records "$MAX_RECORDS"`
  (defaults to `1000`; configurable via `HEADCOUNT_SYNC_MAX_RECORDS` variable or
  manual `workflow_dispatch` input).
- Also marks jobs that Headcount no longer lists as closed.
- Uses HeadcountLabs quota. Set `HEADCOUNT_SYNC_ENABLED=false` in
  `pipeline/.env` on any computer whose nightly run should not fetch the same
  jobs again.
- Requires a repository secret named **`HEADCOUNTLABS_API_KEY`**.
- **First run on a new branch:** When `headcount_sync_state` is empty, trigger
  **Headcount Sync → Run workflow** once with `initial_since` set to an ISO
  timestamp with timezone (e.g. `2026-12-25T00:00:00Z`). `production` is
  already initialized (`last_successful_until = 2026-12-27T09:19:46.782Z`), so
  subsequent runs omit `initial_since` and resume from the saved
  checkpoint with a 1-hour overlap.
- Writes `raw_jobs`, `jobs`, pending count, checkpoint timestamp, and read-only
  **Data Quality** metrics (duplicate URL rows, missing company/state/description,
  zero-skill counts, unmapped roles, and salary coverage) to the GitHub Actions
  job summary.

## Status

- `Tests` is active, `Neon Verify` is manual, and `Headcount Sync` runs weekly.
- On 2027-01-01, migrations `015`–`024` were applied to `production` and its data
  was replaced with the 2,768 Headcount jobs from the local database.
- Migration `014_expand_role_catalog_specialties.sql` has been applied to Neon
  `production`, all 118 jobs reclassified across 7 roles (`0` unmapped), and
  `employment_type` backfilled (`18` additional rows populated; `84` remain
  unlisted).
- Migration `013_add_mobile_observability_skills.sql` has been applied to Neon
  `production` (9 aliases across 8 skills) and skill extraction backfill
  confirmed idempotent (`721` `job_skills` links, `57` across the 8 new skills,
  plus `24` `C++` links).
