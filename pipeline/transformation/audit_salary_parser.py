
from database.connection import get_db_connection
from transformation.salary_parser import parse_salary


def audit_salary_parser():
    conn = get_db_connection()

    try:
        cursor = conn.cursor()

        # Confirm the database before doing anything.
        cursor.execute("SELECT current_database();")
        database_name = cursor.fetchone()[0]

        print(f"Connected database: {database_name}")

        if database_name != "job_market":
            raise RuntimeError(
                f"Expected job_market, but connected to {database_name}. "
                "Audit cancelled."
            )

        # Enforce read-only mode for this transaction.
        cursor.execute("SET TRANSACTION READ ONLY;")

        cursor.execute("""
            SELECT
                raw_job_id,
                raw_data ->> 'salary'
            FROM raw_jobs;
        """)

        records = cursor.fetchall()

        total_records = len(records)
        salary_present = 0
        salary_missing = 0
        parsed = 0
        no_numeric_salary = 0
        missing_period = 0
        single_amount = 0
        salary_ranges = 0
        parser_errors = 0

        for raw_job_id, salary_text in records:

            if not salary_text or not salary_text.strip():
                salary_missing += 1
                continue

            salary_present += 1

            try:
                salary_min, salary_max, salary_period = parse_salary(
                    salary_text
                )

                if salary_min is None and salary_max is None:
                    no_numeric_salary += 1
                    continue

                parsed += 1

                if salary_period is None:
                    missing_period += 1

                if salary_min == salary_max:
                    single_amount += 1
                else:
                    salary_ranges += 1

            except Exception as error:
                parser_errors += 1
                print(
                    f"Parser error for raw_job_id={raw_job_id}: {error}"
                )

        print("\n========== SALARY AUDIT ==========")
        print(f"Total raw records:       {total_records:,}")
        print(f"Salary present:          {salary_present:,}")
        print(f"Salary missing:          {salary_missing:,}")
        print(f"Successfully parsed:     {parsed:,}")
        print(f"No numerical salary:     {no_numeric_salary:,}")
        print(f"Missing pay period:      {missing_period:,}")
        print(f"Single amount:           {single_amount:,}")
        print(f"Salary ranges:           {salary_ranges:,}")
        print(f"Parser errors:           {parser_errors:,}")
        print("==================================")

        cursor.close()
        conn.rollback()

    finally:
        conn.close()


if __name__ == "__main__":
    audit_salary_parser()
