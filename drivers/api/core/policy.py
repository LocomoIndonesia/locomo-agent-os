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
import threading
import time
from collections import defaultdict, deque
from typing import Any, Optional
from urllib.parse import urlparse

from core.dlp import SECRET_PATTERNS

ENV_REF_RE = re.compile(r"^env:[A-Z_][A-Z0-9_]{2,127}$")
FILE_REF_RE = re.compile(r"^file:/[A-Za-z0-9._/\-]{2,190}$")
OAUTH_REF_RE = re.compile(r"^oauth2:[A-Za-z0-9._\-]{2,120}$")

ALLOWED_SCHEMES = frozenset({"http", "https"})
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
        pass
    if parsed.username or parsed.password:
        raise PolicyViolation(
            "URL_CREDENTIALS_FORBIDDEN",
            "Dilarang menyertakan username:password di dalam base_url.",
        )
    return raw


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
