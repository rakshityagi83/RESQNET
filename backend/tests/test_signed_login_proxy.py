"""Offline security tests: no Neon, local PostgreSQL, or network access."""

import hashlib
import hmac
import time

import pytest
from fastapi import HTTPException, Request

from signed_login_proxy import (
    get_login_client_ip,
    signing_message,
)


SECRET = "test-only-" + "s" * 48


def request(headers=(), peer="192.0.2.100"):
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
        "client": (peer, 12345) if peer is not None else None,
        "scheme": "https",
        "server": ("testserver", 443),
    })


def signed_headers(ip="203.0.113.21", timestamp=None, key=SECRET):
    ts = str(timestamp if timestamp is not None else int(time.time()))
    sig = hmac.new(key.encode(), signing_message(ip, ts), hashlib.sha256).hexdigest()
    return [
        ("x-resqnet-login-ip", ip),
        ("x-resqnet-login-timestamp", ts),
        ("x-resqnet-login-signature", sig),
    ]


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("RESQNET_LOGIN_PROXY_HMAC_KEY", SECRET)
    monkeypatch.delenv("RESQNET_REQUIRE_SIGNED_LOGIN_PROXY", raising=False)


def assert_status(req, status):
    with pytest.raises(HTTPException) as error:
        get_login_client_ip(req)
    assert error.value.status_code == status


def test_legacy_socket_fallback_without_headers():
    assert get_login_client_ip(request()) == "192.0.2.100"


def test_spoofed_forwarding_header_never_changes_socket_ip():
    assert get_login_client_ip(request([("X-Forwarded-For", "198.51.100.7")])) == "192.0.2.100"


def test_signed_ip_accepted(monkeypatch):
    monkeypatch.setenv("RESQNET_REQUIRE_SIGNED_LOGIN_PROXY", "1")
    assert get_login_client_ip(request(signed_headers())) == "203.0.113.21"


def test_valid_signature_accepted_during_transition():
    assert get_login_client_ip(request(signed_headers())) == "203.0.113.21"


def test_require_signed_rejects_direct_render_request(monkeypatch):
    monkeypatch.setenv("RESQNET_REQUIRE_SIGNED_LOGIN_PROXY", "1")
    assert_status(request(), 403)


@pytest.mark.parametrize("missing", range(3))
def test_partial_signatures_denied(missing):
    h = signed_headers()
    h.pop(missing)
    assert_status(request(h), 403)


def test_wrong_signature_denied():
    assert_status(request(signed_headers(key="wrong-" + "x" * 48)), 403)


def test_duplicate_header_denied():
    h = signed_headers() + [("x-resqnet-login-ip", "198.51.100.23")]
    assert_status(request(h), 403)


def test_invalid_signed_ip_denied():
    h = signed_headers(ip="not-an-ip")
    assert_status(request(h), 403)


def test_noncanonical_signed_ip_denied():
    h = signed_headers(ip="2001:0db8::1")
    assert_status(request(h), 403)


@pytest.mark.parametrize("age", [-121, 121])
def test_expired_and_future_signature_denied(age):
    assert_status(request(signed_headers(timestamp=int(time.time()) + age)), 403)


def test_missing_hmac_key_fails_closed(monkeypatch):
    monkeypatch.delenv("RESQNET_LOGIN_PROXY_HMAC_KEY")
    assert_status(request(signed_headers()), 503)


def test_missing_hmac_key_is_ok_before_activation(monkeypatch):
    monkeypatch.delenv("RESQNET_LOGIN_PROXY_HMAC_KEY")
    assert get_login_client_ip(request()) == "192.0.2.100"


def test_invalid_enforcement_flag_fails_closed(monkeypatch):
    monkeypatch.setenv("RESQNET_REQUIRE_SIGNED_LOGIN_PROXY", "garbage")
    assert_status(request(), 503)


def test_no_peer_fails_closed():
    assert_status(request(peer=None), 503)


def test_invalid_peer_fails_closed():
    assert_status(request(peer="not-an-ip"), 503)


def test_signed_ipv6_support():
    assert get_login_client_ip(request(signed_headers(ip="2001:db8::123"))) == "2001:db8::123"


def test_timestamp_format_denied():
    h = signed_headers()
    h[1] = ("x-resqnet-login-timestamp", "1e10")
    assert_status(request(h), 403)
