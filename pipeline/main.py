import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import pandas as pd

from ingestion.sources.kaggle_source import extract_jobstreet_jobs
from ingestion.sources.headcount_source import (
    HeadcountIncompleteExtraction,
    SOURCE_NAME as HEADCOUNT_SOURCE_NAME,
    extract_headcount_jobs,
)
from ingestion.load_raw_jobs import load_raw_jobs, normalize_external_job_id
from database.connection import get_db_connection
from utils.logger import get_logger
from transformation.transform_jobs import mark_raw_jobs_pending, transform_jobs
from analytics.state_summary import generate_state_summary
from enrichment.aggregate_skill_trends import generate_skill_trends
from enrichment.extract_benefits import extract_benefits, load_benefit_catalog
from enrichment.classify_roles import classify_jobs, load_role_catalog
from enrichment.extract_requirements import (
    extract_job_requirements,
    load_requirement_patterns,
)
from enrichment.extract_skills import extract_skills, load_skill_aliases

logger = get_logger(__name__)


def positive_int(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "limit must be a positive integer"
        ) from exc

    if limit < 1:
        raise argparse.ArgumentTypeError("limit must be greater than zero")

    return limit


def validate_enrichment_catalogs() -> None:
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT to_regclass('public.skill_aliases'),
                       to_regclass('public.role_catalog'),
                       to_regclass('public.benefit_catalog'),
                       to_regclass('public.benefit_headers'),
                       to_regclass('public.requirement_patterns')
                """
            )
            result = cursor.fetchone()
            if result is None or any(table is None for table in result):
                raise RuntimeError(
                    "Enrichment catalogs are missing. Apply database "
                    "migrations 002, 003 and 004 before running the pipeline."
                )
            load_role_catalog(cursor)
            load_skill_aliases(cursor)
            load_requirement_patterns(cursor)
            load_benefit_catalog(cursor)
    finally:
        conn.close()


def refresh_tech_jobs_view() -> None:
    """Refresh mv_tech_jobs when migration 016 has been applied."""
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT to_regclass('public.mv_tech_jobs') IS NOT NULL")
                row = cursor.fetchone()
                if row and row[0]:
                    cursor.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY public.mv_tech_jobs")
                    logger.info("Refreshed materialized view mv_tech_jobs")
    finally:
        conn.close()


@contextmanager
def pipeline_lock():
    """Allow one pipeline run per database; Postgres frees the lock on disconnect."""
    conn = get_db_connection()
    try:
        # Autocommit, so the lock connection holds no transaction open during the run.
        conn.autocommit = True
        with conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(hashtext('run_pipeline'))")
            if not cursor.fetchone()[0]:
                raise RuntimeError("Another pipeline run is already in progress.")
        yield
    finally:
        conn.close()


@pipeline_lock()
def run_pipeline(
    df: pd.DataFrame,
    reprocess: bool = False,
    source: str = "jobstreet_kaggle",
    tech_only: bool = False,
) -> None:
    logger.info(f"Processing {len(df)} job records")

    validate_enrichment_catalogs()
    load_raw_jobs(df, source=source)
    logger.info("Raw loading complete")

    external_job_ids = [
        normalize_external_job_id(job_id) for job_id in df["job_id"]
    ]
    if reprocess:
        mark_raw_jobs_pending(external_job_ids, source=source)
    transform_jobs(external_job_ids if reprocess else None, source=source)
    classify_jobs()
    refresh_tech_jobs_view()
    extract_skills(tech_only=tech_only)
    extract_job_requirements(tech_only=tech_only)
    extract_benefits(tech_only=tech_only)
    generate_skill_trends()
    generate_state_summary()

    logger.info("ETL finished")


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Run the Malaysia jobs ETL pipeline.")

    parser.add_argument(
        "--input-csv",
        type=Path,
        help="Load jobs from a CSV instead of the Headcount API.",
    )
    parser.add_argument(
        "--limit",
        type=positive_int,
        help="Process only the first N rows from the selected input.",
    )
    parser.add_argument(
        "--max-api-records",
        type=positive_int,
        help="Maximum Headcount API records requested for a baseline run.",
    )
    parser.add_argument(
        "--reprocess",
        action="store_true",
        help="Re-transform jobs in this input, updating existing normalized jobs.",
    )
    parser.add_argument(
        "--tech-only",
        action="store_true",
        help="Run skill, requirement, and benefit enrichment only on recognized tech roles.",
    )
    parser.add_argument(
        "--source",
        choices=("jobstreet_kaggle", HEADCOUNT_SOURCE_NAME),
        help=(
            "Job source to use, or the source label for --input-csv. Defaults to "
            f"{HEADCOUNT_SOURCE_NAME}, or jobstreet_kaggle for a CSV."
        ),
    )
    args = parser.parse_args(argv)
    if args.source is None:
        # Headcount jobs are shown publicly, so a CSV must ask for that label.
        args.source = "jobstreet_kaggle" if args.input_csv else HEADCOUNT_SOURCE_NAME
    if args.max_api_records is not None:
        if args.source != HEADCOUNT_SOURCE_NAME or args.input_csv:
            parser.error("--max-api-records requires the Headcount API source")
        if args.limit is not None:
            parser.error("--max-api-records cannot be combined with --limit")

    logger.info("Starting ETL...")

    try:
        if args.input_csv:
            df = pd.read_csv(args.input_csv, nrows=args.limit)
        elif args.source == HEADCOUNT_SOURCE_NAME:
            if args.max_api_records is not None:
                logger.info(
                    "Headcount baseline started at %s",
                    datetime.now(timezone.utc).isoformat(),
                )
                try:
                    df = extract_headcount_jobs(max_api_records=args.max_api_records)
                except HeadcountIncompleteExtraction as exc:
                    if not exc.jobs.empty:
                        logger.warning(
                            "Processing %s fetched jobs from an incomplete baseline.",
                            len(exc.jobs),
                        )
                        run_pipeline(
                            exc.jobs,
                            reprocess=args.reprocess,
                            source=args.source,
                            tech_only=args.tech_only,
                        )
                    raise
            else:
                df = extract_headcount_jobs(limit=args.limit)
        else:
            df = extract_jobstreet_jobs(limit=args.limit)
        run_pipeline(
            df,
            reprocess=args.reprocess,
            source=args.source,
            tech_only=args.tech_only,
        )
    except Exception as e:
        logger.error(f"ETL failed: {e}")
        raise

if __name__ == "__main__":
    main()