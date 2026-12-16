# Database Design

## Engine

The schema is designed for PostgreSQL 15+ with PostGIS. The Docker Compose
service uses `postgis/postgis:15-3.4`.

The clean target schema is [`pipeline/database/schema.sql`](../pipeline/database/schema.sql).
It creates the `postgis` extension and should be used for a new database. It
is not a migration script and should not be run against an existing database
without review.

The historical [`001_align_live_schema.sql`](../pipeline/database/migrations/001_align_live_schema.sql)
is a partial migration for the older live schema, not a complete conversion to
the target schema. It clears reversed salary ranges and does not backfill salary
currencies, reprocess locations, or run enrichment. Back up the database and
test any migration on a restored copy before applying it.

The older live schema retains different constraints, including its company and
location uniqueness rules, role mapping primary key, nullable columns, and
several missing checks. The target constraints below describe a new database,
not necessarily an existing migrated database.

## Medallion layout

### Bronze

`raw_jobs`

- immutable source payload in `raw_data` JSONB
- source and external-ID natural key
- processing status and timestamps
- one normalized job relationship

### Silver

Core dimensions:

- `companies`
- `locations`
- `job_roles`
- `skills`
- `benefits`

Core normalized fact:

- `jobs`

Relationship tables:

- `job_role_mapping`
- `job_skills`
- `job_requirements`
- `job_benefits`

### Gold

- `state_job_summary`: all-job totals by state
- `job_statistics`: optional aggregate snapshots
- `skill_trends`: optional skill monthly trends

## Geographic tables

`malaysia_geo_reference` stores state and district polygons in
EPSG:4326 MultiPolygon geometry.

`location_aliases` maps alternate names to geographic references.

`location_mapping` retains raw location strings and optional verified resolved
values for future/location-audit use.

## Key constraints

- one raw job ID can have at most one normalized job
- source plus external job ID is unique
- one job has at most one primary role
- salary minimum cannot exceed maximum
- salary currency, where stored, is a three-letter uppercase code
- experience cannot be negative
- requirement status is one of `required`, `preferred`, or `unclear`
- relationship rows cascade when their parent job is deleted

## Indexes

The target schema includes indexes for:

- active, company, and location job lookups
- raw-job processing status
- role, skill, benefit, and requirement lookups
- location alias and mapping geographic references
- PostGIS state/district geometry

## Setup

Start PostGIS:

```bash
docker compose up -d db
```

Create a clean database:

```bash
psql "postgresql://admin:admin123@localhost:5432/job_market" \
  -f pipeline/database/schema.sql
```

Load state and district boundaries:

```bash
cd pipeline
DB_NAME=job_market venv/bin/python ingestion/load_geo_boundaries.py
```