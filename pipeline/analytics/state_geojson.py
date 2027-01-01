"""Save the shapes of Malaysia's states to a file for the dashboard map."""

import argparse
import json
from pathlib import Path
from typing import Any, Dict

from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_PATH = (
    PROJECT_ROOT / "data" / "processed" / "malaysia_job_heatmap.geojson"
)


def build_state_job_geojson() -> Dict[str, Any]:
    """Read every state's name and shape from the database."""
    conn = get_db_connection()

    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    state_geo.name,
                    ST_AsGeoJSON(state_geo.geometry)
                FROM malaysia_geo_reference state_geo
                WHERE state_geo.type = 'STATE'
                  AND state_geo.country = 'Malaysia'
                ORDER BY state_geo.name
                """
            )
            rows = cursor.fetchall()
    finally:
        conn.close()

    if not rows:
        raise RuntimeError("No state boundaries found in the database.")

    features = []
    for state, geometry_json in rows:
        if geometry_json is None:
            raise RuntimeError(f"State boundary is missing geometry: {state}")

        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(geometry_json),
                "properties": {"state": state},
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
    }


def export_state_job_geojson(output_path: Path = DEFAULT_OUTPUT_PATH) -> Path:
    """Write the state shapes to a file and return its path."""
    feature_collection = build_state_job_geojson()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(feature_collection, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export state boundaries as GeoJSON."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Output path (default: {DEFAULT_OUTPUT_PATH})",
    )
    args = parser.parse_args()

    output_path = export_state_job_geojson(args.output)
    logger.info(f"Exported state heatmap GeoJSON to {output_path}")


if __name__ == "__main__":
    main()
