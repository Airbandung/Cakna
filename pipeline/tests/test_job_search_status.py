from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from dashboard import listings
from dashboard.listings import _listing_status_badge


def test_status_badge_shows_when_an_open_job_was_last_confirmed() -> None:
    confirmed = {"listing_status": "open", "last_confirmed_at": "2026-12-05T00:00:00Z"}
    assert _listing_status_badge(confirmed) == (
        "Open, last confirmed 2026-12-05", "green",
    )
    assert _listing_status_badge({"listing_status": "open"}) == ("Open", "green")
    assert _listing_status_badge({"listing_status": "archived"}) == ("Archived", "gray")
    assert _listing_status_badge({}) is None


def test_job_search_shows_only_open_jobs_until_archived_are_included(monkeypatch) -> None:
    search = Mock(return_value=(0, []))
    monkeypatch.setattr(listings, "search_job_listings", search)
    monkeypatch.setattr(listings, "load_filter_options", lambda: {})

    def page() -> None:
        from dashboard.listings import render_job_search_tab

        render_job_search_tab()

    app = AppTest.from_function(page).run()
    assert not app.exception
    assert search.call_args.kwargs["status"] == "open"

    app.toggle(key="global_search_include_archived").set_value(True).run()
    assert not app.exception
    assert search.call_args.kwargs["status"] is None
