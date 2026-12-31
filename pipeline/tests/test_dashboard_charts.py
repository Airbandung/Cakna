from unittest.mock import Mock

import pytest
from dashboard import charts


@pytest.mark.parametrize(
    ("months", "is_plotted"),
    [(["2026-12-01"], False), (["2026-11-01", "2026-12-01"], True)],
)
def test_trend_charts_need_two_months(monkeypatch, months, is_plotted) -> None:
    streamlit = Mock()
    monkeypatch.setattr(charts, "st", streamlit)

    charts._render_skill_trend_lines(
        [{"skill": "SQL", "points": [{"month": month, "count": 1} for month in months]}],
        "trend",
    )

    assert streamlit.plotly_chart.called is is_plotted
    assert streamlit.info.called is not is_plotted

    streamlit.reset_mock()
    charts._render_posting_trend([(month, 1) for month in months], "postings")

    assert streamlit.plotly_chart.called is is_plotted
    assert streamlit.info.called is not is_plotted
