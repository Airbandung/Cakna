"""Shared configuration and labels for the CAKNA dashboard."""

from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GEOJSON_PATH = PROJECT_ROOT / "data" / "processed" / "malaysia_job_heatmap.geojson"
API_BASE_URL = os.getenv("DASHBOARD_API_URL", "http://127.0.0.1:8000")
API_TIMEOUT_SECONDS = 30

FRESHNESS_LABELS = {
    "very_fresh": ("Very fresh", "yellow"),
    "fresh": ("Fresh", "green"),
    "recent": ("Recent", "blue"),
    "aging": ("Aging", "orange"),
    "old": ("Old", "gray"),
    "unknown": ("Date unavailable", "gray"),
}

UNCONFIRMED_AFTER_DAYS = 30
LISTING_STATUS_LABELS = {
    "open": ("Open", "green"),
    "closed": ("Closed", "red"),
    "archived": ("Archived", "gray"),
}

SOURCE_OPTIONS = {
    "all": "All sources",
    "headcountlabs": "Headcount (live)",
    "jobstreet_kaggle": "Archive 2023-2025 (demo only)",
}
TIME_WINDOW_OPTIONS = {
    "all": "All time",
    "30d": "Last 30 days",
    "90d": "Last 90 days",
    "180d": "Last 6 months",
    "365d": "Last 12 months",
}
CHART_PALETTE = ["#0b7a5c", "#2563eb", "#d97706", "#7c3aed", "#0891b2", "#dc2626"]
