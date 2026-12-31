"""Turn job details into text that is easy to read."""

from typing import Any, Dict, List, Optional

def _format_salary(
    minimum: Any,
    maximum: Any,
    currency: Optional[str],
    period: Optional[str],
) -> Optional[str]:
    """Write a salary as text, such as 'MYR 5,000 - 7,000 per month'."""
    if minimum is None and maximum is None:
        return None

    unit = f"{currency} " if currency else ""
    if minimum is None:
        amount = f"Up to {unit}{maximum:,.0f}"
    elif maximum is None:
        amount = f"From {unit}{minimum:,.0f}"
    elif minimum == maximum:
        amount = f"{unit}{minimum:,.0f}"
    else:
        amount = f"{unit}{minimum:,.0f} - {maximum:,.0f}"
    return f"{amount} per {period}" if period else amount


def _work_arrangement_label(value: Optional[str]) -> str:
    """Show nothing when the work arrangement is unknown."""
    return "" if value == "Unknown" else value or ""


def _normalize_employment_types(value: Optional[str]) -> List[str]:
    """Split text such as "['Full time', 'Contract']" into a list."""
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
    """Return the text that says where a job came from."""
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


