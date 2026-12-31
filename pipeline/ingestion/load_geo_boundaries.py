"""Load Malaysia's state and district boundaries into the database."""

from pathlib import Path

import geopandas as gpd
from psycopg2.extensions import cursor as Cursor
from database.connection import get_db_connection
from utils.logger import get_logger

logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BOUNDARIES_DIR = PROJECT_ROOT / "data" / "geo" / "mys_admin_boundaries"
STATE_FILE = BOUNDARIES_DIR / "mys_admin1.geojson"
DISTRICT_FILE = BOUNDARIES_DIR / "mys_admin2.geojson"


def upsert_states(cursor: Cursor) -> None:
    """Add each state, or update it if it is already there."""

    gdf = gpd.read_file(STATE_FILE)

    logger.info(f"Loading {len(gdf)} states")

    for _, row in gdf.iterrows():
        cursor.execute(
            """
            INSERT INTO malaysia_geo_reference(
                name,
                type,
                parent_name,
                state,
                country,
                latitude,
                longitude,
                geometry
            )
            VALUES(
                %s,
                'STATE',
                'Malaysia',
                %s,
                'Malaysia',
                %s,
                %s,
                ST_Multi(ST_GeomFromText(%s, 4326))
            )
            ON CONFLICT (name, type, parent_name)
            DO UPDATE SET
                state = EXCLUDED.state,
                country = EXCLUDED.country,
                latitude = EXCLUDED.latitude,
                longitude = EXCLUDED.longitude,
                geometry = EXCLUDED.geometry
            """,
            (
                row.adm1_name,
                row.adm1_name,
                row.center_lat,
                row.center_lon,
                row.geometry.wkt,
            )
        )


def upsert_districts(cursor: Cursor) -> None:
    """Add each district, or update it if it is already there."""

    gdf = gpd.read_file(DISTRICT_FILE)

    logger.info(f"Loading {len(gdf)} districts")

    for _, row in gdf.iterrows():
        cursor.execute(
            """
            INSERT INTO malaysia_geo_reference(
                name,
                type,
                parent_name,
                state,
                country,
                latitude,
                longitude,
                geometry
            )
            VALUES(
                %s,
                'DISTRICT',
                %s,
                %s,
                'Malaysia',
                %s,
                %s,
                ST_Multi(ST_GeomFromText(%s, 4326))
            )
            ON CONFLICT (name, type, parent_name)
            DO UPDATE SET
                state = EXCLUDED.state,
                country = EXCLUDED.country,
                latitude = EXCLUDED.latitude,
                longitude = EXCLUDED.longitude,
                geometry = EXCLUDED.geometry
            """,
            (
                row.adm2_name,
                row.adm1_name,
                row.adm1_name,
                row.center_lat,
                row.center_lon,
                row.geometry.wkt
            )
        )


def load_geo_boundaries() -> None:
    """Load states and districts together, so a failure saves neither."""

    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                upsert_states(cursor)
                upsert_districts(cursor)
    finally:
        conn.close()

    logger.info("Geo boundaries loaded")


def main() -> None:
    load_geo_boundaries()


if __name__ == "__main__":
    main()