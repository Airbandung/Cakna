# Database Design

## Engine

The schema is designed for PostgreSQL 15+ with PostGIS. The Docker Compose
service uses `postgis/postgis:15-3.4`.

The clean target schema is [`pipeline/database/schema.sql`](../pipeline/database/schema.sql).
It creates the `postgis` extension and should be used for a new database. It
is not a migration script and should not be run against an existing database
without review.

The skill vocabulary is stored in `skills` and `skill_aliases`. Apply
[`002_add_skill_alias_catalog.sql`](../pipeline/database/migrations/002_add_skill_alias_catalog.sql)
after the clean schema, or directly to an existing database, to create and seed
the extractor's catalog. Then apply
[`003_add_web_development_skills.sql`](../pipeline/database/migrations/003_add_web_development_skills.sql)
to add web development skills and aliases. Finally apply
[`004_add_enrichment_catalogs.sql`](../pipeline/database/migrations/004_add_enrichment_catalogs.sql)
for role priorities and matching terms, benefit headers and keywords, and
language/education patterns. The dashboard API also reads the tech-role filter
from `role_catalog`. Apply
[`005_add_networking_skills.sql`](../pipeline/database/migrations/005_add_networking_skills.sql)
to add networking aliases, including context-sensitive matching for ambiguous
terms. Apply
[`006_add_dotnet_cpp_skills.sql`](../pipeline/database/migrations/006_add_dotnet_cpp_skills.sql)
to add C++, C#, and .NET aliases. Apply the migrations to the smoke database as
well. Apply
[`007_expand_role_catalog.sql`](../pipeline/database/migrations/007_expand_role_catalog.sql)
for additional role aliases and
[`008_add_job_url.sql`](../pipeline/database/migrations/008_add_job_url.sql)
to retain source posting URLs.
Migration 004 is required before using the updated ETL or dashboard.
Requirement patterns use Python regular-expression syntax; matching and
requirement-status logic remain in Python. Change catalog data deliberately and
rerun the ETL to refresh stored tags.
Migration
[`009_add_headcount_sync_state.sql`](../pipeline/database/migrations/009_add_headcount_sync_state.sql)
adds filtered-update poller state. Migration
[`010_add_headcount_baseline.sql`](../pipeline/database/migrations/010_add_headcount_baseline.sql)
adds resumable-baseline state and saved pages. Skip migration 011: it adds
changes-feed columns that migration 024 removes. Apply
[`012_add_job_search_indexes.sql`](../pipeline/database/migrations/012_add_job_search_indexes.sql)
to enable `pg_trgm`, add the generated `jobs.search_vector` full-text column,
and create GIN, trigram, and `posted_at` search indexes. Apply
[`013_add_mobile_observability_skills.sql`](../pipeline/database/migrations/013_add_mobile_observability_skills.sql)
to add mobile, CI/CD, and observability skills and aliases (`Android`, `Kotlin`,
`RxJava`, `CI/CD`, `Dynatrace`, `SolarWinds`, `Elastic`, `ITIL`). Apply
[`014_expand_role_catalog_specialties.sql`](../pipeline/database/migrations/014_expand_role_catalog_specialties.sql)
to add `Full Stack Developer`, `Mobile Developer`, and
`Embedded Software Engineer` roles (priorities 25–27, shifting
`Software Engineer` and `IT Support` to 28–29) and expand `Cybersecurity` and
`Backend Developer` aliases. The skill
extractor scans both `jobs.title` and `jobs.description` against these
database-backed aliases.
[`015_add_excel_context_match.sql`](../pipeline/database/migrations/015_add_excel_context_match.sql)
adds context-aware Excel matching.
[`016_add_api_performance_indexes.sql`](../pipeline/database/migrations/016_add_api_performance_indexes.sql)
adds a primary-role index and creates `mv_tech_jobs`, a materialized view of
deduplicated tech jobs with supporting indexes. Reapplying migration 016 drops
and recreates the view; migration 023 removes it.

For fresh databases (including CI and Neon ephemeral branch verification),
[`pipeline/database/apply_schema.sh`](../pipeline/database/apply_schema.sh)
applies `schema.sql` followed by the ordered migration list. Existing
databases like Neon `production` must apply new additive migrations explicitly.

The historical [`001_align_live_schema.sql`](../pipeline/database/migrations/001_align_live_schema.sql)
is a partial migration for the older live schema, not a complete conversion to
the target schema. It clears reversed salary ranges and does not backfill salary
currencies, reprocess locations, or run enrichment. Back up the database and
test any migration on a restored copy before applying it.

[`017_align_constraints_with_schema.sql`](../pipeline/database/migrations/017_align_constraints_with_schema.sql)
brings an older database's constraints and indexes in line with `schema.sql`.
It changes no rows, stops if existing data breaks a rule, and can be rerun.
Fresh databases do not need it. Until it is applied, an older database keeps
different company, location, and role uniqueness rules.

[`018_add_read_only_api_role.sql`](../pipeline/database/migrations/018_add_read_only_api_role.sql)
creates the `cakna_api` role, which can read every table and view but change
none. It sets no password; see the [README](../README.md#configure-database-access).
Tables created later are readable too if the role that applied the migration
creates them.

[`019_recognize_more_tech_titles.sql`](../pipeline/database/migrations/019_recognize_more_tech_titles.sql)
adds role titles found by the wider Headcount search. Reclassify jobs after
applying it (`python -m enrichment.classify_roles`), or wait for the next run.

[`020_expand_skill_catalog.sql`](../pipeline/database/migrations/020_expand_skill_catalog.sql)
adds common frameworks, cloud services, data tools, and AI terms to the skill
catalog, and stops tagging the ordinary words "optimization" and "querying".
Re-extract skills after applying it (`python -m enrichment.extract_skills`).

[`021_exclude_non_tech_topic_titles.sql`](../pipeline/database/migrations/021_exclude_non_tech_topic_titles.sql)
keeps marketing, teaching, and sales titles that mention a tech topic out of the
tech roles. Reclassify jobs after applying it.

[`022_exclude_security_audit_risk_titles.sql`](../pipeline/database/migrations/022_exclude_security_audit_risk_titles.sql)
does the same for cybersecurity audit and risk management titles.

[`023_drop_unused_summaries.sql`](../pipeline/database/migrations/023_drop_unused_summaries.sql)
drops `mv_tech_jobs`, `skill_trends`, and `state_job_summary`. They were copies
that nothing read; see [analytics](analytics.md#where-the-numbers-come-from).
Deploy the matching code first: older pipeline code still writes to these
tables and fails without them. Apply it after migrations 016 and 017.

[`024_drop_unused_tables_and_columns.sql`](../pipeline/database/migrations/024_drop_unused_tables_and_columns.sql)
drops tables and columns the application never used: `job_statistics`,
`location_mapping`, `jobs.visa_sponsorship`, the website, logo, and registration
columns of `companies`, and the changes-feed columns of `headcount_sync_state`.
Apply it after migration 017, which still expects some of them.

`location_mapping` listed each raw location text beside the place it matched, for
checking matches by hand. No row was ever verified and the pipeline never read
it: `transformation/location_resolver.py` resolves each job's location and saves
it in `locations`. The original texts are still in `raw_jobs`.

## Medallion layout

### Core entity relationships

This diagram shows the main job-related tables in the clean target schema;
catalogs, operational state, geography, and aggregate tables are omitted.

```mermaid
erDiagram
    raw_jobs ||--o| jobs : produces
    companies o|--o{ jobs : posts
    locations o|--o{ jobs : locates
    jobs ||--o{ job_role_mapping : has
    job_roles ||--o{ job_role_mapping : identifies
    jobs ||--o{ job_skills : has
    skills ||--o{ job_skills : identifies
    jobs ||--o{ job_requirements : has
    jobs ||--o{ job_benefits : has
    benefits ||--o{ job_benefits : identifies
```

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

### Role catalog and mappings

`job_roles` stores role identities; `role_catalog` links to those identities
and stores rule priority, literal matching terms, and the dashboard's
`is_tech` flag. Migration 004 creates and seeds the catalog, and migration 007
adds aliases. `job_role_mapping` stores assigned roles and confidence.

Catalog changes do not automatically update existing mappings. Re-run
classification after reviewing the impact: it processes every job and can
replace existing primary mappings. See the
[role-classification guide](role-classification.md) for precedence, safe
updates, and reclassification.

Headcount operational state:

- `headcount_sync_state`: the latest successful filtered update window
- `headcount_baseline_state`: resumable baseline cursor and completion status
- `headcount_baseline_pages`: committed API response pages and review records

### Gold

No gold tables are in use. Totals and trends are
[calculated live](analytics.md#where-the-numbers-come-from); see
[why there are no gold tables](analytics.md#why-there-are-no-gold-tables).

## Geographic tables

`malaysia_geo_reference` stores state and district polygons in
EPSG:4326 MultiPolygon geometry.

`location_aliases` maps alternate names to geographic references.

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

- active, company, location, source, and `posted_at` job lookups
- `jobs.search_vector` full-text GIN index and `pg_trgm` title/company indexes
- raw-job processing status
- role, skill, benefit, and requirement lookups
- location alias and mapping geographic references
- PostGIS state/district geometry

## Setup

Start PostGIS:

```bash
docker compose up -d db
```

Create the schema on a fresh database (`schema.sql` plus the ordered migrations):

```bash
bash pipeline/database/apply_schema.sh \
  "postgresql://admin:admin123@localhost:5432/job_market"
```

Load state and district boundaries:

```bash
cd pipeline
DB_NAME=job_market venv/bin/python ingestion/load_geo_boundaries.py
```

## Hosted Neon (Lakebase Postgres)

See [`docs/neon.md`](neon.md) for the linked Neon project (`Cakna`,
Postgres 18.7 with `postgis` 3.6.4 and `pg_trgm` 1.6), `DATABASE_URL` /
`DATABASE_URL_UNPOOLED` handling, backup restore filtering, and the live
`production` branch snapshot.