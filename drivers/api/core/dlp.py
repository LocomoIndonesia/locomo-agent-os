"""Fail-Safe DLP Secret Scrubber for Locomo Agent OS (AD-017).

Prevents accidental persistence of plaintext credentials, API keys, PEM keys,
or KeyLocker capability tokens into changelog.md, error-traces.log,
cognitive_memories, or MCP tool_usage_log.
"""

from __future__ import annotations

import re
from typing import Any

DLP_REDACTED = "[REDACTED:DLP]"

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
        re.MULTILINE,
    ),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bsk-(?:proj-|live-|test-|or-v1-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\blkl_(?:tok|sess)_[A-Za-z0-9._-]{12,}\b"),
    re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|amqp)://[^:\s/@]+:[^@\s]+@[^\s]+"),
    re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)[^\s\"']+"),
)

SENSITIVE_ARG_KEYS = frozenset(
    {
        "keylocker_token",
        "token",
        "password",
        "passphrase",
        "secret",
        "api_key",
        "private_key",
        "authorization",
    }
)


def scrub_dlp_text(text: str) -> str:
    """Scrub high-confidence secret patterns from text before persistence."""
    if not text:
        return text
    out = text
    for pat in SECRET_PATTERNS:
        if pat.groups == 1:
            out = pat.sub(rf"\1{DLP_REDACTED}", out)
        else:
            out = pat.sub(DLP_REDACTED, out)
    return out


def scrub_mcp_args_for_log(args: dict[str, Any]) -> dict[str, str]:
    """Sanitize MCP call arguments before writing to tool_usage_log or live_stream."""
    safe: dict[str, str] = {}
    for k, v in args.items():
        if k == "project_code":
            continue
        kl = str(k).lower()
        if any(bad in kl for bad in SENSITIVE_ARG_KEYS):
            safe[str(k)] = DLP_REDACTED
        else:
            safe[str(k)] = scrub_dlp_text(str(v))[:160]
    return safe
