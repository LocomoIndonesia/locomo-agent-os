#!/usr/bin/env python3
"""scripts/backfill_memory_v2.py — Out-of-band, resumable AD-015 embedding_v2 backfill CLI.

Designed to be run directly by the user in WSL/terminal (outside AI agent turns) so it can
be stopped with Ctrl+C and resumed anytime without blocking agent conversations.

Usage examples:
  python3 scripts/backfill_memory_v2.py --status
  python3 scripts/backfill_memory_v2.py --batch-size 32 --max-rows 500 --sleep-ms 50
  python3 scripts/backfill_memory_v2.py --batch-size 32 --max-rows 200 --continuous
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Optional

_STOP_REQUESTED = False


def _handle_sigint(signum, frame) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    print("\n[backfill] Stop requested (Ctrl+C). Finishing current batch cleanly...", flush=True)


def _resolve_bearer_token() -> str:
    for var in ("LOCOMO_PRINCIPAL_TOKEN", "COGNITIVE_API_KEY", "LOCOMO_API_KEY"):
        val = os.getenv(var, "").strip()
        if val:
            return val
    env_file = os.path.expanduser(os.getenv("LOCOMO_ENV_FILE", "~/.locomo.agent/drivers/.env"))
    if os.path.isfile(env_file):
        try:
            with open(env_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    s = line.strip()
                    if s.startswith("COGNITIVE_API_KEY="):
                        return s.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


def _auth_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    headers = {"X-Agent-Name": "locomo-backfill-cli"}
    tok = _resolve_bearer_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    if extra:
        headers.update(extra)
    return headers


def _get_json(url: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers=_auth_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_json(url: str, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=_auth_headers({"Content-Type": "application/json"}),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_status_url(gateway: str, project: Optional[str] = None, top_projects: int = 200) -> str:
    params = {"top_projects": str(top_projects)}
    if project:
        params["project_code"] = project
    return f"{gateway}/memory/status?{urllib.parse.urlencode(params)}"


def _extract_project_v2_map(st: dict) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for row in st.get("projects") or []:
        code = row.get("project_code")
        if code:
            out[str(code)] = int(row.get("v2_rows") or 0)
    return out


def _format_project_label(
    project: Optional[str],
    bf: dict,
    prev_v2_map: Optional[Dict[str, int]],
    curr_v2_map: Dict[str, int],
    last_active: Optional[str],
) -> tuple[str, Optional[str]]:
    scope = project or bf.get("project_code")
    if scope:
        return str(scope), str(scope)
    if prev_v2_map is not None:
        deltas = []
        for code, curr_v2 in curr_v2_map.items():
            diff = curr_v2 - prev_v2_map.get(code, 0)
            if diff > 0:
                deltas.append((diff, code))
        if deltas:
            deltas.sort(reverse=True)
            active = ", ".join(f"{code}(+{diff})" for diff, code in deltas[:3])
            return f"ALL [{active}]", ", ".join(code for _, code in deltas[:3])
    if last_active:
        return f"ALL [{last_active}]", last_active
    return "ALL", None


def _print_projects_table(projects: list[dict], show_all: bool = False) -> None:
    pending_list = [p for p in projects if int(p.get("legacy_only_rows") or 0) > 0]
    pending_list.sort(key=lambda x: (-int(x.get("legacy_only_rows") or 0), str(x.get("project_code") or "")))
    done_count = len(projects) - len(pending_list)
    rows = projects if show_all else pending_list
    if show_all:
        rows = sorted(
            projects,
            key=lambda x: (-int(x.get("legacy_only_rows") or 0), -int(x.get("total_rows") or 0), str(x.get("project_code") or "")),
        )
    if not rows:
        print(f"[projects] Semua {len(projects)} project sudah 100% embedding_v2.", flush=True)
        return
    title = "ALL PROJECTS" if show_all else f"PENDING PROJECTS ({len(pending_list)} belum selesai, {done_count} sudah 100%)"
    print(f"\n[projects] {title}:", flush=True)
    print(f"  {'PROJECT':<24} {'TOTAL':>8} {'V2':>8} {'PENDING':>8} {'PCT':>7}  MODE", flush=True)
    print(f"  {'-' * 24} {'-' * 8} {'-' * 8} {'-' * 8} {'-' * 7}  {'-' * 11}", flush=True)
    for p in rows:
        print(
            f"  {str(p.get('project_code') or '-'):<24} "
            f"{int(p.get('total_rows') or 0):>8} "
            f"{int(p.get('v2_rows') or 0):>8} "
            f"{int(p.get('legacy_only_rows') or 0):>8} "
            f"{float(p.get('pct_v2') or 0.0):>6.2f}%  "
            f"{p.get('query_mode') or '-'}",
            flush=True,
        )


def _print_status(
    gateway: str,
    project: Optional[str] = None,
    prev_v2_map: Optional[Dict[str, int]] = None,
    last_active: Optional[str] = None,
    show_projects: bool = False,
    show_all_projects: bool = False,
) -> dict:
    st = _get_json(_fetch_status_url(gateway, project=project))
    bf_resp = _get_json(f"{gateway}/memory/backfill/status")
    cm = st.get("cognitive_memories") or st
    bf = bf_resp.get("backfill") if isinstance(bf_resp.get("backfill"), dict) else bf_resp
    total = int(cm.get("total_rows") or 0)
    v2 = int(cm.get("v2_rows") or 0)
    pending = int(cm.get("legacy_only_rows") if cm.get("legacy_only_rows") is not None else max(0, total - v2))
    pct = float(cm.get("pct_v2") if cm.get("pct_v2") is not None else ((100.0 * v2 / total) if total else 0.0))
    eta = bf.get("eta_s")
    eta_str = f"{eta:.0f}s" if isinstance(eta, (int, float)) else "-"
    curr_v2_map = _extract_project_v2_map(st)
    proj_label, active_name = _format_project_label(project, bf, prev_v2_map, curr_v2_map, last_active)
    print(
        f"[status] project={proj_label} | total={total} | embedding_v2={v2} ({pct:.2f}%) | "
        f"pending={pending} | job={bf.get('status')} | "
        f"last_run={bf.get('processed_rows', 0)}/{bf.get('target_rows', 0)} | eta={eta_str}",
        flush=True,
    )
    if show_projects or show_all_projects:
        _print_projects_table(st.get("projects") or [], show_all=show_all_projects)
    return {
        "total": total,
        "v2": v2,
        "pending": pending,
        "backfill": bf,
        "v2_map": curr_v2_map,
        "active_project": active_name,
    }


def main(argv: Optional[list[str]] = None) -> int:
    signal.signal(signal.SIGINT, _handle_sigint)
    signal.signal(signal.SIGTERM, _handle_sigint)

    parser = argparse.ArgumentParser(description="Out-of-band resumable AD-015 embedding_v2 backfill CLI")
    parser.add_argument("--gateway", default=os.getenv("LOCOMO_GATEWAY_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--project", default=None, help="Optional project_code filter")
    parser.add_argument("--batch-size", type=int, default=32, help="Rows embedded per batch (default: 32)")
    parser.add_argument("--max-rows", type=int, default=200, help="Rows per run (default: 200)")
    parser.add_argument("--sleep-ms", type=int, default=50, help="Delay between batches in ms (default: 50)")
    parser.add_argument("--poll-seconds", type=float, default=5.0, help="Status polling interval (default: 5s)")
    parser.add_argument("--continuous", action="store_true", help="Keep starting new runs until stopped or pending=0")
    parser.add_argument("--status", action="store_true", help="Show current coverage & backfill status and exit")
    parser.add_argument("--all-projects", action="store_true", help="With --status, also list projects already at 100%% v2")
    args = parser.parse_args(argv)

    gw = args.gateway.rstrip("/")

    if args.status:
        try:
            _print_status(
                gw,
                project=args.project,
                show_projects=not bool(args.project),
                show_all_projects=args.all_projects,
            )
            return 0
        except urllib.error.HTTPError as exc:
            print(f"[ERROR] HTTP {exc.code}: {exc.read().decode('utf-8', errors='ignore')[:300]}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1

    print(
        f"[backfill] Gateway={gw} | project={args.project or 'ALL'} | "
        f"batch_size={args.batch_size} | max_rows={args.max_rows} | sleep_ms={args.sleep_ms} | continuous={args.continuous}"
    )
    print("[backfill] Tekan Ctrl+C kapan saja untuk berhenti dengan aman (resumable).", flush=True)

    prev_v2_map: Optional[Dict[str, int]] = None
    last_active: Optional[str] = args.project
    try:
        init_st = _get_json(_fetch_status_url(gw, project=args.project))
        prev_v2_map = _extract_project_v2_map(init_st)
    except Exception:
        prev_v2_map = None

    run_num = 0
    while not _STOP_REQUESTED:
        run_num += 1
        payload: dict = {
            "batch_size": max(1, args.batch_size),
            "max_rows": max(1, args.max_rows),
            "sleep_ms": max(0, args.sleep_ms),
            "run_async": True,
            "agent_name": "locomo-backfill-cli",
        }
        if args.project:
            payload["project_code"] = args.project

        try:
            started = _post_json(f"{gw}/memory/backfill/start", payload)
            print(f"[run #{run_num}] started: project={args.project or 'ALL'} status={started.get('status')} target={started.get('target_rows')}", flush=True)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")[:300]
            if exc.code == 409:
                print(f"[run #{run_num}] Backfill sudah berjalan (409); memantau progres aktif...", flush=True)
            else:
                print(f"[ERROR] HTTP {exc.code}: {body}", file=sys.stderr)
                return 1

        # Poll until run finishes or Ctrl+C
        while not _STOP_REQUESTED:
            time.sleep(max(1.0, args.poll_seconds))
            info = _print_status(gw, project=args.project, prev_v2_map=prev_v2_map, last_active=last_active)
            prev_v2_map = info["v2_map"]
            last_active = info["active_project"]
            bf_status = str((info["backfill"] or {}).get("status") or "").upper()
            if bf_status not in ("RUNNING", "PENDING", "STARTING"):
                if bf_status == "FAILED":
                    print(f"[ERROR] Backfill FAILED: {(info['backfill'] or {}).get('last_error')}", file=sys.stderr)
                    return 1
                if info["pending"] == 0:
                    print("[done] Semua baris cognitive_memories sudah memakai embedding_v2 (1024-dim)!", flush=True)
                    return 0
                break

        if _STOP_REQUESTED:
            try:
                _post_json(f"{gw}/memory/backfill/cancel", {"agent_name": "locomo-backfill-cli"})
                print("[backfill] Cancel dikirim ke Gateway. Progres sebelumnya tetap aman & dapat dilanjutkan kapan saja.", flush=True)
            except Exception as exc:
                print(f"[warn] Gagal kirim cancel (akan berhenti di akhir batch): {exc}", flush=True)
            return 130

        if not args.continuous:
            print(f"[run #{run_num}] Selesai. Jalankan ulang command yang sama (atau tambah --continuous) untuk melanjutkan.", flush=True)
            return 0

    return 130


if __name__ == "__main__":
    raise SystemExit(main())
