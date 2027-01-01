#!/usr/bin/env python3
"""scripts/sync_project_agents.py — Fleet auditor & idempotent updater for `.locomo` and universal agent files.

Detects and (with `--apply`) fixes drift across all registered projects in Locomo Agent OS:
  1. Pointer drift: missing `.locomo` or outdated `os_version`, `bootstrap_version`, `gateway_url`, `template_hash`
  2. Version drift: marker `version=` mismatch against live Gateway `/health`
  3. Structural / instruction drift: bootstrap block hash changed even within the same OS version
  4. Behavior drift: missing bootstrap markers, missing `X-Agent-Name` or WSL2 SSoT guardrails, legacy Windows `docs/` path refs

Safe by default: runs in audit-only (`--dry-run`) mode unless `--apply` is passed.
Preserves all custom user rules outside `<!-- locomo-agent-os:bootstrap:start ... -->` / `end` markers.

Usage:
  python3 scripts/sync_project_agents.py                          # Audit all registered projects (dry-run)
  python3 scripts/sync_project_agents.py --project locomo-factory # Audit single project
  python3 scripts/sync_project_agents.py --apply                  # Apply updates across all reachable projects
  python3 scripts/sync_project_agents.py --json                   # Machine-readable audit report
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from cli import locomo as locomo_cli  # noqa: E402

_WIN_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$")
_LEGACY_BEHAVIOR_PATTERNS = (
    ("legacy_edge_execute", re.compile(r"/edge/execute\b")),
    ("legacy_qwen25_embed", re.compile(r"qwen2\.5:1\.5b")),
)


def _block_hash(text: str) -> str:
    norm = "\n".join(line.rstrip() for line in (text or "").strip().splitlines())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def _resolve_bearer_token() -> str:
    for var in ("LOCOMO_PRINCIPAL_TOKEN", "COGNITIVE_API_KEY", "LOCOMO_API_KEY"):
        val = os.getenv(var, "").strip()
        if val:
            return val
    env_file = Path(os.path.expanduser(os.getenv("LOCOMO_ENV_FILE", "~/.locomo.agent/drivers/.env")))
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s.startswith("COGNITIVE_API_KEY="):
                    return s.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


def _auth_headers() -> Dict[str, str]:
    headers = {"X-Agent-Name": "locomo-fleet-sync"}
    tok = _resolve_bearer_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def _get_json(url: str, timeout: int = 10) -> Any:
    req = urllib.request.Request(url, headers=_auth_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _win_to_mnt_path(win_path: str) -> Optional[str]:
    if not win_path:
        return None
    m = _WIN_DRIVE_RE.match(win_path.strip())
    if not m:
        return None
    drive = m.group(1).lower()
    rest = m.group(2).replace("\\", "/")
    return f"/mnt/{drive}/{rest}"


def _resolve_project_dir(proj: Dict[str, Any]) -> Tuple[Optional[str], str]:
    wsl_path = str(proj.get("wsl_path") or "").strip()
    win_path = str(proj.get("windows_path") or "").strip()
    if wsl_path and os.path.isdir(wsl_path):
        return wsl_path, "wsl"
    if win_path and os.name == "nt" and os.path.isdir(win_path):
        return win_path, "windows"
    mnt = _win_to_mnt_path(win_path)
    if mnt and os.path.isdir(mnt):
        return mnt, "windows_mnt"
    return None, "missing"


def _analyze_agent_file(
    fpath: Path,
    expected_block: str,
    expected_hash: str,
    expected_version: str,
) -> Dict[str, Any]:
    if not fpath.exists():
        return {"file": fpath.name, "exists": False, "status": "MISSING", "reasons": ["missing_file"]}

    content = fpath.read_text(encoding="utf-8", errors="ignore")
    reasons: List[str] = []
    match = locomo_cli.BOOTSTRAP_BLOCK_RE.search(content)
    marker_version: Optional[str] = None
    actual_hash: Optional[str] = None

    if not match:
        reasons.append("missing_bootstrap_markers")
    else:
        marker_version = (match.group(1) or "").strip() or None
        actual_block = match.group(0)
        actual_hash = _block_hash(actual_block)
        if marker_version != expected_version:
            reasons.append(f"version_drift({marker_version or 'none'}->{expected_version})")
        if actual_hash != expected_hash:
            reasons.append(f"template_drift({actual_hash}->{expected_hash})")

    for label, pattern in _LEGACY_BEHAVIOR_PATTERNS:
        if pattern.search(content):
            reasons.append(f"behavior:{label}")

    return {
        "file": fpath.name,
        "exists": True,
        "status": "DRIFT" if reasons else "OK",
        "marker_version": marker_version,
        "block_hash": actual_hash,
        "reasons": reasons,
    }


def _analyze_pointer(
    pointer_path: Path,
    project_code: str,
    gateway_url: str,
    expected_version: str,
    expected_hash: str,
    expected_hierarchy: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    data: Dict[str, Any] = {}
    reasons: List[str] = []
    if not pointer_path.exists():
        return {"exists": False, "status": "MISSING", "reasons": ["missing_pointer"]}, {}

    try:
        loaded = json.loads(pointer_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
        else:
            reasons.append("invalid_pointer_shape")
    except Exception:
        reasons.append("invalid_pointer_json")

    if data.get("project_code") != project_code:
        reasons.append(f"project_code_mismatch({data.get('project_code')}->{project_code})")
    if str(data.get("os_version") or "").strip() != expected_version:
        reasons.append(f"os_version_drift({data.get('os_version') or 'none'}->{expected_version})")
    if str(data.get("bootstrap_version") or "").strip() != expected_version:
        reasons.append(f"bootstrap_version_drift({data.get('bootstrap_version') or 'none'}->{expected_version})")
    if str(data.get("gateway_url") or "").rstrip("/") != gateway_url.rstrip("/"):
        reasons.append(f"gateway_url_drift({data.get('gateway_url') or 'none'}->{gateway_url})")
    if str(data.get("template_hash") or "").strip() != expected_hash:
        reasons.append(f"template_hash_drift({data.get('template_hash') or 'none'}->{expected_hash})")

    if isinstance(expected_hierarchy, dict):
        for key in ("project_role", "parent_project_code", "workspace_root"):
            if key in expected_hierarchy:
                exp_val = expected_hierarchy[key]
                cur_val = data.get(key)
                if key not in data or cur_val != exp_val:
                    reasons.append(f"hierarchy_drift({key}:{cur_val!r}->{exp_val!r})")
        if not isinstance(data.get("context_boundary"), dict):
            reasons.append("missing_context_boundary")

    return {
        "exists": True,
        "status": "DRIFT" if reasons else "OK",
        "os_version": data.get("os_version"),
        "bootstrap_version": data.get("bootstrap_version"),
        "template_hash": data.get("template_hash"),
        "reasons": reasons,
    }, data


def sync_single_project(
    proj: Dict[str, Any],
    *,
    gateway_url: str,
    gateway_version: str,
    apply: bool = False,
    create_all_agent_files: bool = False,
) -> Dict[str, Any]:
    code = str(proj.get("project_code") or "").strip()
    name = str(proj.get("project_name") or code).strip()
    wsl_path = str(proj.get("wsl_path") or "").strip()
    win_path = str(proj.get("windows_path") or "").strip()

    target_dir, path_source = _resolve_project_dir(proj)
    if not target_dir:
        return {
            "project_code": code,
            "status": "SKIPPED_MISSING_PATH",
            "path_source": path_source,
            "wsl_path": wsl_path,
            "windows_path": win_path,
            "pointer": None,
            "agent_files": [],
            "updated": [],
        }

    expected_block = locomo_cli.generate_agents_md_content(
        project_code=code,
        project_name=name,
        wsl_path=wsl_path or target_dir,
        windows_path=win_path,
        version=gateway_version,
    )
    expected_hash = _block_hash(expected_block)

    expected_hierarchy: Optional[Dict[str, Any]] = None
    if any(k in proj for k in ("project_role", "parent_project_code", "workspace_root")):
        expected_hierarchy = {
            "project_role": proj.get("project_role") or "standalone",
            "parent_project_code": proj.get("parent_project_code"),
            "workspace_root": proj.get("workspace_root"),
        }

    pointer_path = Path(target_dir) / ".locomo"
    pointer_report, pointer_data = _analyze_pointer(
        pointer_path, code, gateway_url, gateway_version, expected_hash, expected_hierarchy
    )

    agent_reports: List[Dict[str, Any]] = []
    for fname in locomo_cli.UNIVERSAL_AGENT_FILES:
        fpath = Path(target_dir) / fname
        if fname != "AGENTS.md" and not fpath.exists() and not create_all_agent_files:
            continue
        agent_reports.append(_analyze_agent_file(fpath, expected_block, expected_hash, gateway_version))

    updated: List[str] = []
    has_drift = pointer_report["status"] != "OK" or any(r["status"] != "OK" for r in agent_reports)

    if apply and has_drift:
        # 1. Update .locomo preserving all custom keys (e.g., custom context_boundary)
        if pointer_report["status"] != "OK":
            new_ptr = dict(pointer_data)
            new_ptr["project_code"] = code
            new_ptr.setdefault("project_name", name)
            if wsl_path:
                new_ptr.setdefault("wsl_path", wsl_path)
            if win_path:
                new_ptr.setdefault("windows_path", win_path)
            if isinstance(expected_hierarchy, dict):
                for key, val in expected_hierarchy.items():
                    new_ptr[key] = val
                if not isinstance(new_ptr.get("context_boundary"), dict):
                    new_ptr["context_boundary"] = dict(locomo_cli.DEFAULT_CONTEXT_BOUNDARY)
            new_ptr["gateway_url"] = gateway_url
            new_ptr["os_version"] = gateway_version
            new_ptr["bootstrap_version"] = gateway_version
            new_ptr["template_hash"] = expected_hash
            pointer_path.write_text(json.dumps(new_ptr, indent=2) + "\n", encoding="utf-8")
            updated.append(".locomo")

        # 2. Update AGENTS.md (ensure exists) and any existing/requested universal agent files
        needs_agent_update = [
            r["file"] for r in agent_reports if r["status"] in ("MISSING", "DRIFT") and any(
                not x.startswith("behavior:") for x in r["reasons"]
            )
        ]
        if needs_agent_update:
            for fname in needs_agent_update:
                fpath = Path(target_dir) / fname
                if fpath.exists():
                    existing = fpath.read_text(encoding="utf-8", errors="ignore")
                    match = locomo_cli.BOOTSTRAP_BLOCK_RE.search(existing)
                    if match:
                        pre = existing[: match.start()].rstrip()
                        post = existing[match.end() :].lstrip()
                        parts = [p for p in (pre, expected_block.strip(), post) if p]
                        new_content = "\n\n".join(parts) + "\n"
                    else:
                        new_content = existing.rstrip() + "\n\n" + expected_block.strip() + "\n"
                    if new_content != existing:
                        fpath.write_text(new_content, encoding="utf-8")
                        updated.append(fname)
                else:
                    fpath.write_text(expected_block.strip() + "\n", encoding="utf-8")
                    updated.append(fname)

    status = "UPDATED" if updated else ("DRIFT" if has_drift else "OK")
    return {
        "project_code": code,
        "target_dir": target_dir,
        "path_source": path_source,
        "status": status,
        "expected_version": gateway_version,
        "expected_hash": expected_hash,
        "pointer": pointer_report,
        "agent_files": agent_reports,
        "updated": updated,
    }


def _print_summary(reports: List[Dict[str, Any]], gateway_version: str, apply: bool) -> None:
    counts: Dict[str, int] = {}
    for r in reports:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    mode = "APPLY" if apply else "DRY-RUN"
    print(
        f"[fleet-sync] mode={mode} | gateway_version={gateway_version} | "
        f"total={len(reports)} | OK={counts.get('OK', 0)} | DRIFT={counts.get('DRIFT', 0)} | "
        f"UPDATED={counts.get('UPDATED', 0)} | SKIPPED={counts.get('SKIPPED_MISSING_PATH', 0)}",
        flush=True,
    )
    for r in reports:
        st = r["status"]
        if st == "OK":
            continue
        code = r["project_code"]
        if st == "SKIPPED_MISSING_PATH":
            print(f"  [SKIP] {code} (path not reachable: wsl={r.get('wsl_path') or '-'} win={r.get('windows_path') or '-'})")
            continue
        details: List[str] = []
        ptr = r.get("pointer") or {}
        if ptr.get("reasons"):
            details.append(f".locomo: {','.join(ptr['reasons'])}")
        for af in r.get("agent_files") or []:
            if af.get("reasons"):
                details.append(f"{af['file']}: {','.join(af['reasons'])}")
        upd = f" | updated={','.join(r['updated'])}" if r.get("updated") else ""
        print(f"  [{st}] {code} ({r['path_source']}): {' ; '.join(details)}{upd}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit and idempotently sync `.locomo` and universal agent files across all projects.")
    parser.add_argument("--gateway", default=os.getenv("LOCOMO_GATEWAY_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--project", default=None, help="Only inspect/sync a single project_code")
    parser.add_argument("--apply", action="store_true", help="Write updates (default is dry-run audit only)")
    parser.add_argument("--create-all-agent-files", action="store_true", help="Create missing CLAUDE.md/GEMINI.md/.cursorrules too (default: AGENTS.md + existing)")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report")
    args = parser.parse_args(argv)

    gw = args.gateway.rstrip("/")
    try:
        health = _get_json(f"{gw}/health", timeout=5)
        gateway_version = str(health.get("version") or "12.5.0").strip()
        proj_resp = _get_json(f"{gw}/projects", timeout=10)
        projects = proj_resp.get("projects") or []
    except urllib.error.HTTPError as exc:
        print(f"[ERROR] HTTP {exc.code}: {exc.read().decode('utf-8', errors='ignore')[:300]}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[ERROR] Gagal terhubung ke Gateway {gw}: {exc}", file=sys.stderr)
        return 1

    if args.project:
        projects = [p for p in projects if str(p.get("project_code") or "") == args.project]
        if not projects:
            print(f"[ERROR] Project '{args.project}' tidak ditemukan di {gw}/projects.", file=sys.stderr)
            return 1

    # Ensure locomo_cli renders matching GATEWAY_URL
    locomo_cli.GATEWAY_URL = gw

    reports = [
        sync_single_project(
            p,
            gateway_url=gw,
            gateway_version=gateway_version,
            apply=args.apply,
            create_all_agent_files=args.create_all_agent_files,
        )
        for p in projects
    ]

    if args.json:
        print(json.dumps({"gateway": gw, "gateway_version": gateway_version, "apply": args.apply, "reports": reports}, indent=2))
    else:
        _print_summary(reports, gateway_version, apply=args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
