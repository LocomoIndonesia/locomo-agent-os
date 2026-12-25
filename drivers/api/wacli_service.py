"""
wacli_service.py — Service Wrapper for WhatsApp CLI (wacli v0.19.0) in Locomo Agent OS

Fitur:
  - Cek status autentikasi WhatsApp
  - Kirim pesan teks via subprocess non-blocking
  - Ambil metadata pesan masuk
  - Privacy compliance: Tidak mencatat full chat body pribadi ke database tanpa izin
"""

import os
import json
import subprocess
import psycopg2
import logging
from typing import Dict, Any, List, Optional, Tuple
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from core.config import settings

logger = logging.getLogger(__name__)

wacli_router = APIRouter(prefix="/whatsapp", tags=["WhatsApp (wacli)"])

_HOME = os.path.expanduser("~")
WACLI_PATHS = [
    os.path.join(settings.LOCOMO_HOME, "bin", "wacli"),
    os.path.join(_HOME, ".locomo.agent", "bin", "wacli"),
    os.path.join(_HOME, "go", "bin", "wacli"),
    "/usr/local/bin/wacli",
    "wacli"
]
DATABASE_URL = os.getenv("DATABASE_URL", "")

def get_wacli_bin() -> str:
    env_path = os.getenv("WACLI_PATH")
    if env_path and os.path.exists(env_path):
        return env_path
    for p in WACLI_PATHS:
        if os.path.exists(p):
            return p
    return "wacli"

class WACheckAuthResponse(BaseModel):
    authenticated: bool
    details: str

class WASendRequest(BaseModel):
    to: str
    message: str

class WASendResponse(BaseModel):
    status: str
    recipient: str
    message_id: Optional[str] = None
    detail: Optional[str] = None

def run_wacli_cmd(args: List[str], timeout: int = 15) -> Tuple[int, str, str]:
    """Helper untuk menjalankan binary wacli via subprocess."""
    wacli_path = get_wacli_bin()
    cmd = [wacli_path] + args
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "Wacli command timed out."
    except Exception as e:
        return -1, "", str(e)

@wacli_router.get("/status")
def get_auth_status() -> Dict[str, Any]:
    """Memeriksa status pairing / login WhatsApp di wacli."""
    rc, stdout, stderr = run_wacli_cmd(["auth", "status"])
    is_authenticated = "not authenticated" not in stdout.lower() and "not authenticated" not in stderr.lower() and rc == 0
    return {
        "status": "success",
        "authenticated": is_authenticated,
        "raw_status": stdout if stdout else stderr
    }

@wacli_router.post("/send", response_model=WASendResponse)
def send_whatsapp_message(payload: WASendRequest) -> WASendResponse:
    """Mengirim pesan teks ke nomor WhatsApp penerima via wacli."""
    if not payload.to or not payload.message:
        raise HTTPException(status_code=400, detail="Nomor tujuan dan teks pesan tidak boleh kosong.")

    # Eksekusi kirim pesan via wacli
    rc, stdout, stderr = run_wacli_cmd(["send", "text", "--to", payload.to, "--message", payload.message, "--json"])
    
    if rc != 0:
        error_msg = stderr if stderr else stdout
        if "not authenticated" in error_msg.lower():
            raise HTTPException(status_code=401, detail="WhatsApp wacli belum terotentikasi. Silakan lakukan 'wacli auth' terlebih dahulu.")
        raise HTTPException(status_code=500, detail=f"Gagal mengirim WhatsApp: {error_msg}")

    msg_id = None
    try:
        data = json.loads(stdout)
        msg_id = data.get("id") or data.get("message_id")
    except Exception as _exc:
        logger.debug("ignored %s", _exc)

    # Log metadata ke notification_log dengan aman (Privacy-first: log hanya ringkasan/metadata)
    try:
        with psycopg2.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO notification_log (title, body_snippet, status, is_read, metadata) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (
                        f"Pesan Keluar WA ke {payload.to}",
                        f"Karakter: {len(payload.message)} chars",
                        "sent",
                        True,
                        json.dumps({"channel": "whatsapp", "recipient": payload.to, "msg_id": msg_id})
                    )
                )
                conn.commit()
    except Exception as db_err:
        print(f"[WACLI Service] DB Log Warning: {db_err}", flush=True)

    return WASendResponse(
        status="sent",
        recipient=payload.to,
        message_id=msg_id,
        detail="Pesan berhasil dikirim via wacli."
    )

@wacli_router.get("/messages")
def list_recent_messages(limit: int = 10) -> Dict[str, Any]:
    """Mengambil daftar ringkasan pesan terkini dari store lokal wacli (metadata only)."""
    rc, stdout, stderr = run_wacli_cmd(["messages", "list", "--json", "--limit", str(limit)])
    if rc != 0:
        return {"status": "error", "message": stderr if stderr else stdout, "items": []}

    try:
        messages = json.loads(stdout)
        # Sanitasi item agar privasi terjaga
        sanitized = []
        for m in (messages if isinstance(messages, list) else []):
            sanitized.append({
                "id": m.get("id"),
                "sender": m.get("sender") or m.get("chat_jid"),
                "timestamp": m.get("timestamp"),
                "is_from_me": m.get("is_from_me", False),
                "has_media": bool(m.get("media_type"))
            })
        return {"status": "success", "count": len(sanitized), "messages": sanitized}
    except Exception as e:
        return {"status": "error", "message": f"Gagal parse json: {e}", "items": []}
