"""Shared rate limiter + real client-IP resolution.

One process-wide ``Limiter`` is imported by ``api/main.py`` and every route
module that needs an endpoint limit, so test/dev app wiring and production
workers all agree on the same storage backend and key function.

Client IP resolution:
  * Forwarding headers (``X-Forwarded-For`` / ``X-Real-IP``) are honoured ONLY
    when the immediate TCP peer (``request.client.host``) is inside
    ``settings.trusted_proxies``. A direct client can therefore never spoof its
    own IP by sending a header.
  * Inside a trusted proxy chain, ``X-Forwarded-For`` is walked right-to-left:
    each hop that is itself a trusted proxy is skipped; the first untrusted hop
    is the real client. Malformed hops stop the walk and fall back to the last
    trusted hop (normally the peer proxy).
  * If no forwarding header is present (or all of it is malformed), the peer
    IP is used. Missing client info yields the literal ``"unknown"`` so a rate
    limit bucket still exists.

Production note: the VPS nginx must forward the client chain, e.g.
``proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`` and/or
``proxy_set_header X-Real-IP $remote_addr;``, and its own IP/CIDR must be
listed in ``TRUSTED_PROXIES``. Without that every request keys on the proxy
IP and all users share one bucket.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache

from slowapi import Limiter

from api.core.config import settings

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _parse_ip(raw: str | None) -> IPAddress | None:
    """Parse an IP from a header value (tolerates whitespace, brackets, :port)."""
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return None
        value = value[1:end]
    elif value.count(":") == 1 and "." in value:
        # IPv4 with a port suffix, e.g. "203.0.113.9:12345"
        value = value.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    # Normalise ::ffff:1.2.3.4 to its IPv4 form so IPv4 allowlists still match.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


@lru_cache(maxsize=32)
def parse_trusted_proxies(raw: str) -> tuple[IPNetwork, ...]:
    """Parse comma-separated IP/CIDR entries into network objects.

    Invalid entries are ignored (fail closed: only valid configured proxies
    are trusted).
    """
    nets: list[IPNetwork] = []
    for part in (raw or "").split(","):
        item = part.strip()
        if not item:
            continue
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            continue
    return tuple(nets)


def _is_trusted(ip: IPAddress, nets: tuple[IPNetwork, ...]) -> bool:
    for net in nets:
        try:
            if ip in net:
                return True
        except TypeError:
            continue
    return False


def _header_value(request, name: str) -> str | None:
    headers = getattr(request, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except Exception:
        value = None
    if value is not None:
        return value
    try:
        for key, val in headers.items():
            if str(key).lower() == name:
                return val
    except Exception:
        pass
    return None


def get_client_ip(request) -> str:
    """Resolve the real client IP, trusting forwarding headers only from proxies."""
    client = getattr(request, "client", None)
    peer_raw = getattr(client, "host", None) if client is not None else None
    peer = _parse_ip(peer_raw)
    if peer is None:
        return str(peer_raw).strip() if peer_raw else "unknown"

    trusted = parse_trusted_proxies(settings.trusted_proxies or "")
    if not _is_trusted(peer, trusted):
        return str(peer)

    forwarded = _header_value(request, "x-forwarded-for")
    if forwarded:
        hops = [h.strip() for h in str(forwarded).split(",") if h.strip()]
        current = peer
        for raw_hop in reversed(hops):
            hop = _parse_ip(raw_hop)
            if hop is None:
                # Malformed entry — stop and attribute to the last trusted hop.
                break
            if not _is_trusted(hop, trusted):
                return str(hop)
            current = hop
        return str(current)

    real_ip = _header_value(request, "x-real-ip")
    if real_ip:
        parsed = _parse_ip(real_ip)
        if parsed is not None:
            return str(parsed)

    return str(peer)


def build_limiter(storage_uri: str | None = None) -> Limiter:
    """Construct a limiter; exposed so tests can build a memory:// instance."""
    uri = (
        storage_uri
        if storage_uri is not None
        else (settings.rate_limit_storage_uri or settings.redis_url)
    )
    return Limiter(
        key_func=get_client_ip,
        default_limits=[],
        storage_uri=uri,
        # Fail open (limits library logs storage errors) rather than locking
        # every user out of login if Redis is momentarily unavailable.
        swallow_errors=True,
    )


# Single shared instance imported by main/auth/mfa.
limiter = build_limiter()
