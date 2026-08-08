"""URL safety helpers for server-side fetch paths (reader / browser).

Blocks loopback, private, link-local, and other non-global destinations so
agent/API callers cannot use the backend as an SSRF oracle.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeUrlError(ValueError):
    """Raised when a URL is not safe for server-side fetch."""


def _host_blocked_literally(host: str) -> bool:
    lowered = host.strip("[]").lower().rstrip(".")
    if lowered in {"localhost", "metadata.google.internal"}:
        return True
    if lowered.endswith(".localhost") or lowered.endswith(".local"):
        return True
    return False


def assert_safe_public_http_url(url: str) -> str:
    """Validate *url* is http(s) and resolves only to publicly routable addresses.

    Returns the original URL on success; raises ``UnsafeUrlError`` otherwise.
    DNS is resolved at check time (TOCTOU remains; this is a best-effort gate).
    """
    raw = (url or "").strip()
    if not raw:
        raise UnsafeUrlError("A non-empty URL is required.")

    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeUrlError("Only http and https URLs are allowed.")
    host = parsed.hostname
    if not host:
        raise UnsafeUrlError("URL must include a host.")
    if _host_blocked_literally(host):
        raise UnsafeUrlError(f"Blocked host: {host}")

    # Literal IP in the URL — check without DNS.
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None and not literal.is_global:
        raise UnsafeUrlError(f"Blocked non-public address: {host}")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"Cannot resolve host {host!r}: {exc}") from exc

    if not infos:
        raise UnsafeUrlError(f"Cannot resolve host {host!r}")

    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError as exc:
            raise UnsafeUrlError(f"Invalid resolved address: {addr}") from exc
        if not ip.is_global:
            raise UnsafeUrlError(
                f"URL resolves to a non-public address ({ip}); blocked for SSRF safety."
            )

    return raw
