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
| Default branch | `production` (`br-winter-thunder-bsb0j1zd`, unprotected — **not yet populated**) |
| Dev migration branch | `dev-neon-migration` (`br-round-frost-bsu2ksar`, restored & verified) |

Extensions enabled on `dev-neon-migration`:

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
- `load_dotenv()` in `connection.py` loads `pipeline/.env`, **not** the root `.env.local`. Export the URL vars explicitly (or use `neon-env run`) when targeting Neon.
- [`pipeline/database/apply_reviewed_repairs.py`](../pipeline/database/apply_reviewed_repairs.py) and `backup_database()` in [`pipeline/operations/scheduled_run.py`](../pipeline/operations/scheduled_run.py) still expect discrete `DB_*` variables.
- Unit tests live in [`pipeline/tests/test_db_connection.py`](../pipeline/tests/test_db_connection.py).

## Restoring a Backup to a Neon Branch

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

## Verification Snapshot (`dev-neon-migration`, 2026-12-25)

Restored from `data/backups/scheduled-job-market-20261224T180040313630Z.dump` (exit `0`, 9m15s, no errors).

- **Logical size**: **740.0 MB / 1024 MB** (284 MB headroom)
  - `jobs`: `459 MB` (includes `search_vector` + GIN/trgm indexes)
  - `raw_jobs`: `156 MB`
  - `job_requirements`: `19 MB`
  - `spatial_ref_sys`: `6.9 MB`
  - `malaysia_geo_reference`: `5.2 MB`
- **Row counts** (25 user tables restored): `raw_jobs` 69,550 · `jobs` 69,550 · `companies` 20,804 · `job_requirements` 126,628 · `job_skills` 42,939 · `job_benefits` 35,785 · `job_role_mapping` 5,528 · `locations` 691 · `state_job_summary` 16
- **PostGIS**: `malaysia_geo_reference` has `160 / 160` valid geometries (`ST_IsValid`)
- **Full-text search**: `jobs.search_vector @@ plainto_tsquery('english', 'python')` matched `1,470` rows
- **Python connections**:
  - Direct (`get_db_connection()`): `69,550` jobs on Postgres `18.7`
  - Pooled (`api.database._db_connection()`): `16` rows from `state_job_summary` on `neondb`
- **FastAPI smoke checks** (`TestClient` over pooled URL):
  - `GET /health` → `200` (27 bytes)
  - `GET /api/statistics` → `200` (2,108 bytes)
  - `GET /api/jobs?limit=2&q=python` → `200` (90,143 bytes)

### Storage & Egress Watchouts

- `jobs` is already **459 MB** of the 1024 MB `free_v3` branch limit; audit index sizes and retention before large backfills.
- `GET /api/jobs?limit=2&q=python` returned ~90 KB for 2 rows (full descriptions included). Watch payload size to conserve Free plan network transfer quota.

## Common Commands

```bash
neon status                                   # Show live branch state
neon config plan                              # Dry-run neon.ts policy
neon branches list                            # List branches
neon inspect db table-sizes --branch dev-neon-migration
neon psql dev-neon-migration                  # Direct psql session
```

## GitHub Actions CI Integration

CI keeps the fast 5-version Docker matrix (`postgis/postgis:15-3.4`) in
[`.github/workflows/tests.yml`](../.github/workflows/tests.yml) and runs a
separate ephemeral-branch verification workflow in
[`.github/workflows/neon-verify.yml`](../.github/workflows/neon-verify.yml).

### How `neon-verify.yml` works

- Triggers on pushes to `main` and same-repo pull requests when
  `pipeline/database/**`, `pipeline/api/database.py`,
  `pipeline/tests/test_db_connection.py`, `neon.ts`, or the workflow itself
  changes (plus `workflow_dispatch`).
- Creates an ephemeral branch (`ci-<run_id>-<run_attempt>`) with a 2-hour
  expiry safety net (`--expires-at`).
- Creates a dedicated `job_market_smoke` database inside that branch so it
  never collides with `neondb` (even after `production` is populated) and
  satisfies existing `DB_NAME=job_market_smoke` test guards.
- Applies `schema.sql` and migrations `002`–`010` + `012` over the masked
  direct (`DATABASE_URL_UNPOOLED`) URL, then runs `pytest` with both
  `DATABASE_URL` (pooled) and `DATABASE_URL_UNPOOLED` (direct) exported.
- Deletes the ephemeral branch in `if: always()`.
- If `NEON_API_KEY` is not yet configured, it logs a warning and skips cleanly.
- Verified end-to-end via dry run on `ci-dryrun-verify` (deleted after run):
  `schema.sql` + migrations `002`–`010` + `012` applied cleanly on Postgres
  `18.7` / PostGIS `3.6.4`, and **265/265 pytest tests passed** (5m41s over
  remote connection).

### Enabling `neon-verify.yml`

1. Create a **project-scoped** Neon API key restricted to `aged-leaf-51494563`
   in the Neon Console (**Settings → API keys**) or via the CLI.
2. Add it as a GitHub repository secret named `NEON_API_KEY`.
3. Optionally set a repository variable `NEON_PROJECT_ID` (defaults to
   `aged-leaf-51494563`).

## Pending Decisions

- Promote/restore the verified dataset into `production` (currently empty) and remove `dev-neon-migration` once confirmed.
- Add the project-scoped `NEON_API_KEY` GitHub secret and trigger `Neon Verify` via `workflow_dispatch` to validate end-to-end.
- Push commits on `main` to `origin/main`.
