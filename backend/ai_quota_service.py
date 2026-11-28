"""Atomic PostgreSQL admission control for paid Gemini analysis.

Five requests per authenticated user per fifteen-minute fixed window.
Counters persist across process restarts and work across multiple workers.
Every admitted request consumes a slot, including failed upstream calls.
"""

import math
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import SessionLocal
from models import AiAnalysisQuota
from session_authorization import SessionPrincipal, require_session_operator

AI_LIMIT = 5
AI_WINDOW = timedelta(minutes=15)


def acquire_ai_slot(
    db: Session, user_id: int, now: datetime | None = None
) -> int:
    """Consume one slot, or return seconds until a new window.

    PostgreSQL ON CONFLICT ... DO UPDATE ... WHERE makes admission atomic.
    Caller must commit the transaction on success.
    """
    if db.get_bind().dialect.name != "postgresql":
        raise RuntimeError("AI rate limiting requires PostgreSQL")
    if now is None:
        now = datetime.now(timezone.utc)

    table = AiAnalysisQuota.__table__
    expired = table.c.window_started_at <= now - AI_WINDOW
    statement = insert(table).values(
        user_id=user_id, request_count=1, window_started_at=now
    )
    statement = statement.on_conflict_do_update(
        index_elements=[table.c.user_id],
        set_={
            "request_count": case(
                (expired, 1),
                else_=table.c.request_count + 1,
            ),
            "window_started_at": case(
                (expired, now),
                else_=table.c.window_started_at,
            ),
        },
        where=expired | (table.c.request_count < AI_LIMIT),
    ).returning(table.c.request_count)

    if db.execute(statement).scalar_one_or_none() is not None:
        return 0

    # In READ COMMITTED this SELECT sees the committed counter after
    # a concurrent, rejected upsert has finished waiting for its lock.
    window_start = db.execute(
        select(table.c.window_started_at).where(table.c.user_id == user_id)
    ).scalar_one()
    next_window = window_start + AI_WINDOW
    return max(1, math.ceil((next_window - now).total_seconds()))


def charge_ai_quota(
    principal: SessionPrincipal = Depends(require_session_operator),
) -> None:
    """Require an available AI slot before GDACS or Gemini is contacted."""
    try:
        with SessionLocal.begin() as db:
            retry_seconds = acquire_ai_slot(db, principal.user_id)
    except SQLAlchemyError as exc:
        # Fail closed: never bypass the limit if PostgreSQL is unavailable.
        raise HTTPException(
            status_code=503, detail="AI analysis quota temporarily unavailable"
        ) from exc

    if retry_seconds:
        raise HTTPException(
            status_code=429,
            detail="AI analysis limit reached. Try again later.",
            headers={
                "Retry-After": str(retry_seconds),
                "Cache-Control": "no-store",
            },
        )
