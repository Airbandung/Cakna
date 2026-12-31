from decimal import Decimal
from unittest.mock import Mock

import dashboard.app as dashboard_app
import pytest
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
    # The exported all-source totals must not reach the public page.
    assert "total_jobs" not in figure.get_root().render()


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


def test_format_job_description_handles_common_headings_math_and_line_breaks() -> None:
    formatted = _format_job_description(
        "<style>.hidden{display:none}</style>"
        "about the company\n"
        "A logistics tech firm.\n\n\n"
        "about the job\n"
        "Build APIs.\n"
        "Maintain pipelines.\n"
        "Salary range is $5,000 - $8,000.\n"
        "If you have strong Python skills, database experience, and enjoy working across distributed cloud systems:"
    )

    assert ".hidden" not in formatted
    assert "**about the company**" in formatted
    assert "**about the job**" in formatted
    assert "Build APIs.  \nMaintain pipelines." in formatted
    assert r"\$5,000 - \$8,000" in formatted
    assert "\n\n\n" not in formatted
    # Long sentence ending with ':' must not be turned into a bold heading.
    assert "**If you have strong Python" not in formatted


def test_format_job_description_preserves_markdown_bold_lines_as_headings() -> None:
    formatted = _format_job_description(
        "**Language**\n"
        "English\n"
        "**Job Type**\n"
        "Regular\n"
        "**Why join Genpact?**\n"
        "* **Lead AI-powered transformation** – Drive innovation"
    )

    assert "**Language**\nEnglish" in formatted
    assert "**Job Type**\nRegular" in formatted
    assert "**Why join Genpact?**" in formatted
    assert "- **Lead AI-powered transformation** – Drive innovation" in formatted
    assert "- *Language**" not in formatted
    assert "- *Job Type**" not in formatted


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


@pytest.mark.parametrize(
    ("listing", "expected"),
    [
        ({"source": "jobstreet_kaggle"}, "Source: Kaggle dataset"),
        ({"source": "headcountlabs"}, "Source: Headcount"),
        ({"source": "other_source"}, "Source: other_source"),
        ({"source": None}, "Source: not recorded"),
        ({}, "Source unavailable: restart the dashboard API"),
    ],
)
def test_source_badge_uses_stored_source(listing, expected) -> None:
    assert dashboard_app._source_badge(listing) == expected


def test_dashboard_reports_outdated_api_response(monkeypatch) -> None:
    from dashboard import api_client

    monkeypatch.setattr(api_client, "_request_api", lambda path: {})
    dashboard_app.load_dashboard_data.clear()
    try:
        with pytest.raises(RuntimeError, match="API .* is outdated"):
            dashboard_app.load_dashboard_data()
    finally:
        dashboard_app.load_dashboard_data.clear()


@pytest.mark.parametrize(
    ("database", "url_variable", "label", "default_url"),
    [
        ("job_market", "DEVELOPER_DASHBOARD_URL", "Switch to Developer",
         None),
        ("job_market_smoke", "PRODUCTION_DASHBOARD_URL", "Switch to Production",
         "http://127.0.0.1:8501"),
    ],
)
def test_environment_switch_links_to_other_dashboard(
    monkeypatch, database, url_variable, label, default_url
) -> None:
    button = Mock()
    monkeypatch.setattr(dashboard_app.st, "caption", Mock())
    monkeypatch.setattr(dashboard_app.st, "link_button", button)
    monkeypatch.delenv(url_variable, raising=False)

    dashboard_app.render_environment_switch(database)
    if default_url:
        button.assert_called_once_with(label, default_url)
    else:
        button.assert_not_called()

    button.reset_mock()
    monkeypatch.setenv(url_variable, "http://127.0.0.1:9999")
    dashboard_app.render_environment_switch(database)
    button.assert_called_once_with(label, "http://127.0.0.1:9999")


def test_environment_switch_does_not_guess_unknown_database(monkeypatch) -> None:
    button = Mock()
    monkeypatch.setattr(dashboard_app.st, "link_button", button)

    dashboard_app.render_environment_switch("another_database")

    button.assert_not_called()


def test_load_state_job_listings_parses_api_salary_strings(monkeypatch) -> None:
    from dashboard import api_client

    monkeypatch.setattr(
        api_client,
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
                    "freshness_category": "unknown",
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


def test_load_state_job_listings_passes_freshness_filter(monkeypatch) -> None:
    request = Mock(return_value={"total": 0, "listings": []})
    from dashboard import api_client

    monkeypatch.setattr(api_client, "_request_api", request)
    load_state_job_listings.clear()
    try:
        load_state_job_listings("Johor", "developer", 2, 10, "fresh")
    finally:
        load_state_job_listings.clear()

    assert request.call_args.args[1] == {
        "state": "Johor",
        "search": "developer",
        "page": 2,
        "page_size": 10,
        "freshness": "fresh",
        "include_descriptions": False,
    }


def test_load_state_job_listings_reports_outdated_freshness_api(monkeypatch) -> None:
    from dashboard import api_client

    monkeypatch.setattr(
        api_client,
        "_request_api",
        lambda path, params=None: {"total": 1, "listings": [{}]},
    )
    load_state_job_listings.clear()
    try:
        with pytest.raises(RuntimeError, match="freshness category"):
            load_state_job_listings("Johor", "", 1)
    finally:
        load_state_job_listings.clear()


def test_freshness_filter_resets_listing_page(monkeypatch) -> None:
    sidebar = Mock()
    sidebar.text_input.return_value = ""
    sidebar.selectbox.return_value = "fresh"
    state = {
        "listing_page_Johor": 4,
        "listing_filters_Johor": ("", "all"),
    }
    load = Mock(return_value=(0, []))
    monkeypatch.setattr(dashboard_app.st, "sidebar", sidebar)
    monkeypatch.setattr(dashboard_app.st, "session_state", state)
    from dashboard import listings as dashboard_listings

    monkeypatch.setattr(dashboard_listings, "load_state_job_listings", load)

    dashboard_app.render_state_job_browser("Johor", 100)

    assert state["listing_page_Johor"] == 1
    assert state["listing_filters_Johor"] == ("", "fresh")
    assert load.call_args_list[0].args == ("Johor", "", 1, 10, "fresh")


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
