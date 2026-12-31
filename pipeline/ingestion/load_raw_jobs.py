"""Save jobs exactly as received, before any cleaning."""

import json
import pandas as pd
import math
import numbers
import re
from typing import Any

from psycopg2.extras import execute_values
from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

SOURCE_NAME = "jobstreet_kaggle"
REQUIRED_COLUMNS = {
    "job_id",
    "company",
    "job_title",
}

def strip_unstorable(value: Any) -> Any:
    """Drop characters Postgres JSONB rejects: NUL and halves of broken emoji."""
    if isinstance(value, str):
        return re.sub("[\x00\ud800-\udfff]", "", value)
    if isinstance(value, dict):
        return {strip_unstorable(key): strip_unstorable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [strip_unstorable(item) for item in value]
    return value


def load_raw_jobs(df: pd.DataFrame, source: str = SOURCE_NAME) -> None:
    """Save each job once. New or changed jobs are marked as waiting to be cleaned."""
    if not source or not source.strip():
        raise ValueError("Source must not be empty")

    missing_columns = sorted(REQUIRED_COLUMNS.difference(df.columns))
    if missing_columns:
        raise ValueError(
            "Input CSV is missing required columns: "
            + ", ".join(missing_columns)
        )

    records_by_id = {}

    for _, row in df.iterrows():
        data = strip_unstorable(row.to_dict())
        
        #convert NaN values to None
        data = {
            key: (None if (isinstance(value, float) and math.isnan(value)) else value)
            for key, value in data.items()
        }
        
        external_id = normalize_external_job_id(row["job_id"])
        if external_id in records_by_id and records_by_id[external_id] != data:
            raise ValueError(f"Conflicting input records for job ID {external_id}")
        records_by_id[external_id] = data

    records = [
        (source, external_id, json.dumps(data))
        for external_id, data in records_by_id.items()
    ]
    if not records:
        logger.info("No raw job records to load.")
        return

    sql = """
        INSERT INTO raw_jobs
        (
            source,
            external_job_id,
            raw_data
        )
        VALUES %s

        ON CONFLICT (source, external_job_id)
        DO UPDATE SET
            raw_data = EXCLUDED.raw_data,
            scraped_at = CURRENT_TIMESTAMP,
            processing_status = 'pending',
            processed_at = NULL,
            error_message = NULL
        WHERE raw_jobs.raw_data IS DISTINCT FROM EXCLUDED.raw_data;
    """

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                execute_values(cursor, sql, records)
    finally:
        conn.close()

    logger.info(f"Processed {len(records)} unique raw job records.")


def normalize_external_job_id(job_id: Any) -> str:
    """Turn a job ID into text, so 123, 123.0 and ' 123 ' all match."""
    if pd.isna(job_id):
        raise ValueError("Input CSV contains an empty job_id")
    if isinstance(job_id, numbers.Real) and float(job_id).is_integer():
        return str(int(job_id))
    external_id = str(job_id).strip()
    if not external_id:
        raise ValueError("Input CSV contains an empty job_id")
    return external_id