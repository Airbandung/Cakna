import argparse
from pathlib import Path
from typing import List, Optional

import pandas as pd

from ingestion.sources.kaggle_source import extract_jobstreet_jobs
from ingestion.load_raw_jobs import load_raw_jobs
from utils.logger import get_logger
from transformation.transform_jobs import mark_raw_jobs_pending, transform_jobs
from analytics.state_summary import generate_state_summary
from enrichment.extract_benefits import extract_benefits
from enrichment.classify_roles import classify_jobs
from enrichment.extract_requirements import extract_job_requirements
from enrichment.extract_skills import extract_skills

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


def run_pipeline(df: pd.DataFrame, reprocess: bool = False) -> None:
    logger.info(f"Processing {len(df)} job records")

    load_raw_jobs(df)
    logger.info("Raw loading complete")

    external_job_ids = [str(int(job_id)) for job_id in df["job_id"]]
    if reprocess:
        mark_raw_jobs_pending(external_job_ids)
    transform_jobs(external_job_ids if reprocess else None)
    classify_jobs()
    extract_skills()
    extract_job_requirements()
    extract_benefits()
    generate_state_summary()

    logger.info("ETL finished")


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Run the Malaysia jobs ETL pipeline.")

    parser.add_argument(
        "--input-csv",
        type=Path,
        help="Load jobs from a CSV instead of downloading the Kaggle dataset.",
    )
    parser.add_argument(
        "--limit",
        type=positive_int,
        help="Process only the first N rows from the selected input.",
    )
    parser.add_argument(
        "--reprocess",
        action="store_true",
        help="Re-transform jobs in this input, updating existing normalized jobs.",
    )
    args = parser.parse_args(argv)

    logger.info("Starting ETL...")

    try:
        if args.input_csv:
            df = pd.read_csv(args.input_csv, nrows=args.limit)
        else:
            df = extract_jobstreet_jobs(limit=args.limit)
        run_pipeline(df, reprocess=args.reprocess)
    except Exception as e:
        logger.error(f"ETL failed: {e}")
        raise

if __name__ == "__main__":
    main()