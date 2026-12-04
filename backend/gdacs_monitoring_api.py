"""Admin-only, side-effect-free GDACS health diagnostics."""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from gdacs_monitoring import GDACS_MONITOR
from gdacs_service import GDACSUnavailable, get_last_known_good_india
from session_authorization import SessionPrincipal, require_session_admin

router = APIRouter(tags=["operations"])


@router.get("/ops/gdacs")
def gdacs_status(
    principal: SessionPrincipal = Depends(require_session_admin),
):
    """No live upstream fetch, no credentials, and no incident records."""
    data = {"available": False, "current": False,
            "verified_at": None, "age_seconds": None}
    try:
        snapshot = get_last_known_good_india()
        data = {
            "available": True, "current": False,
            "verified_at": snapshot["verified_at"],
            "age_seconds": snapshot["age_seconds"],
        }
    except GDACSUnavailable:
        pass
    return JSONResponse(
        {
            "scope": "process_local_observations",
            "feed": GDACS_MONITOR.status(),
            "snapshot": data,
        },
        headers={"Cache-Control": "private, no-store, max-age=0"},
    )
