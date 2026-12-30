import os

import pandas as pd
import pytest

import main


def test_second_run_is_refused_until_first_finishes(monkeypatch) -> None:
    assert os.getenv("DB_NAME") == "job_market_smoke", (
        "Set DB_NAME=job_market_smoke before running this database test."
    )

    def reached_pipeline() -> None:
        raise LookupError("pipeline body started")

    monkeypatch.setattr(main, "validate_enrichment_catalogs", reached_pipeline)
    jobs = pd.DataFrame({"job_id": []})

    with main.pipeline_lock():
        with pytest.raises(RuntimeError, match="already in progress"):
            main.run_pipeline(jobs)

    # Twice: a run that fails must also release the lock.
    for _ in range(2):
        with pytest.raises(LookupError):
            main.run_pipeline(jobs)
