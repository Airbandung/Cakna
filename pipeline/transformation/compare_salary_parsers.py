
from decimal import Decimal

from database.connection import get_db_connection
from transformation.salary_parser import parse_salary


def to_decimal(value):
    if value is None:
        return None
    return Decimal(str(value))


def compare_salary_parsers():
    conn = get_db_connection()

    try:
        cursor = conn.cursor()
        cursor.execute("SET TRANSACTION READ ONLY;")

        cursor.execute("SELECT current_database();")
        database = cursor.fetchone()[0]

        if database != "job_market":
            raise RuntimeError(
                f"Expected job_market, connected to {database}"
            )

        cursor.execute("""
            SELECT
                r.raw_job_id,
                r.raw_data ->> 'salary',
                j.salary_min,
                j.salary_max,
                j.salary_period
            FROM raw_jobs r
            JOIN jobs j ON j.raw_job_id = r.raw_job_id
            WHERE NULLIF(BTRIM(r.raw_data ->> 'salary'), '') IS NOT NULL
            ORDER BY r.raw_job_id;
        """)

        records = cursor.fetchall()

        unchanged = 0
        changed = 0
        old_invalid = 0
        new_invalid = 0
        examples = []

        for raw_job_id, text, old_min, old_max, old_period in records:

            new_min, new_max, new_period = parse_salary(text)

            old_values = (
                to_decimal(old_min),
                to_decimal(old_max),
                old_period
            )

            new_values = (
                to_decimal(new_min),
                to_decimal(new_max),
                new_period
            )

            if old_min is not None and old_max is not None:
                if old_min > old_max:
                    old_invalid += 1

            if new_min is not None and new_max is not None:
                if new_min > new_max:
                    new_invalid += 1

            if old_values == new_values:
                unchanged += 1
            else:
                changed += 1

                if len(examples) < 30:
                    examples.append((
                        raw_job_id,
                        text,
                        old_values,
                        new_values
                    ))

        print("\n======= PARSER COMPARISON =======")
        print(f"Records compared:       {len(records):,}")
        print(f"Unchanged:              {unchanged:,}")
        print(f"Changed:                {changed:,}")
        print(f"Old invalid ranges:     {old_invalid:,}")
        print(f"New invalid ranges:     {new_invalid:,}")

        print("\n======= CHANGE EXAMPLES =======")

        for raw_job_id, text, old, new in examples:
            print(f"\nRaw job ID: {raw_job_id}")
            print(f"Original:   {text}")
            print(f"Old:        {old}")
            print(f"New:        {new}")

        cursor.close()
        conn.rollback()

    finally:
        conn.close()


if __name__ == "__main__":
    compare_salary_parsers()
