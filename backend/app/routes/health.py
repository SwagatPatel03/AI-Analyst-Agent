"""Orchestrator health probes."""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text

from app.database import engine


router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live")
async def liveness():
    """Confirm the API process can serve requests."""
    return {"status": "live"}


@router.get("/ready")
async def readiness():
    """Confirm the database dependency accepts a simple query."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from exc
    return {"status": "ready", "checks": {"postgresql": "ok"}}
