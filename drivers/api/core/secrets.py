"""core/secrets.py — Unified zero-plaintext secret resolver (AD-017).

Supports:
  - `env:<VAR_NAME>` (reads environment variable)
  - `file_0600:<path>` (reads chmod 0600 regular file, rejects symlinks)
  - `lkl://...` (symbolic handle — resolved strictly via `locomo.keylocker` courier, never locally)
"""
from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Optional


def resolve_secret_ref(ref: str, *, allow_empty: bool = True) -> Optional[str]:
    """Resolve `env:` or `file_0600:` secret references safely. Never resolves `lkl://`."""
    raw = (ref or "").strip()
    if not raw:
        return "" if allow_empty else None

    if raw.startswith("lkl://"):
        raise PermissionError("Symbolic handle 'lkl://' must be resolved through locomo.keylocker courier.")

    if raw.startswith("env:"):
        var_name = raw[4:].strip()
        if not var_name:
            raise ValueError("Empty environment variable name in env: reference.")
        val = os.getenv(var_name, "")
        if not val and not allow_empty:
            raise KeyError(f"Secret environment variable '{var_name}' is not set.")
        return val

    if raw.startswith("file_0600:"):
        file_path = Path(raw[10:].strip()).expanduser()
        if file_path.is_symlink():
            raise PermissionError(f"Refusing symlink secret file: {file_path}")
        if not file_path.is_file():
            raise FileNotFoundError(f"Secret file not found: {file_path}")
        mode = stat.S_IMODE(file_path.stat().st_mode)
        if mode & 0o077:
            raise PermissionError(f"Secret file '{file_path}' must have mode 0600 (got {oct(mode)}).")
        return file_path.read_text(encoding="utf-8").strip()

    raise ValueError(f"Unsupported secret reference scheme: {raw.split(':', 1)[0]}")


def get_env_secret(var_name: str, default: str = "") -> str:
    return resolve_secret_ref(f"env:{var_name}", allow_empty=True) or default
