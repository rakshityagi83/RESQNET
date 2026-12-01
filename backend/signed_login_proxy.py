"""Opt-in, signed per-client IP attribution for RESQNET's Vercel login gateway.

Never trust raw X-Forwarded-For or client-supplied IP headers at the public
Render endpoint. A verified HMAC from our server-side Vercel function is
required before replacing the socket peer IP for login-rate-limit buckets.
"""

import hashlib
import hmac
import ipaddress
import os
import re
import time

from fastapi import HTTPException, Request


MAX_CLOCK_SKEW_SECONDS = 120
SIGNING_KEY_ENV = "RESQNET_LOGIN_PROXY_HMAC_KEY"
REQUIRE_SIGNED_ENV = "RESQNET_REQUIRE_SIGNED_LOGIN_PROXY"

IP_HEADER = "x-resqnet-login-ip"
TIME_HEADER = "x-resqnet-login-timestamp"
SIG_HEADER = "x-resqnet-login-signature"


def verified_proxy_key() -> bytes:
    """Fail closed if the gateway is enabled but its key is missing."""
    try:
        key = os.getenv(SIGNING_KEY_ENV, "").encode("utf-8")
    except UnicodeEncodeError:
        key = b""

    if len(key) < 32:
        raise HTTPException(status_code=503, detail="Login proxy not configured")
    return key


def _header_once(request: Request, name: str) -> str | None:
    values = request.headers.getlist(name)
    if len(values) != 1:
        return None
    return values[0]


def signing_message(ip: str, timestamp: str) -> bytes:
    """Canonical cross-language payload, scoped only to POST /auth/login."""
    return f"resqnet-login-v1\n{timestamp}\n{ip}\nPOST\n/auth/login".encode("ascii")


def socket_client_ip(request: Request) -> str:
    client = request.client
    if client is None:
        raise HTTPException(status_code=503, detail="Client address unavailable")
    try:
        return str(ipaddress.ip_address(client.host))
    except (ValueError, TypeError):
        raise HTTPException(status_code=503, detail="Invalid client address") from None


def get_login_client_ip(request: Request) -> str:
    """Return the verified visitor IP, or the socket IP in legacy mode.

    When enforced, direct calls to Render's public /auth/login are rejected,
    even if they include forged X-Forwarded-For headers.
    """
    peer = socket_client_ip(request)
    required = os.getenv(REQUIRE_SIGNED_ENV, "0")

    if required not in {"0", "1"}:
        raise HTTPException(status_code=503, detail="Invalid login proxy configuration")

    supplied = any(request.headers.getlist(name) for name in (
        IP_HEADER, TIME_HEADER, SIG_HEADER
    ))

    if required == "0" and not supplied:
        return peer

    ip_raw = _header_once(request, IP_HEADER)
    timestamp = _header_once(request, TIME_HEADER)
    signature = _header_once(request, SIG_HEADER)

    if ip_raw is None or timestamp is None or signature is None:
        raise HTTPException(status_code=403, detail="Invalid login gateway signature")

    try:
        visitor = str(ipaddress.ip_address(ip_raw))
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="Invalid login gateway signature") from None

    # Requiring the canonical string keeps signatures unambiguous.
    if visitor != ip_raw:
        raise HTTPException(status_code=403, detail="Invalid login gateway signature")

    if not re.fullmatch(r"[1-9][0-9]{9,11}", timestamp):
        raise HTTPException(status_code=403, detail="Invalid login gateway signature")

    if abs(int(time.time()) - int(timestamp)) > MAX_CLOCK_SKEW_SECONDS:
        raise HTTPException(status_code=403, detail="Expired login gateway signature")

    if not re.fullmatch(r"[0-9a-f]{64}", signature):
        raise HTTPException(status_code=403, detail="Invalid login gateway signature")

    expected = hmac.new(
        verified_proxy_key(), signing_message(visitor, timestamp), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=403, detail="Invalid login gateway signature")

    return visitor
