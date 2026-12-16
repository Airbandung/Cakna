import argparse
import re

from database.connection import get_db_connection
from utils.logger import get_logger
from enrichment.constant import BENEFIT_MAPPING
from enrichment.constant import BENEFIT_HEADERS

logger = get_logger(__name__)

BENEFIT_HEADERS = sorted(
    BENEFIT_HEADERS,
    key=len,
    reverse=True
)

OPTICAL_BENEFIT_PATTERN = re.compile(
    r"\b(?:optical\b[^.!?]{0,45}\b"
    r"(?:benefits?|coverage|claims?|allowance|treatment|insurance|"
    r"entitlement|dental|medical)\b|"
    r"(?:benefits?|coverage|claims?|allowance|treatment|insurance|"
    r"entitlement|dental|medical)\b[^.!?]{0,45}\boptical\b)"
)


def extract_benefit_section(description):

    if not description:
        return ""

    text = description.lower()
    starts = [
        start
        for header in BENEFIT_HEADERS
        if (start := text.find(header)) >= 0
    ]
    if not starts:
        return ""

    return text[min(starts):]

def extract_benefits_from_text(section):

    found = set()

    for benefit, info in BENEFIT_MAPPING.items():
        if benefit == "Vision" and OPTICAL_BENEFIT_PATTERN.search(section):
            found.add(benefit)
            continue

        for keyword in info["keywords"]:

            if keyword in section and (
                keyword != "vision" or re.search(r"\bvision\b", section)
            ):

                found.add(benefit)
                break

    return list(found)

def get_or_create_benefit(cursor, name):

    category = BENEFIT_MAPPING[name]["category"]

    cursor.execute(
        """
        INSERT INTO benefits(
            name,
            category
        )
        VALUES(%s,%s)

        ON CONFLICT(name)
        DO UPDATE SET
            category = EXCLUDED.category

        RETURNING benefit_id
        """,
        (
            name,
            category
        )
    )

    return cursor.fetchone()[0]


def insert_job_benefit(
    cursor,
    job_id,
    benefit_id
):

    cursor.execute(
        """
        INSERT INTO job_benefits(
            job_id,
            benefit_id
        )

        VALUES(%s,%s)

        ON CONFLICT(job_id, benefit_id)
        DO NOTHING
        """,
        (
            job_id,
            benefit_id
        )
    )

def extract_benefits(rebuild=False):

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                if rebuild:
                    cursor.execute("DELETE FROM job_benefits")

                cursor.execute("SELECT job_id, description FROM jobs")
                jobs = cursor.fetchall()
                logger.info(f"Processing {len(jobs)} jobs")

                for processed, (job_id, description) in enumerate(jobs, 1):
                    section = extract_benefit_section(description)
                    for benefit in extract_benefits_from_text(section):
                        benefit_id = get_or_create_benefit(cursor, benefit)
                        insert_job_benefit(cursor, job_id, benefit_id)

                    if processed % 5000 == 0:
                        logger.info(f"Processed {processed} jobs")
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
    args = parser.parse_args()
    extract_benefits(rebuild=args.rebuild)