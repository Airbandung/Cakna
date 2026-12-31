import json

from ingestion.sources.headcount_source import extract_headcount_jobs


def main():
    jobs = extract_headcount_jobs(limit=10)
    print(f"Successfully retrieved {len(jobs)} jobs.\n")

    for index, job in enumerate(jobs["headcount_payload"], start=1):
        print(f"\n--- Job {index} ---")
        print(json.dumps(job, indent=4, ensure_ascii=False))


if __name__ == "__main__":
    main()
