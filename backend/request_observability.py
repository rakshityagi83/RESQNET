"""Privacy-conscious structured HTTP request logging for RESQNET.

No raw URLs, query strings, bodies, cookies, session tokens, or headers
are included in the access events. Each request receives a server-generated ID.
"""

import json
import logging
import time
from uuid import uuid4

from starlette.datastructures import MutableHeaders


logger = logging.getLogger("resqnet.requests")
SLOW_REQUEST_MS = 3000


def _configure_logger():
    """Emit one JSON object per line, without changing global logging."""
    if not any(getattr(handler, "_resqnet_handler", False) for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler._resqnet_handler = True
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class RequestObservabilityMiddleware:
    """ASGI middleware that logs safe metadata and adds X-Request-ID."""

    def __init__(self, app):
        self.app = app
        _configure_logger()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        start = time.perf_counter()
        status_code = 500
        error_type = None

        async def send_with_request_id(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as error:
            error_type = type(error).__name__
            raise
        finally:
            route = scope.get("route")
            route_template = getattr(route, "path", None) or "<unmatched>"
            elapsed_ms = round((time.perf_counter() - start) * 1000, 3)
            event = {
                "event": "http_request",
                "request_id": request_id,
                "method": scope.get("method", "UNKNOWN"),
                "route": route_template,
                "status_code": status_code,
                "duration_ms": elapsed_ms,
                "slow": elapsed_ms >= SLOW_REQUEST_MS,
            }
            if error_type is not None:
                event["error_type"] = error_type
            serialized = json.dumps(event, separators=(",", ":"))
            if event["slow"]:
                logger.warning(serialized)
            else:
                logger.info(serialized)


def configure_request_observability(app):
    """Install after CORS so request IDs also appear on CORS responses."""
    app.add_middleware(RequestObservabilityMiddleware)
