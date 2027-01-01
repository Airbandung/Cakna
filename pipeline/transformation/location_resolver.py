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


def _state_of_known_place(place: str) -> Optional[str]:
    """Return the state of a well-known place from our own list."""
    return next(
        (
            state
            for location, state in KNOWN_LOCATIONS.items()
            if location.casefold() == place.casefold()
        ),
        None,
    )


def _match_exact_name(cursor: Cursor, location: str) -> Optional[Dict[str, Any]]:
    """Match a state or district by its official name."""
    cursor.execute(
        """
        SELECT geo_id, name, type, parent_name, state
        FROM malaysia_geo_reference
        WHERE LOWER(name)=LOWER(%s)
        OR LOWER(name)=LOWER(
            regexp_replace(%s, '\\s+(District|Division)$', '', 'i')
        )
        """,
        (location, location),
    )
    row = cursor.fetchone()
    if not row:
        return None

    geo_id, name, geo_type, _parent, state = row
    if geo_type == "STATE":
        return {"geo_id": geo_id, "state": name}
    if geo_type == "DISTRICT":
        return {"geo_id": geo_id, "district": name, "state": state}
    return {"geo_id": geo_id}


def _match_our_lists(
    cursor: Cursor,
    location: str,
    raw_location: str,
) -> Optional[Dict[str, Any]]:
    """Match other state names, such as 'Penang', and well-known places."""
    state_name = STATE_ALIASES.get(location.casefold())
    if state_name is None:
        state_name = _state_of_known_place(raw_location.strip())
    row = get_state_reference(cursor, state_name) if state_name else None
    return {"geo_id": row[0], "state": row[1]} if row else None


def _official_state_name(state: str) -> str:
    """Drop a note in brackets and replace other state names with the official one."""
    without_note = re.sub(r"\s*\([^)]*\)\s*$", "", state).strip()
    return STATE_ALIASES.get(
        state.casefold(),
        STATE_ALIASES.get(without_note.casefold(), without_note),
    )


def _match_place_and_state(cursor: Cursor, location: str) -> Dict[str, Any]:
    """Match text such as 'Alma, Penang'. The place is kept even if unknown."""
    parts = [part.strip() for part in location.split(",")]
    place = parts[0]
    state_name = _official_state_name(parts[-1])

    cursor.execute(
        """
        SELECT geo_id, name, type, state
        FROM malaysia_geo_reference
        WHERE LOWER(name)=LOWER(%s)
        AND LOWER(state)=LOWER(%s)
        """,
        (place, state_name),
    )
    row = cursor.fetchone()
    if row:
        geo_id, name, geo_type, state = row
        if geo_type == "DISTRICT":
            return {"geo_id": geo_id, "district": name, "state": state}
        if geo_type == "STATE":
            return {"geo_id": geo_id, "state": name}
        return {"geo_id": geo_id, "city": name, "state": state}

    # The place is unknown, so look for the state in either part.
    for name in (state_name, place):
        state_row = get_state_reference(cursor, name)
        if state_row:
            return {"city": place, "state": state_row[1]}

    known_state = _state_of_known_place(place)
    state_row = get_state_reference(cursor, known_state) if known_state else None
    if state_row:
        return {"city": place, "geo_id": state_row[0], "state": state_row[1]}
    return {"city": place}


def _match_saved_alias(cursor: Cursor, location: str) -> Optional[Dict[str, Any]]:
    """Match other place names saved in the database."""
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
        (location,),
    )
    row = cursor.fetchone()
    if not row:
        return None

    geo_id, name, geo_type, state = row
    found = {"geo_id": geo_id, "state": state}
    if geo_type == "DISTRICT":
        found["district"] = name
    return found


def resolve_location(cursor: Cursor, raw_location: str) -> Dict[str, Any]:
    """Try several ways to match the text, and keep the original if none work."""
    location = re.sub(r"\s+District$", "", raw_location, flags=re.IGNORECASE)
    result: Dict[str, Any] = {
        "city": None,
        "district": None,
        "locality": raw_location,
        "state": None,
        "country": "Malaysia",
        "geo_id": None,
    }
    if location.lower() == "malaysia":
        return result

    # For 'Malaysia (Penang)', look up the part in brackets.
    in_brackets = re.fullmatch(
        r"malaysia\s*\(([^()]+)\)", location.strip(), flags=re.IGNORECASE
    )
    if in_brackets:
        inner_result = resolve_location(cursor, in_brackets.group(1).strip())
        return {**inner_result, "locality": raw_location}

    found = _match_exact_name(cursor, location) or _match_our_lists(
        cursor, location, raw_location
    )
    if not found:
        if "," in location:
            found = _match_place_and_state(cursor, location)
        else:
            found = _match_saved_alias(cursor, location)
    return {**result, **(found or {})}
