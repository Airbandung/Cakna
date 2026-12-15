from decimal import Decimal

import dashboard.app as dashboard_app
from dashboard.app import (
    _extract_experience_tag,
    _format_job_description,
    _format_salary,
    _normalize_employment_types,
    build_state_map,
    load_state_job_listings,
    state_from_map_click,
)


def test_build_state_map_allows_panning_and_enables_hover_highlight() -> None:
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[100, 4], [101, 4], [101, 5], [100, 5], [100, 4]]
                    ],
                },
                "properties": {"state": "Test State", "total_jobs": 7},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[102, 4], [103, 4], [103, 5], [102, 5], [102, 4]]
                    ],
                },
                "properties": {"state": "Other State", "total_jobs": 3},
            },
        ],
    }

    figure = build_state_map(data, {"Test State": 7, "Other State": 3})
    geojson_layer = next(
        child
        for child in figure._children.values()
        if child.__class__.__name__ == "GeoJson"
    )
    test_state_style = geojson_layer.style_function(
        {"properties": {"state": "Test State", "tech_jobs": 7}}
    )
    other_state_style = geojson_layer.style_function(
        {"properties": {"state": "Other State", "tech_jobs": 3}}
    )
    hover_style = geojson_layer.highlight_function(
        {"properties": {"state": "Test State", "tech_jobs": 7}}
    )

    assert figure.options["dragging"] is True
    assert figure.options["scrollWheelZoom"] is False
    assert figure.options["doubleClickZoom"] is False
    assert figure.options["zoom_snap"] == 0.25
    assert test_state_style["color"] == other_state_style["color"] == "#9ca3af"
    assert hover_style["color"] != test_state_style["color"]
    assert hover_style["fillColor"] != test_state_style["fillColor"]
    assert geojson_layer.highlight_function is not None
    assert "Tech jobs" in figure.get_root().render()
    assert "Recognized tech jobs" in figure.get_root().render()


def test_format_job_description_only_bullets_source_list_items() -> None:
    formatted = _format_job_description(
        "<p>Role summary.</p>"
        "<p>Responsibilities: Build APIs and review code.</p>"
        "<ul><li>Write tests</li></ul>"
        "<p>Additional context follows the list.</p>"
        "<p>Requirements:<br>At least 3 years of experience required.</p>"
    )

    assert "Role summary.\n\n**Responsibilities**" in formatted
    assert "\n\n**Requirements**\n" in formatted
    assert "**Responsibilities**" in formatted
    assert "Build APIs and review code." in formatted
    assert "- Build APIs and review code." not in formatted
    assert "- Write tests" in formatted
    assert "Additional context follows the list." in formatted
    assert "- Additional context follows the list." not in formatted
    assert "**Requirements**" in formatted
    assert "At least 3 years of experience required." in formatted
    assert "- At least 3 years of experience required." not in formatted


def test_format_job_description_replaces_unspaced_source_bullets() -> None:
    formatted = _format_job_description(
        "ROLES & RESPONSIBILITIES\n"
        "*Work safely in the site.\n"
        "• Organize and train the team.\n"
        "Introduction. \uf0b7Clarify scope."
    )

    assert "- Work safely in the site." in formatted
    assert "- Organize and train the team." in formatted
    assert "Introduction.\n- Clarify scope." in formatted
    assert "*Work safely" not in formatted
    assert "• Organize" not in formatted
    assert "\uf0b7" not in formatted


def test_extract_experience_tag_is_conservative_and_status_aware() -> None:
    assert (
        _extract_experience_tag(
            "Minimum 3 years of relevant experience required.",
            None,
        )
        == "Required experience: 3 years"
    )
    assert (
        _extract_experience_tag("1-3 years of experience preferred.", None)
        == "Preferred experience: 1–3 years"
    )
    assert (
        _extract_experience_tag(
            "Our company has over 30 years of experience.",
            None,
        )
        is None
    )
    assert (
        _extract_experience_tag(
            "Our team has 10+ years of experience in the industry.",
            None,
        )
        is None
    )


def test_normalize_employment_types_handles_stringified_lists() -> None:
    assert _normalize_employment_types("['Full time', 'Contract/Temp']") == [
        "Full time",
        "Contract/Temp",
    ]
    assert _normalize_employment_types("Full time") == ["Full time"]


def test_load_state_job_listings_parses_api_salary_strings(monkeypatch) -> None:
    monkeypatch.setattr(
        dashboard_app,
        "_request_api",
        lambda path, params=None: {
            "total": 1,
            "listings": [
                {
                    "salary_min": "3500.0",
                    "salary_max": "5000.0",
                    "salary_currency": "MYR",
                    "salary_period": "monthly",
                    "posted_at": None,
                }
            ],
        },
    )
    load_state_job_listings.clear()
    try:
        _, listings = load_state_job_listings("Test State", "", 1)
    finally:
        load_state_job_listings.clear()

    listing = listings[0]
    assert listing["salary_min"] == Decimal("3500.0")
    assert listing["salary_max"] == Decimal("5000.0")
    assert _format_salary(
        listing["salary_min"],
        listing["salary_max"],
        listing["salary_currency"],
        listing["salary_period"],
    ) == "Salary: MYR monthly 3,500 - 5,000"


def test_state_from_map_click_returns_state_for_containing_polygon() -> None:
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [[100, 4], [101, 4], [101, 5], [100, 5], [100, 4]]
                    ],
                },
                "properties": {"state": "Test State"},
            }
        ],
    }

    assert state_from_map_click({"lat": 4.5, "lng": 100.5}, data) == "Test State"
    assert state_from_map_click({"lat": 6, "lng": 100.5}, data) is None
    assert state_from_map_click(None, data) is None
