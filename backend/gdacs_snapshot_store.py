"""Additive PostgreSQL durability for *reference-only* GDACS India snapshots.

The database never determines active incident status. Reads are bounded to
24 hours, and writes occur only after validated GDACS responses. Until the
Neon migration is applied, both operations are inert.
"""

from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from database import engine
from models import GdacsVerifiedSnapshot

SNAPSHOT_REVISION = "c21f07e9a4bd"
MAX_SNAPSHOT_AGE_SECONDS = 24 * 60 * 60
LOGGER = logging.getLogger("resqnet.gdacs.snapshot")


def _schema_is_ready(conn):
    revision = conn.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar_one()
    return revision == SNAPSHOT_REVISION


def persist_verified_snapshot(incidents, verified_at):
    """Upsert only a validated result; do not affect live availability.

    Returns False until the additive snapshot migration is applied.
    """
    if verified_at.tzinfo is None or verified_at.utcoffset() is None:
        raise ValueError("Snapshot verification time must be timezone aware")
    events = [dict(incident) for incident in incidents]
    if not all(
        isinstance(item.get("id"), str) and item.get("source") == "GDACS"
        for item in events
    ):
        raise ValueError("Only validated GDACS incident records may be persisted")

    statement = insert(GdacsVerifiedSnapshot).values(
        snapshot_key="india",
        verified_at=verified_at,
        incidents=events,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[GdacsVerifiedSnapshot.snapshot_key],
        set_={
            "verified_at": statement.excluded.verified_at,
            "incidents": statement.excluded.incidents,
        },
        where=GdacsVerifiedSnapshot.verified_at <= statement.excluded.verified_at,
    )
    with engine.begin() as conn:
        if not _schema_is_ready(conn):
            return False
        conn.execute(statement)
    return True


def snapshot_from_record(verified_at, incidents, *, now=None):
    """Pure UTC-age and payload checks before returning a historical reference."""
    now = now or datetime.now(timezone.utc)
    if verified_at.tzinfo is None or verified_at.utcoffset() is None:
        return None
    if now.tzinfo is None or now.utcoffset() is None:
        return None
    age = (now - verified_at).total_seconds()
    # An unexpected future timestamp is not a valid historical snapshot.
    if not 0 <= age <= MAX_SNAPSHOT_AGE_SECONDS:
        return None
    if not isinstance(incidents, list) or not all(
        isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and item.get("source") == "GDACS"
        for item in incidents
    ):
        return None
    return {
        "source": "GDACS",
        "mode": "last_known_good",
        "current": False,
        "country": "India",
        "verified_at": verified_at.astimezone(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "age_seconds": int(age),
        "max_age_seconds": MAX_SNAPSHOT_AGE_SECONDS,
        "total_events": len(incidents),
        "incidents": [dict(item) for item in incidents],
    }


def get_persisted_snapshot():
    """Read a previously verified reference across restarts; no upstream calls."""
    with engine.connect() as conn:
        if not _schema_is_ready(conn):
            return None
        row = conn.execute(
            select(
                GdacsVerifiedSnapshot.verified_at,
                GdacsVerifiedSnapshot.incidents,
            ).where(GdacsVerifiedSnapshot.snapshot_key == "india")
        ).one_or_none()
    if row is None:
        return None
    return snapshot_from_record(row.verified_at, row.incidents)
