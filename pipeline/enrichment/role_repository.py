"""Read role rules from the database and save each job's role."""

from typing import List, Optional, Sequence, Tuple

from psycopg2.extensions import cursor as Cursor
from psycopg2.extras import execute_values

from enrichment.role_classifier import RoleRule, _compile_keywords

RoleMapping = Tuple[int, int, str, float]
JobToClassify = Tuple[int, Optional[str], Optional[str]]


def load_role_catalog(cursor: Cursor) -> List[RoleRule]:
    """Read the role rules, most important first."""
    cursor.execute(
        """
        SELECT roles.role_id, roles.name, catalog.includes,
               catalog.excludes, catalog.contexts
        FROM role_catalog catalog
        JOIN job_roles roles ON roles.role_id = catalog.role_id
        ORDER BY catalog.priority
        """
    )
    rules = [
        RoleRule(
            role_id, name, _compile_keywords(includes),
            _compile_keywords(excludes), _compile_keywords(contexts),
        )
        for role_id, name, includes, excludes, contexts in cursor.fetchall()
    ]
    if not rules:
        raise RuntimeError("The role catalog is empty; apply migration 004.")
    return rules


def delete_catalog_primary_mappings(cursor: Cursor, role_names: Sequence[str]) -> None:
    """Remove old main roles so they can be worked out again."""
    cursor.execute(
        """
        DELETE FROM job_role_mapping mapping
        USING job_roles roles
        WHERE mapping.role_id = roles.role_id
          AND mapping.role_type = 'primary'
          AND roles.name = ANY(%s)
        """,
        (list(role_names),),
    )


def load_jobs_to_classify(cursor: Cursor) -> List[JobToClassify]:
    """Read the ID, title and description of every job."""
    cursor.execute(
        "SELECT job_id, title, description FROM jobs ORDER BY job_id"
    )
    return cursor.fetchall()


def insert_primary_mappings(cursor: Cursor, mappings: Sequence[RoleMapping]) -> None:
    """Save each job's main role, replacing any existing one."""
    execute_values(
        cursor,
        """
        INSERT INTO job_role_mapping
            (job_id, role_id, role_type, confidence)
        VALUES %s
        ON CONFLICT (job_id) WHERE role_type = 'primary'
        DO UPDATE SET
            role_id = EXCLUDED.role_id,
            confidence = EXCLUDED.confidence
        """,
        mappings,
        page_size=1000,
    )
