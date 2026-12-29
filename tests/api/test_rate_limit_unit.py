"""Pure tests for the shared rate limiter + trusted-proxy client IP parsing."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Request
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from api.core.config import Settings, settings
from api.core.rate_limit import (
    build_limiter,
    get_client_ip,
    parse_trusted_proxies,
)


def _req(peer: str | None, headers: dict[str, str] | None = None):
    client = SimpleNamespace(host=peer) if peer is not None else None
    return SimpleNamespace(client=client, headers=headers or {})


def _ip(monkeypatch, *, peer, headers=None, trusted):
    monkeypatch.setattr(settings, "trusted_proxies", trusted)
    return get_client_ip(_req(peer, headers))


# ── client IP resolution matrix ───────────────────────────────────────────────

def test_direct_client_spoofed_forwarded_header_ignored(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="203.0.113.7",
        headers={"x-forwarded-for": "1.2.3.4", "x-real-ip": "5.6.7.8"},
        trusted="",
    ) == "203.0.113.7"


def test_untrusted_peer_never_honours_xff_even_with_configured_proxies(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="203.0.113.7",
        headers={"x-forwarded-for": "1.2.3.4"},
        trusted="10.0.0.0/8",
    ) == "203.0.113.7"


def test_trusted_proxy_uses_rightmost_xff(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "198.51.100.23, 203.0.113.9"},
        trusted="10.0.0.0/8",
    ) == "203.0.113.9"


def test_trusted_proxy_multi_hop_walks_past_trusted_hops(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "196.0.0.1, 10.2.3.4, 203.0.113.9, 10.1.1.1"},
        trusted="10.0.0.0/8",
    ) == "203.0.113.9"


def test_trusted_proxy_all_hops_trusted_returns_leftmost(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "10.9.9.9, 10.2.3.4"},
        trusted="10.0.0.0/8",
    ) == "10.9.9.9"


def test_trusted_proxy_whitespace_handled(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "  198.51.100.23 ,  203.0.113.9  "},
        trusted="10.0.0.0/8",
    ) == "203.0.113.9"


def test_ipv6_peer_and_forwarded_client(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="fc00::10",
        headers={"x-forwarded-for": "2001:db8::1"},
        trusted="fc00::/7",
    ) == "2001:db8::1"


def test_ipv6_loopback_cidr_and_bracketed_forwarded(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="::1",
        headers={"x-forwarded-for": "[2001:db8::5]:443"},
        trusted="::1/128",
    ) == "2001:db8::5"


def test_ipv4_forwarded_with_port_stripped(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "203.0.113.9:5555"},
        trusted="10.0.0.0/8",
    ) == "203.0.113.9"


def test_ipv4_mapped_ipv6_normalized(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="::ffff:10.0.0.5",
        headers={"x-forwarded-for": "203.0.113.9"},
        trusted="10.0.0.0/8",
    ) == "203.0.113.9"


def test_malformed_xff_falls_back_to_last_trusted_peer(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "203.0.113.9, not-an-ip"},
        trusted="10.0.0.0/8",
    ) == "10.0.0.5"


def test_malformed_only_xff_falls_back_to_peer(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-forwarded-for": "not-an-ip"},
        trusted="10.0.0.0/8",
    ) == "10.0.0.5"


def test_x_real_ip_used_when_trusted_and_no_xff(monkeypatch):
    assert _ip(
        monkeypatch,
        peer="10.0.0.5",
        headers={"x-real-ip": "203.0.113.42"},
        trusted="10.0.0.0/8",
    ) == "203.0.113.42"


def test_missing_client_returns_unknown(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxies", "10.0.0.0/8")
    req = SimpleNamespace(client=None, headers={"x-forwarded-for": "1.2.3.4"})
    assert get_client_ip(req) == "unknown"


def test_trusted_proxies_parser_ignores_invalid_entries():
    nets = parse_trusted_proxies("10.0.0.0/8, bogus, 192.168.1.5, , ::1")
    assert len(nets) == 3
    assert parse_trusted_proxies("") == ()


def test_settings_default_rate_limit_storage_uri_to_redis_url():
    s = Settings(
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        redis_url="redis://localhost:6379/0",
        secret_key="test-secret",
    )
    assert s.rate_limit_storage_uri == "redis://localhost:6379/0"
    assert s.trusted_proxies == ""

    s2 = Settings(
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        redis_url="redis://localhost:6379/0",
        secret_key="test-secret",
        rate_limit_storage_uri="memory://",
    )
    assert s2.rate_limit_storage_uri == "memory://"


# ── singleton wiring ──────────────────────────────────────────────────────────

def test_single_shared_limiter_identity():
    from api.core import rate_limit
    from api.main import app, limiter as main_limiter
    from api.routes.v1.auth import _limiter as auth_limiter
    from api.routes.v1.mfa import _limiter as mfa_limiter

    assert main_limiter is rate_limit.limiter
    assert auth_limiter is rate_limit.limiter
    assert mfa_limiter is rate_limit.limiter
    assert app.state.limiter is rate_limit.limiter


# ── memory:// 429 isolation in a tiny FastAPI app ─────────────────────────────

def _build_test_app(limiter) -> FastAPI:
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    @app.get("/ping")
    @limiter.limit("2/minute")
    async def ping(request: Request):
        return {"ok": True}

    return app


@pytest.mark.asyncio
async def test_memory_limiter_429_isolation_between_client_ips(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxies", "")
    app = _build_test_app(build_limiter("memory://"))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.10", 1234)),
        base_url="http://test",
    ) as client_a, httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.11", 1234)),
        base_url="http://test",
    ) as client_b:
        assert (await client_a.get("/ping")).status_code == 200
        assert (await client_a.get("/ping")).status_code == 200
        assert (await client_a.get("/ping")).status_code == 429
        # Different client IP has its own bucket.
        assert (await client_b.get("/ping")).status_code == 200


@pytest.mark.asyncio
async def test_shared_key_func_ignores_spoofed_xff_on_direct_request(monkeypatch):
    # Direct clients (peer not in trusted_proxies) rotating X-Forwarded-For
    # must still hit the same bucket keyed on the peer address.
    monkeypatch.setattr(settings, "trusted_proxies", "")
    app = _build_test_app(build_limiter("memory://"))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.10", 1234)),
        base_url="http://test",
    ) as client:
        assert (await client.get("/ping", headers={"X-Forwarded-For": "1.1.1.1"})).status_code == 200
        assert (await client.get("/ping", headers={"X-Forwarded-For": "2.2.2.2"})).status_code == 200
        assert (await client.get("/ping", headers={"X-Forwarded-For": "3.3.3.3"})).status_code == 429
