"""Health-check routes for the Cakna API."""

import os
from typing import Any

from fastapi import APIRouter, Depends

from api.dependencies import get_db
from api.schemas import HealthResponse

router = APIRouter()


# Tell whether the API is running and can reach the database.
@router.get("/health", response_model=HealthResponse)
def health(conn: Any = Depends(get_db)) -> HealthResponse:
    with conn.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HealthResponse(status="ok", pid=os.getpid())
