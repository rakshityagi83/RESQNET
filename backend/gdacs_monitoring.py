"""Privacy-safe, process-local metrics for observed GDACS requests.

No background polling or network activity. A log warning is not an outgoing
notification; configure Render log-alert delivery separately if desired.
"""
from datetime import datetime, timezone
import logging
import threading
import time

logger = logging.getLogger("resqnet.gdacs.monitoring")
ALERT_FAILURE_THRESHOLD = 3
SLOW_FETCH_MS = 10_000
MAX_RECENT_SUCCESS_AGE_SECONDS = 15 * 60
SAFE_CATEGORIES = frozenset(
    {"timeout", "network", "upstream_http", "invalid_payload"}
)


class GdacsTelemetry:
    def __init__(self, *, clock=None, monotonic=None):
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._monotonic = monotonic or time.monotonic
        self._started = self._monotonic()
        self._lock = threading.Lock()
        self._counters = {
            "upstream_attempts": 0,
            "fetch_successes": 0,
            "fetch_failures": 0,
            "retry_recoveries": 0,
            "cache_hits": 0,
            "snapshot_write_failures": 0,
            "snapshot_read_failures": 0,
        }
        self._success_at = None
        self._success_clock = None
        self._failure_at = None
        self._failure_category = None
        self._streak = 0
        self._last_duration_ms = None
        self._last_attempts = 0
        self._storage_failures = {"read": None, "write": None}

    def _now(self):
        return self._clock().isoformat().replace("+00:00", "Z")

    def cache_hit(self):
        with self._lock:
            self._counters["cache_hits"] += 1

    def fetched(self, *, attempts, duration_ms, recovered):
        with self._lock:
            self._counters["fetch_successes"] += 1
            self._counters["upstream_attempts"] += attempts
            if recovered:
                self._counters["retry_recoveries"] += 1
            self._success_at = self._now()
            self._success_clock = self._monotonic()
            self._streak = 0
            self._last_duration_ms = round(max(0, duration_ms), 1)
            self._last_attempts = attempts
        if duration_ms >= SLOW_FETCH_MS:
            logger.warning(
                "gdacs_slow_fetch duration_ms=%d attempts=%d",
                int(duration_ms), attempts,
            )

    def failed(self, *, attempts, duration_ms, category):
        category = category if category in SAFE_CATEGORIES else "invalid_payload"
        with self._lock:
            self._counters["fetch_failures"] += 1
            self._counters["upstream_attempts"] += attempts
            self._streak += 1
            self._failure_at = self._now()
            self._failure_category = category
            self._last_duration_ms = round(max(0, duration_ms), 1)
            self._last_attempts = attempts
            streak = self._streak
        if streak == ALERT_FAILURE_THRESHOLD:
            logger.error(
                "gdacs_repeated_failure_alert streak=%d category=%s",
                streak, category,
            )

    def storage_failed(self, operation):
        if operation not in {"read", "write"}:
            raise ValueError("Unknown storage operation")
        with self._lock:
            self._counters[f"snapshot_{operation}_failures"] += 1
            self._storage_failures[operation] = self._now()

    def status(self):
        """Observed worker status: no claim of real-time provider availability."""
        with self._lock:
            verified_age = (
                max(0, int(self._monotonic() - self._success_clock))
                if self._success_clock is not None else None
            )
            if self._streak >= ALERT_FAILURE_THRESHOLD:
                state = "alert"
            elif self._streak:
                state = "degraded"
            elif verified_age is not None and verified_age > MAX_RECENT_SUCCESS_AGE_SECONDS:
                # No new probe: don't claim the provider is down or healthy.
                state = "unverified"
            elif self._success_at:
                state = "healthy"
            else:
                state = "unknown"
            return {
                "feed_state": state,
                "alert_active": self._streak >= ALERT_FAILURE_THRESHOLD,
                "consecutive_failures": self._streak,
                "last_success_at": self._success_at,
                "last_success_age_seconds": verified_age,
                "last_failure_at": self._failure_at,
                "last_failure_category": self._failure_category,
                "last_fetch_duration_ms": self._last_duration_ms,
                "last_upstream_attempts": self._last_attempts,
                "uptime_seconds": max(0, int(self._monotonic() - self._started)),
                "last_snapshot_write_failure_at": self._storage_failures["write"],
                "last_snapshot_read_failure_at": self._storage_failures["read"],
                "counters": dict(self._counters),
            }


GDACS_MONITOR = GdacsTelemetry()
