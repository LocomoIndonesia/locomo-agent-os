"""cli/pack_registry.py — Generic Dynamic Capability-Based Pack Registry (L0/L1/L4).

Discovers optional Locomo expansion packs by scanning `<packs_dir>/*/manifest.json`
(default `~/.locomo.agent/packs`, overridable via `LOCOMO_PACKS_DIR`).
Consumers resolve providers purely by **capability** (e.g. `"graph.ast_parse"`,
`"ui.present"`, `"db.inspect"`, `"web.crawl"`, `"verify.run"`), never by hardcoded
pack folder names.
"""
from __future__ import annotations

import importlib
import json
import os
import platform
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_REQUIRED_MANIFEST_KEYS = (
    "manifest_version",
    "pack_id",
    "pack_version",
    "layer",
    "capabilities",
    "entrypoint",
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass
class DiscoveredPack:
    pack_id: str
    pack_version: str
    layer: str
    capabilities: Tuple[str, ...]
    entrypoint: str
    pack_dir: Path
    enabled: bool = True
    priority: int = 0
    healthcheck: Optional[str] = None
    lockfile: Optional[str] = None
    min_python: Optional[str] = None
    supported_extensions: Tuple[str, ...] = ()
    raw_manifest: Dict[str, Any] = field(default_factory=dict)

    def to_summary(self) -> Dict[str, Any]:
        return {
            "pack_id": self.pack_id,
            "pack_version": self.pack_version,
            "layer": self.layer,
            "enabled": self.enabled,
            "priority": self.priority,
            "capabilities": list(self.capabilities),
            "supported_extensions": list(self.supported_extensions),
            "pack_dir": str(self.pack_dir),
            "entrypoint": self.entrypoint,
            "healthcheck": self.healthcheck,
            "lockfile": self.lockfile,
        }


def get_packs_root(packs_dir: Optional[Path] = None) -> Path:
    if packs_dir is not None:
        return packs_dir.expanduser()
    env_dir = os.getenv("LOCOMO_PACKS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".locomo.agent" / "packs"


def _detect_platform_tag() -> str:
    machine = platform.machine().lower()
    is_arm64 = machine in {"arm64", "aarch64"}
    if sys.platform.startswith("win"):
        return "win_arm64" if is_arm64 else "win_amd64"
    if sys.platform == "darwin":
        return "macosx_arm64" if is_arm64 else "macosx_x86_64"
    return "manylinux_2_17_aarch64" if is_arm64 else "manylinux_2_17_x86_64"


def _parse_version_tuple(raw: Optional[str]) -> Optional[Tuple[int, ...]]:
    if not raw:
        return None
    parts: List[int] = []
    for token in str(raw).strip().split("."):
        if token.isdigit():
            parts.append(int(token))
        else:
            break
    return tuple(parts) if parts else None


def _python_compatible(min_python: Optional[str]) -> bool:
    req = _parse_version_tuple(min_python)
    if not req:
        return True
    cur = (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    return cur[: len(req)] >= req


def _safe_within(root: Path, candidate: Path) -> bool:
    try:
        resolved_root = root.resolve(strict=True)
        resolved_target = candidate.resolve(strict=True)
        resolved_target.relative_to(resolved_root)
        return True
    except (OSError, ValueError):
        return False


def _load_manifest_from_dir(pack_dir: Path) -> Optional[DiscoveredPack]:
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file() or not _safe_within(pack_dir, manifest_path):
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if any(not data.get(k) for k in _REQUIRED_MANIFEST_KEYS):
        return None
    caps = data.get("capabilities")
    if not isinstance(caps, list) or not all(isinstance(c, str) and c.strip() for c in caps):
        return None
    exts = data.get("supported_extensions") or []
    if not isinstance(exts, list):
        exts = []
    try:
        priority = int(data.get("priority", 0))
    except (TypeError, ValueError):
        priority = 0

    return DiscoveredPack(
        pack_id=str(data["pack_id"]).strip(),
        pack_version=str(data["pack_version"]).strip(),
        layer=str(data["layer"]).strip(),
        capabilities=tuple(c.strip() for c in caps),
        entrypoint=str(data["entrypoint"]).strip(),
        pack_dir=pack_dir,
        enabled=bool(data.get("enabled", True)),
        priority=priority,
        healthcheck=str(data["healthcheck"]).strip() if data.get("healthcheck") else None,
        lockfile=str(data["lockfile"]).strip() if data.get("lockfile") else None,
        min_python=str(data["min_python"]).strip() if data.get("min_python") else None,
        supported_extensions=tuple(str(e).lower() for e in exts if isinstance(e, str)),
        raw_manifest=data,
    )


def discover_packs(
    packs_dir: Optional[Path] = None,
    include_disabled: bool = False,
) -> List[DiscoveredPack]:
    """Dynamically scan `<packs_dir>/*/manifest.json` sorted by priority descending."""
    root = get_packs_root(packs_dir)
    if not root.is_dir():
        return []
    found: List[DiscoveredPack] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        pack = _load_manifest_from_dir(child)
        if pack is None:
            continue
        if not include_disabled and not pack.enabled:
            continue
        if not _python_compatible(pack.min_python):
            continue
        found.append(pack)
    found.sort(key=lambda p: (-p.priority, p.pack_id))
    return found


def _is_world_writable(path: Path) -> bool:
    if os.name == "nt":
        return False
    try:
        return bool(path.stat().st_mode & 0o002)
    except OSError:
        return True


def _inject_pack_paths(pack_dir: Path) -> None:
    if _is_world_writable(pack_dir):
        return
    for rel in ("lib", "src"):
        candidate = pack_dir / rel
        if candidate.is_dir() and _safe_within(pack_dir, candidate) and not _is_world_writable(candidate):
            resolved = str(candidate.resolve())
            if resolved not in sys.path:
                sys.path.append(resolved)


def _import_target(pack: DiscoveredPack, spec: str) -> Optional[Callable[..., Any]]:
    if ":" not in spec:
        return None
    mod_name, attr_name = spec.split(":", 1)
    if not mod_name.strip() or not attr_name.strip():
        return None
    _inject_pack_paths(pack.pack_dir)
    try:
        mod = importlib.import_module(mod_name.strip())
        fn = getattr(mod, attr_name.strip(), None)
        return fn if callable(fn) else None
    except Exception:
        return None


def load_entrypoint(pack: DiscoveredPack) -> Optional[Callable[..., Any]]:
    """Dynamically import and return the callable declared in `manifest.entrypoint`."""
    return _import_target(pack, pack.entrypoint)


def run_healthcheck(pack: DiscoveredPack) -> Dict[str, Any]:
    """Execute optional `manifest.healthcheck` callable; defaults to ok=True if omitted."""
    if not pack.healthcheck:
        return {"ok": True, "pack_id": pack.pack_id, "healthcheck": "none"}
    fn = _import_target(pack, pack.healthcheck)
    if fn is None:
        return {"ok": False, "pack_id": pack.pack_id, "error": f"Unimportable healthcheck: {pack.healthcheck}"}
    try:
        res = fn(pack.pack_dir)
        if isinstance(res, dict):
            return res
        return {"ok": bool(res), "pack_id": pack.pack_id}
    except Exception as exc:
        return {"ok": False, "pack_id": pack.pack_id, "error": str(exc)}


def resolve_capability(
    capability: str,
    ext: Optional[str] = None,
    packs_dir: Optional[Path] = None,
    verify_health: bool = True,
) -> Optional[DiscoveredPack]:
    """Find the highest-priority enabled pack declaring `capability` (zero hardcoding)."""
    ext_low = ext.lower() if ext else None
    for pack in discover_packs(packs_dir=packs_dir, include_disabled=False):
        if capability not in pack.capabilities:
            continue
        if ext_low and pack.supported_extensions and ext_low not in pack.supported_extensions:
            continue
        if _is_world_writable(pack.pack_dir):
            continue
        lock_res = verify_pack_lockfile(pack)
        if not lock_res.get("ok", False):
            continue
        if verify_health:
            hc = run_healthcheck(pack)
            if not hc.get("ok", False):
                continue
        return pack
    return None


def verify_pack_lockfile(pack: DiscoveredPack) -> Dict[str, Any]:
    """Validate structure and SHA-256 format of a pack's lockfile metadata."""
    if not pack.lockfile:
        return {"ok": True, "pack_id": pack.pack_id, "lockfile": None, "status": "not_declared"}
    if os.path.isabs(pack.lockfile) or ".." in Path(pack.lockfile).parts:
        return {"ok": False, "pack_id": pack.pack_id, "error": f"Unsafe lockfile path: {pack.lockfile!r}"}
    lock_path = pack.pack_dir / pack.lockfile
    if not lock_path.is_file() or not _safe_within(pack.pack_dir, lock_path):
        return {"ok": False, "pack_id": pack.pack_id, "error": f"Lockfile missing: {pack.lockfile}"}
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "pack_id": pack.pack_id, "error": f"Invalid JSON lockfile: {exc}"}
    lock_pack_id = data.get("pack_id")
    if lock_pack_id and str(lock_pack_id) != pack.pack_id:
        return {"ok": False, "pack_id": pack.pack_id, "error": f"pack_id mismatch: {lock_pack_id!r}"}
    plat = _detect_platform_tag()
    plat_map = data.get("platforms", {}).get(plat)
    if not isinstance(plat_map, dict):
        return {"ok": False, "pack_id": pack.pack_id, "platform": plat, "error": f"Platform {plat!r} not in lockfile"}
    bad_hashes = []
    unpinned = []
    for pkg, spec in sorted(plat_map.items()):
        if not isinstance(spec, dict):
            bad_hashes.append(pkg)
            continue
        sha = str(spec.get("sha256") or "").strip().lower()
        if not sha:
            unpinned.append(pkg)
        elif not _SHA256_RE.match(sha):
            bad_hashes.append(pkg)
    if bad_hashes:
        return {"ok": False, "pack_id": pack.pack_id, "platform": plat, "error": f"Invalid SHA-256 format: {bad_hashes}"}
    return {
        "ok": True,
        "pack_id": pack.pack_id,
        "platform": plat,
        "lockfile": str(lock_path),
        "unpinned": unpinned,
        "status": "unpinned_template" if unpinned else "pinned",
    }
