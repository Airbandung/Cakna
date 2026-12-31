from streamlit.testing.v1 import AppTest

LISTING = {
    "job_id": 1, "title": "Backend Developer", "url": "https://example.com/ad",
    "company": "Example Corp", "state": "Selangor", "city": "Cyberjaya",
    "role": "Backend Developer", "source": "headcountlabs",
    "freshness_category": "fresh", "listing_status": "open", "posted_at": None,
    "employment_type": None, "work_arrangement": "Remote",
    "skill_names": ["Python", "SQL"], "required_experience_years": 3,
    "education_values": ["Bachelor's degree", "Diploma"],
    "education_statuses": ["required", "unclear"],
    "language_values": ["English"], "language_statuses": ["preferred"],
    "benefit_names": [], "salary_min": None, "salary_max": None,
    "salary_currency": None, "salary_period": None,
}
EMPTY = LISTING | {
    "skill_names": [], "required_experience_years": None, "education_values": [],
    "education_statuses": [], "language_values": [], "language_statuses": [],
}


def render(listing):
    def page(listing):
        from dashboard.listings import _render_listing_card

        _render_listing_card(listing)

    app = AppTest.from_function(page, args=(listing,)).run()
    assert not app.exception
    return app


def test_card_lists_extracted_facts_and_leaves_out_missing_ones():
    assert render(LISTING).markdown[-1].value.splitlines() == [
        "- **Skills:** Python, SQL",
        "- **Experience:** 3+ years",
        "- **Education:** Bachelor's degree (required), Diploma",
        "- **Languages:** English (preferred)",
    ]


def test_card_without_facts_says_so():
    captions = [caption.value for caption in render(EMPTY).caption]
    assert "No skills or requirements were found in this ad." in captions


def test_card_hides_an_unknown_work_arrangement():
    captions = [
        caption.value
        for arrangement in ("Unknown", "Remote")
        for caption in render(LISTING | {"work_arrangement": arrangement}).caption
    ]
    assert "Cyberjaya, Selangor" in captions
    assert "Cyberjaya, Selangor · Remote" in captions
