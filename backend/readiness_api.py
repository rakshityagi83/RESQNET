"""RESQNET readiness probe: checks only essential database connectivity.

/health remains a liveness probe. External disaster feeds and routing providers
are not readiness dependencies because temporary provider outages should not
make an otherwise functional API appear unavailable.
"""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import engine

router = APIRouter(tags=["operations"])
logger = logging.getLogger(__name__)


@router.get("/ready")
def readiness():
    """Return 503 without leaking connection details if PostgreSQL is unavailable."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except (SQLAlchemyError, OSError, TimeoutError) as error:
        # Exception messages may contain connection details: log only the type.
        logger.warning("database_readiness_failed error_type=%s", type(error).__name__)
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "checks": {"database": "unavailable"}},
            headers={"Cache-Control": "no-store"},
        )

    return JSONResponse(
        status_code=200,
        content={"status": "ready", "checks": {"database": "ok"}},
        headers={"Cache-Control": "no-store"},
    )
