"""Deterministic Policy-as-Code Governance Engine for Locomo Agent OS v12.5.0 (AD-018).

Enforces non-prompt security invariants at the kernel boundary:
- Zero plaintext secrets in `auth_ref` (AD-017 alignment)
- Cloud metadata SSRF blocking on service base URLs
- Zero-bleed project-to-service & tool allowlist/denylist authorization
- Lightweight per-minute sliding-window rate limiting per (project_code, service_slug)
"""

from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
from collections import defaultdict, deque
from typing import Any, Optional
from urllib.parse import urlparse

from core.dlp import SECRET_PATTERNS

ENV_REF_RE = re.compile(r"^env:[A-Z_][A-Z0-9_]{2,127}$")
FILE_REF_RE = re.compile(r"^file:/[A-Za-z0-9._/\-]{2,190}$")
OAUTH_REF_RE = re.compile(r"^oauth2:[A-Za-z0-9._\-]{2,120}$")
ENDPOINT_PATH_RE = re.compile(r"^/[A-Za-z0-9._/\-]{0,199}$")
HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9\-]{1,64}$")

ALLOWED_SCHEMES = frozenset({"http", "https"})
BLOCKED_AUTH_HEADERS = frozenset(
    {"host", "content-length", "transfer-encoding", "connection", "cookie", "set-cookie", "origin", "referer"}
)
BLOCKED_METADATA_HOSTS = frozenset(
    {
        "169.254.169.254",
        "metadata.google.internal",
        "metadata.goog",
        "100.100.100.200",
    }
)


class PolicyViolation(ValueError):
    """Raised when a deterministic kernel policy check denies an operation."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def validate_auth_ref(auth_mode: str, auth_ref: Optional[str]) -> Optional[str]:
    """Strictly reject plaintext tokens in `os_service_registry.auth_ref` (AD-017)."""
    if auth_mode == "none":
        return None
    if not auth_ref or not auth_ref.strip():
        raise PolicyViolation(
            "AUTH_REF_REQUIRED",
            f"auth_ref wajib diisi untuk auth_mode='{auth_mode}' (contoh: env:LOCOMO_SVC_TOKEN).",
        )
    ref = auth_ref.strip()
    for pat in SECRET_PATTERNS:
        if pat.search(ref):
            raise PolicyViolation(
                "PLAINTEXT_SECRET_REJECTED",
                "auth_ref terdeteksi mengandung secret/token plaintext. Simpan hanya referensi env:NAMA_VAR atau file:/path.",
            )

    if auth_mode in ("bearer_env_ref", "header_env_ref"):
        if not ENV_REF_RE.match(ref):
            raise PolicyViolation(
                "INVALID_ENV_REF",
                "auth_ref harus berformat 'env:UPPER_SNAKE_CASE' (tanpa nilai token).",
            )
    elif auth_mode == "file_0600_ref":
        if not FILE_REF_RE.match(ref) or ".." in ref:
            raise PolicyViolation(
                "INVALID_FILE_REF",
                "auth_ref harus berupa path absolut bersih berformat 'file:/abs/path'.",
            )
    elif auth_mode == "oauth2_pkce":
        if not OAUTH_REF_RE.match(ref):
            raise PolicyViolation(
                "INVALID_OAUTH_REF",
                "auth_ref harus berformat 'oauth2:<profile_id>'.",
            )
    else:
        raise PolicyViolation("INVALID_AUTH_MODE", f"auth_mode tidak didukung: {auth_mode}")
    return ref


def validate_service_base_url(base_url: str) -> str:
    """Validate base_url scheme and block cloud-metadata SSRF targets.

    Localhost and Docker bridge DNS names (e.g. `http://locomo-keylocker:8250`)
    are intentionally allowed for local-first OS service federation.
    """
    raw = (base_url or "").strip().rstrip("/")
    parsed = urlparse(raw)
    if parsed.scheme not in ALLOWED_SCHEMES or not parsed.hostname:
        raise PolicyViolation(
            "INVALID_SERVICE_URL",
            "base_url wajib menggunakan skema http:// atau https:// dengan hostname valid.",
        )
    host = parsed.hostname.lower()
    if host in BLOCKED_METADATA_HOSTS:
        raise PolicyViolation(
            "SSRF_METADATA_BLOCKED",
            f"Host metadata cloud '{host}' diblokir oleh policy keamanan.",
        )
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local:
            raise PolicyViolation(
                "SSRF_LINK_LOCAL_BLOCKED",
                f"Alamat link-local '{host}' diblokir oleh policy keamanan.",
            )
    except ValueError:
        # Non-IP hostname (e.g. Docker DNS name); validated further at connect time via DNS check.
        _ = host
    if parsed.username or parsed.password:
        raise PolicyViolation(
            "URL_CREDENTIALS_FORBIDDEN",
            "Dilarang menyertakan username:password di dalam base_url.",
        )
    return raw


def assert_resolved_host_safe(url: str) -> None:
    """Resolve DNS at connect time to defend against DNS rebinding to metadata/link-local IPs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host:
        raise PolicyViolation("INVALID_SERVICE_URL", "Hostname tidak valid.")
    if host in BLOCKED_METADATA_HOSTS:
        raise PolicyViolation("SSRF_METADATA_BLOCKED", f"Host metadata cloud '{host}' diblokir.")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError:
        # Let HTTP client report DNS/connection error naturally.
        return
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_link_local or ip_str in BLOCKED_METADATA_HOSTS:
                raise PolicyViolation(
                    "SSRF_DNS_REBIND_BLOCKED",
                    f"Hostname '{host}' resolve ke alamat link-local/metadata '{ip_str}' dan diblokir.",
                )
        except ValueError:
            continue


def validate_endpoint_path(path: Optional[str], field_name: str = "endpoint") -> str:
    """Ensure service sub-paths start with a single `/` and cannot hijack host or traverse."""
    clean = (path or "").strip()
    if not clean:
        return "/"
    if (
        not ENDPOINT_PATH_RE.match(clean)
        or clean.startswith("//")
        or ".." in clean
        or "@" in clean
        or "\\" in clean
    ):
        raise PolicyViolation(
            "INVALID_ENDPOINT_PATH",
            f"{field_name} harus diawali satu '/' dan bebas '..', '//', '@', spasi, atau karakter kontrol.",
        )
    return clean


def validate_auth_header(header_name: Optional[str], auth_prefix: Optional[str]) -> tuple[str, str]:
    """Reject CRLF header injection and forbidden transport headers."""
    hdr = (header_name or "Authorization").strip()
    if not HEADER_NAME_RE.match(hdr) or hdr.lower() in BLOCKED_AUTH_HEADERS:
        raise PolicyViolation(
            "INVALID_AUTH_HEADER",
            f"auth_header '{hdr}' tidak valid atau termasuk header terlarang.",
        )
    pfx = "Bearer " if auth_prefix is None else auth_prefix
    if any(ch in pfx for ch in ("\r", "\n", "\x00")) or len(pfx) > 32:
        raise PolicyViolation("INVALID_AUTH_PREFIX", "auth_prefix mengandung karakter kontrol terlarang.")
    return hdr, pfx


def check_tool_permission(
    original_tool_name: str,
    qualified_tool_name: str,
    allowed_tools: list[str],
    denied_tools: list[str],
) -> None:
    """Check whether a tool is allowed by a project-to-service binding."""
    candidates = {original_tool_name, qualified_tool_name}
    denied_set = {str(x).strip() for x in (denied_tools or [])}
    if "*" in denied_set or (candidates & denied_set):
        raise PolicyViolation(
            "TOOL_DENIED_BY_BINDING",
            f"Tool '{qualified_tool_name}' diblokir secara eksplisit oleh project binding.",
        )
    allowed_set = {str(x).strip() for x in (allowed_tools or [])}
    if not allowed_set:
        raise PolicyViolation(
            "TOOL_NOT_ALLOWED",
            f"Tidak ada tool yang diizinkan pada project binding untuk '{qualified_tool_name}'.",
        )
    if "*" not in allowed_set and not (candidates & allowed_set):
        raise PolicyViolation(
            "TOOL_NOT_ALLOWED",
            f"Tool '{qualified_tool_name}' tidak termasuk dalam allowlist project binding.",
        )


def check_service_security_policy(
    security_policy: Optional[dict[str, Any]],
    original_tool_name: str,
    qualified_tool_name: str,
) -> None:
    """Optional tool-level deny list inside the service's own security_policy JSON."""
    if not security_policy:
        return
    blocked = security_policy.get("blocked_tools") or []
    if original_tool_name in blocked or qualified_tool_name in blocked:
        raise PolicyViolation(
            "TOOL_BLOCKED_BY_SERVICE_POLICY",
            f"Tool '{qualified_tool_name}' diblokir oleh security_policy service.",
        )


class _SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit_per_min: int) -> bool:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._buckets[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max(1, limit_per_min):
                return False
            q.append(now)
            return True


rate_limiter = _SlidingWindowRateLimiter()
