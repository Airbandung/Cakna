# Analytics

## State heatmap data

`pipeline.analytics.state_geojson.build_state_job_geojson()` returns a GeoJSON
`FeatureCollection` for the Malaysian state and federal-territory boundaries.
Each feature includes the canonical state name and `total_jobs`; states without
jobs have a count of zero. The collection also includes `unlocated_job_count`
for jobs that cannot be matched to a state boundary.

Load the boundaries and run the ETL/state-summary step before requesting the
collection so its counts are current.

To export the collection to `data/processed/malaysia_job_heatmap.geojson`, run
this from the `pipeline` directory:

```bash
DB_NAME=job_market_smoke venv/bin/python -m analytics.state_geojson
```

Pass `--output path/to/file.geojson` to choose another output path. The default
generated file is ignored by Git.

The Streamlit dashboard uses this export for state boundaries. Its displayed
state counts and skill rankings are queried from the selected database and
restricted to listings whose titles match a recognized technology role.
Description-only keyword matches are not treated as proof that a listing is a
tech job.