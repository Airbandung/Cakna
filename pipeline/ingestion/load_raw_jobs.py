import json
import pandas as pd
import math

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

def load_raw_jobs(df: pd.DataFrame):
    missing_columns = sorted(REQUIRED_COLUMNS.difference(df.columns))
    if missing_columns:
        raise ValueError(
            "Input CSV is missing required columns: "
            + ", ".join(missing_columns)
        )

    records_by_id = {}

    for _, row in df.iterrows():
        data = row.to_dict()
        
        #convert NaN values to None
        data = {
            key: (None if (isinstance(value, float) and math.isnan(value)) else value)
            for key, value in data.items()
        }
        
        external_id = str(int(row["job_id"]))
        if external_id in records_by_id and records_by_id[external_id] != data:
            raise ValueError(f"Conflicting input records for job ID {external_id}")
        records_by_id[external_id] = data

    records = [
        (SOURCE_NAME, external_id, json.dumps(data))
        for external_id, data in records_by_id.items()
    ]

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