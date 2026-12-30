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


def _print_status(gateway: str) -> dict:
    st = _get_json(f"{gateway}/memory/status")
    bf_resp = _get_json(f"{gateway}/memory/backfill/status")
    cm = st.get("cognitive_memories") or st
    bf = bf_resp.get("backfill") if isinstance(bf_resp.get("backfill"), dict) else bf_resp
    total = int(cm.get("total_rows") or 0)
    v2 = int(cm.get("v2_rows") or 0)
    pending = int(cm.get("legacy_only_rows") if cm.get("legacy_only_rows") is not None else max(0, total - v2))
    pct = float(cm.get("pct_v2") if cm.get("pct_v2") is not None else ((100.0 * v2 / total) if total else 0.0))
    eta = bf.get("eta_s")
    eta_str = f"{eta:.0f}s" if isinstance(eta, (int, float)) else "-"
    print(
        f"[status] total={total} | embedding_v2={v2} ({pct:.2f}%) | "
        f"pending={pending} | job={bf.get('status')} | "
        f"last_run={bf.get('processed_rows', 0)}/{bf.get('target_rows', 0)} | eta={eta_str}",
        flush=True,
    )
    return {"total": total, "v2": v2, "pending": pending, "backfill": bf}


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
    args = parser.parse_args(argv)

    gw = args.gateway.rstrip("/")

    if args.status:
        try:
            _print_status(gw)
            return 0
        except urllib.error.HTTPError as exc:
            print(f"[ERROR] HTTP {exc.code}: {exc.read().decode('utf-8', errors='ignore')[:300]}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1

    print(f"[backfill] Gateway={gw} | batch_size={args.batch_size} | max_rows={args.max_rows} | sleep_ms={args.sleep_ms} | continuous={args.continuous}")
    print("[backfill] Tekan Ctrl+C kapan saja untuk berhenti dengan aman (resumable).", flush=True)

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
            print(f"[run #{run_num}] started: status={started.get('status')} target={started.get('target_rows')}", flush=True)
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
            info = _print_status(gw)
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
