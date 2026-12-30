"""core/http_client.py — Shared httpx factory with SSRF DNS-to-IP validation."""
from __future__ import annotations

import ipaddress
import socket
from typing import Optional
from urllib.parse import urlsplit

import httpx

_BLOCKED_EXACT_IPS = {
    ipaddress.ip_address("169.254.169.254"),  # Cloud metadata
    ipaddress.ip_address("0.0.0.0"),
}


def validate_and_resolve_url(url: str, *, allow_private: bool = False) -> str:
    """Validate URL scheme/host and reject blocked metadata/link-local/multicast IPs.

    Returns the first validated resolved IP address string.
    """
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: '{parsed.scheme}'")
    host = parsed.hostname
    if not host:
        raise ValueError("URL is missing hostname.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Failed to resolve host '{host}': {exc}") from exc

    if not infos:
        raise ValueError(f"No IP addresses resolved for host '{host}'.")

    first_ip = None
    for info in infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if ip_obj in _BLOCKED_EXACT_IPS or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
            raise PermissionError(f"Blocked SSRF target IP '{ip_str}' for host '{host}'.")
        if not allow_private and (ip_obj.is_private or ip_obj.is_loopback):
            raise PermissionError(f"Blocked private/loopback IP '{ip_str}' for host '{host}'.")
        if first_ip is None:
            first_ip = ip_str
    return first_ip or ""


def create_safe_httpx_client(
    *,
    timeout: float = 15.0,
    follow_redirects: bool = False,
    limits: Optional[httpx.Limits] = None,
) -> httpx.Client:
    """Return a configured httpx.Client with redirects disabled by default (SSRF-safe)."""
    return httpx.Client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        limits=limits or httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )
