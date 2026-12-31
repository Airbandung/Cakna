"""Turn location text, such as 'Alma, Penang', into a known place in Malaysia."""

import re
from typing import Any, Dict, Optional, Tuple

from psycopg2.extensions import cursor as Cursor

from transformation.constant import KNOWN_LOCATIONS, STATE_ALIASES


def get_state_reference(cursor: Cursor, state_name: str) -> Optional[Tuple[int, str]]:
    """Look up a state, also accepting other names such as 'Penang'."""
    canonical_state = STATE_ALIASES.get(state_name.casefold(), state_name)

    cursor.execute(
        """
        SELECT geo_id, name
        FROM malaysia_geo_reference
        WHERE LOWER(name) = LOWER(%s)
          AND type = 'STATE'
          AND country = 'Malaysia'
        """,
        (canonical_state,)
    )
    return cursor.fetchone()


def resolve_location(cursor: Cursor, raw_location: str) -> Dict[str, Any]:
    """Try several ways to match the text, and keep the original if none work."""
    clean_location = re.sub(
        r"\s+District$",
        "",
        raw_location,
        flags=re.IGNORECASE
    )

    result: Dict[str, Any] = {
        "city": None,
        "district": None,
        "locality": raw_location,
        "state": None,
        "country": "Malaysia",
        "geo_id": None
    }

    if clean_location.lower() == "malaysia":
        result["country"] = "Malaysia"
        return result

    # For 'Malaysia (Penang)', look up the part in brackets.
    country_match = re.fullmatch(
        r"malaysia\s*\(([^()]+)\)",
        clean_location.strip(),
        flags=re.IGNORECASE,
    )
    if country_match:
        inner_result = resolve_location(cursor, country_match.group(1).strip())
        inner_result["locality"] = raw_location
        return inner_result

    # 1. Exact match against geo reference

    cursor.execute(
        """
        SELECT
            geo_id,
            name,
            type,
            parent_name,
            state
        FROM malaysia_geo_reference
        WHERE LOWER(name)=LOWER(%s)
        OR LOWER(name)=LOWER(
            regexp_replace(%s, '\\s+(District|Division)$', '', 'i')
        )
        """,
        (
            clean_location,
            clean_location
        )
    )

    row = cursor.fetchone()

    if row:
        geo_id, name, geo_type, parent, state = row

        result["geo_id"] = geo_id

        if geo_type == "STATE":
            result["state"] = name

        elif geo_type == "DISTRICT":
            result["district"] = name
            result["state"] = state

        return result

    # Try our own list of other state names and well-known places.
    state_name = STATE_ALIASES.get(clean_location.casefold())
    if state_name is None:
        normalized_raw_location = raw_location.strip().casefold()
        state_name = next(
            (
                mapped_state
                for location, mapped_state in KNOWN_LOCATIONS.items()
                if location.casefold() == normalized_raw_location
            ),
            None,
        )

    if state_name:
        row = get_state_reference(cursor, state_name)
        if row:
            result["geo_id"] = row[0]
            result["state"] = row[1]
            return result

    # 2. Check comma format
    # Example:
    # Alma, Penang

    if "," in clean_location:
        parts = [
            x.strip()
            for x in clean_location.split(",")
        ]

        place = parts[0]
        possible_state = parts[-1]
        possible_state_stripped = re.sub(
            r"\s*\([^)]*\)\s*$",
            "",
            possible_state,
        ).strip()
        possible_state = STATE_ALIASES.get(
            possible_state.casefold(),
            STATE_ALIASES.get(
                possible_state_stripped.casefold(),
                possible_state_stripped,
            ),
        )

        cursor.execute(
            """
            SELECT
                geo_id,
                name,
                type,
                state
            FROM malaysia_geo_reference
            WHERE LOWER(name)=LOWER(%s)
            AND LOWER(state)=LOWER(%s)
            """,
            (
                place,
                possible_state
            )
        )

        row = cursor.fetchone()

        if row:
            geo_id,name,geo_type,state=row

            result["geo_id"] = geo_id
            result["state"] = state
            if geo_type == "DISTRICT":
                result["district"] = name
            elif geo_type == "STATE":
                result["state"] = name
            else:
                result["city"] = name

            return result

        result["city"] = place
        state_row = get_state_reference(cursor, possible_state)
        if state_row:
            result["state"] = state_row[1]
            return result

        place_state_row = get_state_reference(cursor, place)
        if place_state_row:
            result["state"] = place_state_row[1]
            return result

        known_place_state = next(
            (
                mapped_state
                for location, mapped_state in KNOWN_LOCATIONS.items()
                if location.casefold() == place.casefold()
            ),
            None,
        )
        if known_place_state:
            known_state_row = get_state_reference(cursor, known_place_state)
            if known_state_row:
                result["geo_id"] = known_state_row[0]
                result["state"] = known_state_row[1]

        return result

    # 3. Alias lookup

    cursor.execute(
        """
        SELECT
            l.geo_id,
            g.name,
            g.type,
            g.state
        FROM location_aliases l
        JOIN malaysia_geo_reference g
        ON l.geo_id = g.geo_id
        WHERE LOWER(l.alias_name)=LOWER(%s)
        """,
        (clean_location,)
    )

    row = cursor.fetchone()

    if row:
        geo_id, name, geo_type, state = row

        result["geo_id"] = geo_id
        result["state"] = state

        if geo_type == "DISTRICT":
            result["district"] = name

        return result

    # 4. Unknown

    result["locality"] = raw_location

    return result
