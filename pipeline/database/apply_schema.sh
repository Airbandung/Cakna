#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Set up a new database. Files run in this order, and the first error stops it.
SQL_FILES=(
  "${SCRIPT_DIR}/schema.sql"
  "${SCRIPT_DIR}/migrations/002_add_skill_alias_catalog.sql"
  "${SCRIPT_DIR}/migrations/003_add_web_development_skills.sql"
  "${SCRIPT_DIR}/migrations/004_add_enrichment_catalogs.sql"
  "${SCRIPT_DIR}/migrations/005_add_networking_skills.sql"
  "${SCRIPT_DIR}/migrations/006_add_dotnet_cpp_skills.sql"
  "${SCRIPT_DIR}/migrations/007_expand_role_catalog.sql"
  "${SCRIPT_DIR}/migrations/008_add_job_url.sql"
  "${SCRIPT_DIR}/migrations/009_add_headcount_sync_state.sql"
  "${SCRIPT_DIR}/migrations/010_add_headcount_baseline.sql"
  "${SCRIPT_DIR}/migrations/012_add_job_search_indexes.sql"
  "${SCRIPT_DIR}/migrations/013_add_mobile_observability_skills.sql"
  "${SCRIPT_DIR}/migrations/014_expand_role_catalog_specialties.sql"
  "${SCRIPT_DIR}/migrations/015_add_excel_context_match.sql"
  "${SCRIPT_DIR}/migrations/016_add_api_performance_indexes.sql"
  "${SCRIPT_DIR}/migrations/018_add_read_only_api_role.sql"
  "${SCRIPT_DIR}/migrations/019_recognize_more_tech_titles.sql"
  "${SCRIPT_DIR}/migrations/020_expand_skill_catalog.sql"
  "${SCRIPT_DIR}/migrations/021_exclude_non_tech_topic_titles.sql"
  "${SCRIPT_DIR}/migrations/022_exclude_security_audit_risk_titles.sql"
  "${SCRIPT_DIR}/migrations/023_drop_unused_summaries.sql"
  "${SCRIPT_DIR}/migrations/024_drop_unused_tables_and_columns.sql"
)

for file in "${SQL_FILES[@]}"; do
  psql -v ON_ERROR_STOP=1 "$@" -f "${file}"
done
