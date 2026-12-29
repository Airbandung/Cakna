"""Router aggregator for Cakna dashboard API endpoints."""

from fastapi import APIRouter

from api.routers import analytics, dashboard, health, jobs, match

router = APIRouter()
router.include_router(health.router)
router.include_router(dashboard.router)
router.include_router(jobs.router)
router.include_router(analytics.router)
router.include_router(match.router)
