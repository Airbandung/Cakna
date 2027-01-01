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
| Default branch | `production` (`br-winter-thunder-bsb0j1zd`, see the [snapshot](#production-snapshot-production-2027-01-01)) |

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
- [`pipeline/database/apply_reviewed_repairs.py`](../pipeline/database/apply_reviewed_repairs.py) and `backup_database()` in [`pipeline/operations/scheduled_run.py`](../pipeline/operations/scheduled_run.py) still expect discrete `DB_*` variables. `backup_neon()` in the same file reads `DATABASE_URL_UNPOOLED` from `.env.local`.
- Unit tests live in [`pipeline/tests/test_db_connection.py`](../pipeline/tests/test_db_connection.py).

## Restoring a Backup to a Neon Branch

The Mac's nightly job saves weekly backups; see
[Scheduled operations](scheduled-operations.md#behavior-and-recovery).

Because `postgis` and `pg_trgm` are pre-installed on the branch and Neon manages `spatial_ref_sys`, filter those entries out of `pg_restore`'s table-of-contents list and always restore over the **direct (unpooled)** connection string:

```bash
BACKUP=path/to/scheduled-neon-backup.dump
# Use tools at least as new as Neon's PostgreSQL version.
PATH="/opt/homebrew/opt/libpq/bin:$PATH"

# 1. Create a temporary branch with an empty database. Name the owner, because
#    the project has two roles (neondb_owner and cakna_api).
neon branches create --name restore-test --no-secrets
neon databases create --branch restore-test --name restored --owner-name neondb_owner
PG_URL="$(neon connection-string restore-test --database-name restored --role-name neondb_owner)"
case "$PG_URL" in ""|*-pooler*) echo "Need a direct URL" >&2; exit 1;; esac
psql "$PG_URL" -c \
  "CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public; \
   CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;"

# 2. Filter extension and spatial_ref_sys entries from the dump TOC
pg_restore --list "$BACKUP" \
  | awk '!/EXTENSION - (pg_trgm|postgis)/ && !/COMMENT - EXTENSION (pg_trgm|postgis)/ && !/TABLE DATA public spatial_ref_sys /' \
  > /tmp/restore.list

# 3. Restore, check the data, then delete the branch
pg_restore --no-owner --no-privileges --use-list=/tmp/restore.list \
  --exit-on-error -j 2 --dbname="$PG_URL" "$BACKUP"
neon branches delete restore-test
```

These steps restored the 2027-01-01 backup with every table matching. They skip
privileges, so grant the `cakna_api` access again (migration `018`) before using a
restored database for the API.

## Applying Migrations to `production`

`apply_schema.sh` is only for new databases, and **Neon Verify** uses it on an empty
one. A green run therefore does not show which migrations `production` is missing,
or how they behave with its data. For each new migration:

1. Create a temporary branch from `production` and apply the file there with
   `psql -v ON_ERROR_STOP=1 -f`, over the direct URL.
2. Check the data, then apply the same file to `production`.
3. Delete the temporary branch and update the snapshot below.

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

## Production Snapshot (`production`, 2027-01-01)

Neon holds the current Headcount jobs. The local `job_market` database holds the
Kaggle archive and a Headcount copy that stops at 2026-12-31. Kaggle data is kept
off Neon.

- **Schema**: `schema.sql` and migrations `002`–`010` and `012`–`024`
- **Database size**: **98 MB** of the 1024 MB limit
- **Headcount data**: `raw_jobs` 2,782 (`0` pending) · `jobs` 2,782 (`41` closed) · `companies` 434 · `locations` 161 · `job_role_mapping` 2,432 · `job_skills` 22,364 · `job_benefits` 856 · `job_requirements` 3,239
- **Catalogs**: `role_catalog` 29 · `skills` 194 · `skill_aliases` 303 · `benefits` 11 · `requirement_patterns` 29

### Free Plan Watchouts

- **Compute** is limited to 100 hours a month. The maximum size is set to 0.5 CU,
  and the database sleeps after 5 idle minutes. Anything that contacts it every few
  minutes, such as an uptime check, keeps it awake and uses up the hours.
- **Transfer** is limited to 5 GB a month. Keep `page_size` small on `/api/jobs`.
- **Storage**: a test with the Kaggle archive reached 740 MB of the 1024 MB limit.
- **History** covers only 6 hours, so older data comes from the
  [weekly backup](#restoring-a-backup-to-a-neon-branch).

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
- Then runs the closed-job check, which closes jobs Headcount no longer lists and
  reopens ones it lists again. It does not run if the sync fails.
- **The check's cost is not covered by `MAX_RECORDS`.** It lists the ID of every
  matching job, at about one record each and up to 10,000, even when the sync is
  small. It then confirms up to 500 missing jobs; these use no records, but each
  is one of the free plan's 1,000 requests a day.
- Uses HeadcountLabs quota. Set `HEADCOUNT_SYNC_ENABLED=false` in
  `pipeline/.env` on any computer whose nightly run should not fetch the same
  jobs again.
- Requires a repository secret named **`HEADCOUNTLABS_API_KEY`**.
- **First run on a new branch:** When `headcount_sync_state` is empty, trigger
  **Headcount Sync → Run workflow** once with `initial_since` set to an ISO
  timestamp with timezone (e.g. `2026-12-25T00:00:00Z`). `production` is
  already initialized, so its runs omit `initial_since` and resume from the saved
  checkpoint with a 1-hour overlap.
- GitHub may start it hours late, and can disable schedules in a public repository
  after 60 days without activity.
- Writes `raw_jobs`, `jobs`, pending count, checkpoint timestamp, and read-only
  **Data Quality** metrics (duplicate URL rows, missing company/state/description,
  zero-skill counts, unmapped roles, and salary coverage) to the GitHub Actions
  job summary, even if the sync or the closed-job check fails.

## Status

- `Tests` is active, `Neon Verify` is manual, and `Headcount Sync` runs weekly.
  Change its cron to `0 18 * * *` for daily runs once the site is public.
- The first weekly sync was tested by hand on 2027-01-01: 56 records, 14 new jobs
  and 40 closed, in about 4 minutes.
- The read-only `cakna_api` role has no password on Neon yet. Set one before
  hosting the API there.
