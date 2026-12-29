# Location Normalization

## Boundary loading

`pipeline/ingestion/load_geo_boundaries.py` reads:

- `data/geo/mys_admin_boundaries/mys_admin1.geojson` for states
- `data/geo/mys_admin_boundaries/mys_admin2.geojson` for districts

The loader stores each feature in `malaysia_geo_reference` as a
PostGIS `MultiPolygon` in EPSG:4326.

## Resolution flow

`transformation/location_resolver.py` resolves source location strings in this
order:

1. Exact match against a state or district name
2. Known state aliases and a location-to-state constant map
3. Comma-separated `place, state` parsing
4. `location_aliases` table lookup
5. Unresolved text retained as locality

The result separates:

- `city`
- `district`
- `locality`
- `state`
- `country`
- `geo_id`

The normalized location row is created with a nulls-distinct natural key.
Unknown or unusable source locations are stored on the job with a null
location reference.

## State aliases

Canonical state names are handled through `transformation/constant.py`.
The resolver also strips common trailing words such as `District` or
`Division` before exact reference matching.

## Maintenance considerations

- Add reusable aliases to `location_aliases` or `location_mapping`.
- Unambiguous neighborhood/town aliases (including Kuala Lumpur, Perlis, and
  Perak entries) live in `KNOWN_LOCATIONS` in `transformation/constant.py`.
  Ambiguous locations that straddle state borders (such as `Ampang`) are
  intentionally left unmapped rather than guessed.
- After updating resolver rules or aliases, re-run resolution / transformation
  on existing databases so previously stored unlocated rows pick up the fix.
- Reload boundaries after updating source GeoJSON.
- Unknown comma-formatted locations still need manual or table-backed review.
- State summary and dashboard matching compare state names case-insensitively.