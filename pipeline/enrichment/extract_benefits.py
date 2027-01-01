"""Find benefits, such as medical cover, in job descriptions."""

import argparse
import re
from typing import List, NamedTuple, Optional, Sequence, Tuple

from psycopg2.extensions import cursor as Cursor
from psycopg2.extras import execute_values

from api.query_helpers import load_tech_role_names
from api.sql import ALL_TECH_JOBS_CTE
from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

OPTICAL_BENEFIT_PATTERN = re.compile(
    r"\b(?:optical\b[^.!?]{0,45}\b"
    r"(?:benefits?|coverage|claims?|allowance|treatment|insurance|"
    r"entitlement|dental|medical)\b|"
    r"(?:benefits?|coverage|claims?|allowance|treatment|insurance|"
    r"entitlement|dental|medical)\b[^.!?]{0,45}\boptical\b)"
)


class BenefitRule(NamedTuple):
    """A benefit and the words that point to it."""
    benefit_id: int
    name: str
    keywords: List[str]


def load_benefit_catalog(cursor: Cursor) -> Tuple[List[str], List[BenefitRule]]:
    """Read the benefit headings and keywords from the database."""
    cursor.execute("SELECT header FROM benefit_headers")
    headers = [row[0].lower() for row in cursor.fetchall()]
    cursor.execute(
        """
        SELECT b.benefit_id, b.name, catalog.keywords
        FROM benefit_catalog catalog
        JOIN benefits b ON b.benefit_id = catalog.benefit_id
        ORDER BY b.name
        """
    )
    rules = [BenefitRule(*row) for row in cursor.fetchall()]
    if not headers or not rules:
        raise RuntimeError("The benefit catalog is empty; apply migration 004.")
    if any(not header.strip() for header in headers) or any(
        not rule.keywords or any(not keyword.strip() for keyword in rule.keywords)
        for rule in rules
    ):
        raise ValueError("Benefit catalog headers and keywords must not be empty.")
    return headers, rules


def extract_benefit_section(description: Optional[str], headers: Sequence[str]) -> str:
    """Return the text from the first benefits heading onwards, or nothing."""

    if not description:
        return ""

    text = description.lower()
    starts = [
        start
        for header in headers
        if (start := text.find(header)) >= 0
    ]
    if not starts:
        return ""

    return text[min(starts):]

def extract_benefits_from_text(section: str, rules: Sequence[BenefitRule]) -> List[str]:
    """Return the names of the benefits mentioned in the text."""

    found = set()

    for rule in rules:
        # 'Optical' may describe the work itself, so it needs a benefit word nearby.
        if rule.name == "Vision" and OPTICAL_BENEFIT_PATTERN.search(section):
            found.add(rule.name)
            continue

        for keyword in rule.keywords:
            keyword = keyword.lower()

            if keyword in section and (
                keyword != "vision" or re.search(r"\bvision\b", section)
            ):

                found.add(rule.name)
                break

    return list(found)

def insert_job_benefits(cursor: Cursor, links: Sequence[Tuple[int, int]]) -> None:
    """Link benefits to jobs, skipping links that already exist."""
    execute_values(
        cursor,
        """
        INSERT INTO job_benefits (job_id, benefit_id)
        VALUES %s
        ON CONFLICT (job_id, benefit_id) DO NOTHING
        """,
        links,
        page_size=1000,
    )


def extract_benefits(rebuild: bool = False, tech_only: bool = False) -> None:
    """Find and save the benefits for all jobs, or only for tech jobs."""

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                headers, rules = load_benefit_catalog(cursor)
                benefit_ids = {rule.name: rule.benefit_id for rule in rules}
                if rebuild:
                    cursor.execute("DELETE FROM job_benefits")

                if tech_only:
                    role_names = load_tech_role_names(cursor)
                    cursor.execute(
                        ALL_TECH_JOBS_CTE
                        + """
                        SELECT j.job_id, j.description
                        FROM jobs j
                        JOIN tech_jobs ON tech_jobs.job_id = j.job_id
                        """,
                        (role_names,),
                    )
                else:
                    cursor.execute("SELECT job_id, description FROM jobs")
                jobs = cursor.fetchall()
                scope_label = " (tech-only)" if tech_only else ""
                logger.info(f"Processing {len(jobs)} jobs{scope_label}")

                links: List[Tuple[int, int]] = []
                for processed, (job_id, description) in enumerate(jobs, 1):
                    section = extract_benefit_section(description, headers)
                    for benefit in extract_benefits_from_text(section, rules):
                        links.append((job_id, benefit_ids[benefit]))

                    if processed % 5000 == 0:
                        logger.info(f"Processed {processed} jobs")
                insert_job_benefits(cursor, links)
    finally:
        conn.close()

    logger.info("Benefit extraction complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract benefit tags from jobs.")
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help=(
            "Replace all existing benefit tags, including manually added tags."
        ),
    )
    parser.add_argument(
        "--tech-only",
        action="store_true",
        help="Process only recognized tech roles.",
    )
    args = parser.parse_args()
    extract_benefits(rebuild=args.rebuild, tech_only=args.tech_only)