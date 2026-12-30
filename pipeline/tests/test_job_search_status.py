from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from dashboard import listings
from dashboard.listings import _listing_status_badge


def test_status_badge_shows_when_an_open_job_was_last_confirmed() -> None:
    for days, label, color in (
        (29, "Open", "green"),
        (31, "Not confirmed recently", "orange"),
    ):
        confirmed = datetime.now(timezone.utc) - timedelta(days=days)
        listing = {
            "listing_status": "open",
            "last_confirmed_at": confirmed.isoformat().replace("+00:00", "Z"),
        }
        assert _listing_status_badge(listing) == (
            f"{label}, last confirmed {confirmed:%Y-%m-%d}", color,
        )
    assert _listing_status_badge({"listing_status": "open"}) == (
        "Open, check date unknown", "green",
    )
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
