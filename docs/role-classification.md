# Role classification

The pipeline assigns at most one primary role to a job. It loads ordered rules
from `role_catalog`, matches job titles, and uses descriptions for certain
ambiguous titles. Classification runs over all jobs during a normal ETL run.

## Rules and precedence

Each catalog row refers to a `job_roles` row and contains a unique `priority`,
`includes`, `excludes`, `contexts`, and `is_tech`. Lower priority numbers come
first. `is_tech` controls the dashboard's tech-role filter; it does not
determine whether the classifier assigns the role.

Catalog keywords are literal, case-insensitive terms with word boundaries;
they are not regular expressions. In the general rule loop, the first rule
with a title include, a title context when required, and no title exclusion
wins.

Before that loop, these special cases take precedence:

- If a title matches a QA Engineer include, software-testing context in the
  title or description assigns QA Engineer. If the description is `None`, the
  title match alone assigns QA Engineer; a supplied description without
  software context leaves it unclassified. This branch returns before the
  general rule loop, including its exclusions and contexts.
- A `QA/QC` title with one of the explicit technical title terms can match QA
  Engineer when that role exists in the catalog.
- A technician title can match IT Support when that role exists and the
  description contains at least two distinct configured IT signals.

Description terms alone cannot classify an unrelated title. The authoritative
special-case terms and their precedence live in
[`role_classifier.py`](../pipeline/enrichment/role_classifier.py).
Matches currently receive confidence `1.0`; unmatched jobs return no role and
confidence `0.0`. These values are not calibrated probabilities.

## Catalog changes

For repeatable shared changes, add a new ordered migration rather than editing
an already-applied migration. Migration 004 defines and seeds the catalog;
migration 007 adds role aliases. Test catalog changes against a separate smoke
database, review the impact, and back up the target before applying them.

For example, after checking the role and existing aliases, a migration could
add an alias without duplicating it:

```sql
UPDATE role_catalog AS catalog
SET includes = array_append(catalog.includes, 'example developer')
FROM job_roles AS roles
WHERE catalog.role_id = roles.role_id
  AND roles.name = 'Software Engineer'
  AND NOT ('example developer' = ANY(catalog.includes));
```

Check the affected row count. Changing the catalog does not update existing
mappings until classification runs again. For a database-backed catalog test,
see [`test_enrichment_catalogs.py`](../pipeline/tests/test_enrichment_catalogs.py).

## Reclassifying and testing

From `pipeline/`, with the intended database configured explicitly:

```bash
DB_NAME=job_market_smoke venv/bin/python -m enrichment.classify_roles
```

The command runs across **all** jobs, not just recent imports. In one
transaction, it deletes primary mappings for roles currently in the catalog,
then inserts or updates primary mappings for matches. A match can replace an
existing primary mapping, including one made manually. An unmatched primary
mapping whose role is not in the catalog is not deleted. Back up the target
database and review the impact before running it there.

Run database-free role tests from the repository root with `make test-roles`.
Run the integration suite against a prepared `job_market_smoke` database with
`DB_NAME=job_market_smoke make test`. See the
[database guide](database-design.md) for schema and migrations.
