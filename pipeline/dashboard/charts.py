"""Draw the dashboard's charts."""

from typing import Any, Dict, List, Optional, Tuple

import plotly.graph_objects as go
import streamlit as st

from dashboard.constants import CHART_PALETTE

# Dragging zooms a chart, so always show a button that resets it.
CHART_CONFIG = {
    "displayModeBar": True,
    "displaylogo": False,
    "modeBarButtons": [["resetScale2d"]],
}


def _apply_clean_layout(figure: go.Figure, height: int) -> None:
    """Give every chart the same simple look."""
    figure.update_layout(
        # The extra 20px at the top keeps the reset button off the data.
        height=height + 20,
        margin={"l": 8, "r": 18, "t": 32, "b": 8},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"size": 12},
        modebar={"bgcolor": "rgba(0,0,0,0)", "color": "#64748b", "activecolor": "#0b7a5c"},
        xaxis={"gridcolor": "rgba(148,163,184,0.18)", "zeroline": False},
        yaxis={"gridcolor": "rgba(148,163,184,0.12)", "zeroline": False},
    )


def _render_horizontal_bar(
    values: List[Tuple[str, int]],
    color: str,
    key: str,
) -> None:
    """Draw a bar chart with the first item at the top."""
    if not values:
        st.info("No data available for this selection.")
        return

    figure = go.Figure(
        go.Bar(
            x=[count for _, count in reversed(values)],
            y=[name for name, _ in reversed(values)],
            orientation="h",
            marker={"color": color, "cornerradius": 4},
            text=[f"{count:,}" for _, count in reversed(values)],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}<br>%{x:,} jobs<extra></extra>",
        )
    )
    _apply_clean_layout(figure, max(250, 34 * len(values)))
    figure.update_layout(
        xaxis_title="Job listings",
        yaxis_title=None,
        margin={"l": 8, "r": 36, "t": 32, "b": 8},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config=CHART_CONFIG,
        key=key,
    )


def _render_requirements_chart(
    rows: List[Tuple[str, str, int, int, int]],
    key: str,
) -> None:
    """Draw how often each requirement is required, preferred or unclear."""
    if not rows:
        st.info("No language or education requirement mentions were found.")
        return

    ordered = list(reversed(rows))
    labels = [
        f"{req_value} ({req_type.title()})"
        for req_type, req_value, *_ in ordered
    ]
    totals = [max(1, row[2] + row[3] + row[4]) for row in ordered]
    figure = go.Figure()
    for name, color, idx in (
        ("Required", "#0b7a5c", 2),
        ("Preferred", "#2563eb", 3),
        ("Unclear", "#94a3b8", 4),
    ):
        counts = [row[idx] for row in ordered]
        shares = [
            count / total * 100.0 for count, total in zip(counts, totals, strict=True)
        ]
        figure.add_trace(
            go.Bar(
                name=name,
                y=labels,
                x=counts,
                orientation="h",
                marker={"color": color},
                customdata=shares,
                hovertemplate=(
                    "%{y}<br>"
                    + name
                    + ": %{x:,} (%{customdata:.1f}%)<extra></extra>"
                ),
            )
        )
    _apply_clean_layout(figure, max(260, 32 * len(ordered)))
    figure.update_layout(
        barmode="stack",
        xaxis_title="Job listings",
        yaxis_title=None,
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1,
        },
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config=CHART_CONFIG,
        key=key,
    )


def _render_posting_trend(
    values: List[Tuple[Any, Optional[int]]],
    key: str,
) -> None:
    """Draw the number of jobs posted each month."""
    if not values:
        st.info("No dated job listings are available for this selection.")
        return
    if len(values) < 2:
        st.info("Only one month of data. Choose a longer **Time window** to see trends.")
        return

    figure = go.Figure(
        go.Scatter(
            x=[month for month, _ in values],
            y=[count for _, count in values],
            mode="lines+markers",
            connectgaps=False,
            line={"color": "#2563eb", "width": 2.5},
            marker={"color": "#0b7a5c", "size": 6},
            fill="tozeroy",
            fillcolor="rgba(37, 99, 235, 0.08)",
            hovertemplate="%{x|%b %Y}<br>%{y:,} listings<extra></extra>",
        )
    )
    _apply_clean_layout(figure, 300)
    figure.update_layout(
        xaxis_title=None,
        yaxis_title="Listings in dataset",
        yaxis={"rangemode": "tozero"},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config=CHART_CONFIG,
        key=key,
    )


def _render_salary_group_chart(
    rows: List[Dict[str, Any]],
    currency: str,
    period: str,
    key: str,
) -> None:
    """Draw the middle half of salaries as a line, with a dot for the median."""
    ordered = list(reversed(rows))
    labels = [
        f"{item['label']} (n={item['sample_size']})"
        for item in ordered
    ]
    unit_label = f"{currency}/{period}" if period else currency
    value_prefix = f"{currency} " if currency else ""
    figure = go.Figure()
    for label, item in zip(labels, ordered, strict=True):
        figure.add_trace(
            go.Scatter(
                x=[item["p25"], item["p75"]],
                y=[label, label],
                mode="lines",
                line={"color": "rgba(11, 122, 92, 0.45)", "width": 8},
                hoverinfo="skip",
                showlegend=False,
            )
        )
    figure.add_trace(
        go.Scatter(
            x=[item["p25"] for item in ordered],
            y=labels,
            mode="markers",
            name="p25",
            marker={"color": "#64748b", "size": 8},
            hovertemplate=f"%{{y}}<br>p25: {value_prefix}%{{x:,.0f}} ({unit_label})<extra></extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[item["median"] for item in ordered],
            y=labels,
            mode="markers",
            name="Median",
            marker={"color": "#0b7a5c", "size": 12, "line": {"color": "#ffffff", "width": 1.5}},
            hovertemplate=f"%{{y}}<br>Median: {value_prefix}%{{x:,.0f}} ({unit_label})<extra></extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[item["p75"] for item in ordered],
            y=labels,
            mode="markers",
            name="p75",
            marker={"color": "#2563eb", "size": 8},
            hovertemplate=f"%{{y}}<br>p75: {value_prefix}%{{x:,.0f}} ({unit_label})<extra></extra>",
        )
    )
    _apply_clean_layout(figure, max(240, 42 * len(ordered)))
    figure.update_layout(
        xaxis_title=f"Salary midpoint ({unit_label})",
        yaxis_title=None,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config=CHART_CONFIG,
        key=key,
    )


def _render_salary_range_chart(
    rows: List[Dict[str, Any]],
    key: str,
) -> None:
    """Draw one salary chart for each currency and pay period."""
    if not rows:
        st.info(
            "Too few jobs here list a salary. Each group needs at least 20, "
            "from 5 or more employers with none over half. Try "
            "**All time** in **Time window**, or fewer filters."
        )
        return

    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for item in rows:
        group_key = (item.get("currency") or "", item.get("period") or "")
        grouped.setdefault(group_key, []).append(item)

    ordered_groups = sorted(
        grouped.items(),
        key=lambda entry: sum(item["sample_size"] for item in entry[1]),
        reverse=True,
    )
    if len(ordered_groups) == 1:
        (currency, period), group_rows = ordered_groups[0]
        _render_salary_group_chart(group_rows, currency, period, key)
        return

    for (currency, period), group_rows in ordered_groups:
        unit_label = f"{currency}/{period}" if period else currency
        st.caption(f"**{unit_label}**")
        _render_salary_group_chart(
            group_rows,
            currency,
            period,
            f"{key}-{currency}-{period}",
        )


def _render_skill_trend_lines(
    series: List[Dict[str, Any]],
    key: str,
) -> None:
    """Draw how many jobs mention each skill per month."""
    if not series:
        st.info("Not enough dated skill mentions to plot monthly trends.")
        return
    if len({point["month"] for item in series for point in item["points"]}) < 2:
        st.info("Only one month of data. Choose a longer **Time window** to see trends.")
        return

    figure = go.Figure()
    for idx, item in enumerate(series):
        points = item["points"]
        figure.add_trace(
            go.Scatter(
                x=[point["month"] for point in points],
                y=[point["count"] for point in points],
                mode="lines+markers",
                name=item["skill"],
                line={"color": CHART_PALETTE[idx % len(CHART_PALETTE)], "width": 2.2},
                marker={"size": 5},
                hovertemplate=f"{item['skill']}<br>%{{x}}<br>%{{y:,}} jobs<extra></extra>",
            )
        )
    _apply_clean_layout(figure, 320)
    figure.update_layout(
        xaxis_title=None,
        yaxis_title="Listings mentioning skill",
        yaxis={"rangemode": "tozero"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config=CHART_CONFIG,
        key=key,
    )


def _render_skill_premium_chart(
    rows: List[Dict[str, Any]],
    key: str,
) -> None:
    """Draw how pay differs between jobs with and without each skill."""
    if not rows:
        st.info("Not enough salaried listings to compute skill salary premiums.")
        return

    ordered = list(reversed(rows[:15]))
    colors = ["#0b7a5c" if item["premium_amount"] >= 0 else "#dc2626" for item in ordered]
    figure = go.Figure(
        go.Bar(
            x=[item["premium_amount"] for item in ordered],
            y=[item["skill"] for item in ordered],
            orientation="h",
            marker={"color": colors, "cornerradius": 4},
            text=[f"{item['premium_amount']:+,.0f}" for item in ordered],
            textposition="outside",
            cliponaxis=False,
            customdata=[
                [
                    item["with_skill_median"],
                    item["without_skill_median"],
                    item["with_skill_count"],
                    item["without_skill_count"],
                    item["currency"],
                    item["period"],
                    item["premium_pct"] if item["premium_pct"] is not None else 0,
                ]
                for item in ordered
            ],
            hovertemplate=(
                "<b>%{y}</b><br>"
                "Difference: %{x:+,.0f} %{customdata[4]}/%{customdata[5]} (%{customdata[6]:+.1f}%)<br>"
                "With skill: %{customdata[0]:,.0f} (n=%{customdata[2]})<br>"
                "Without skill: %{customdata[1]:,.0f} (n=%{customdata[3]})"
                "<extra></extra>"
            ),
        )
    )
    _apply_clean_layout(figure, max(280, 34 * len(ordered)))
    currency = ordered[0]["currency"]
    period = ordered[0]["period"]
    figure.update_layout(
        xaxis_title=f"Median salary difference ({currency}/{period}, with vs without skill)",
        yaxis_title=None,
        margin={"l": 8, "r": 56, "t": 32, "b": 8},
        xaxis={"zeroline": True, "zerolinecolor": "rgba(100,116,139,0.5)"},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config=CHART_CONFIG,
        key=key,
    )


