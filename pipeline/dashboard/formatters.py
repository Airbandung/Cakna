"""Formatting and text normalization helpers for dashboard listings."""

from typing import Any, Dict, List, Optional

def _format_salary(
    minimum: Any,
    maximum: Any,
    currency: Optional[str],
    period: Optional[str],
) -> Optional[str]:
    if minimum is None and maximum is None:
        return None

    amount = (
        f"{minimum:,.0f} - {maximum:,.0f}"
        if minimum is not None and maximum is not None
        else f"{minimum if minimum is not None else maximum:,.0f}"
    )
    suffix = " ".join(part for part in (currency, period) if part)
    return f"Salary: {suffix} {amount}".strip()


def _normalize_employment_types(value: Optional[str]) -> List[str]:
    if not value:
        return []

    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [
        item
        for part in text.split(",")
        if (item := part.strip().strip("'\""))
    ]


def _source_badge(listing: Dict[str, Any]) -> str:
    if "source" not in listing:
        return "Source unavailable: restart the dashboard API"
    source = listing["source"]
    if not source:
        return "Source: not recorded"
    label = {
        "jobstreet_kaggle": "Kaggle dataset",
        "headcountlabs": "Headcount",
    }.get(source, source)
    return f"Source: {label}"


