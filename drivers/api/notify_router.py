"""
notify_router.py — Inbound Notification Router & Privacy-First Log for Locomo Agent OS

Fitur:
  - Inbound webhook dari Windows WinRT Notification Listener (/notify/inbound)
  - Privacy compliance: Chat WhatsApp pribadi hanya disimpan metadata pengirimnya (tidak menyimpan isi pesan penuh)
  - Query daftar notifikasi terkini (/notify/recent)
  - Natural voice summary generation untuk disuarakan oleh iBot Voice Agent (/notify/summary)
"""
import logging
logger = logging.getLogger(__name__)

import os
import json
import psycopg2
from typing import Dict, Any, List, Optional
from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import asyncio
from domains.voice.router import active_websockets

notify_router = APIRouter(prefix="/notify", tags=["Notification Hub"])

async def broadcast_notification_audio(text: str):
    if not active_websockets: return
    try:
        from domains.voice.service import synthesize_speech, clean_for_tts
        clean_text = clean_for_tts(text)
        audio_bytes, audio_fmt, engine_used = await synthesize_speech(clean_text, prefer_edge=True)
        
        for ws in list(active_websockets):
            try:
                await ws.send_json({"type": "status", "state": "speaking"})
                await ws.send_json({
                    "type": "audio_chunk_meta",
                    "seq": 1,
                    "sentence": clean_text,
                    "format": audio_fmt,
                    "engine": engine_used,
                    "bytes_length": len(audio_bytes)
                })
                await ws.send_bytes(audio_bytes)
                await ws.send_json({"type": "turn_complete", "full_text": clean_text})
                await ws.send_json({"type": "status", "state": "idle"})
            except Exception as _exc:
                logger.debug("ignored %s", _exc)
    except Exception as e:
        print(f"Error broadcasting notif: {e}", flush=True)

from core.database import get_db_connection

class InboundNotificationRequest(BaseModel):
    app_name: str
    title: str = ""
    body: str = ""
    timestamp: Optional[str] = None

class MarkReadRequest(BaseModel):
    notification_ids: Optional[List[int]] = None
    mark_all: bool = False

@notify_router.post("/inbound")
def receive_inbound_notification(payload: InboundNotificationRequest) -> Dict[str, Any]:
    """Menerima event notifikasi dari Windows Desktop dan mencatatnya ke DB dengan kepatuhan privasi."""
    app_lower = payload.app_name.lower()
    is_whatsapp = "whatsapp" in app_lower or "wa" in app_lower

    channel_type = "whatsapp" if is_whatsapp else "system"
    sender_name = payload.title.strip() if payload.title else "Windows System"
    
    # PRIVACY ENFORCEMENT:
    # Jika WhatsApp: Jangan simpan isi pesan teks pribadi ke database.
    if is_whatsapp:
        message_preview = f"Pesan WA ({len(payload.body)} karakter)"
        metadata_dict = {
            "channel": "whatsapp",
            "sender": sender_name,
            "app_name": payload.app_name,
            "char_count": len(payload.body),
            "timestamp": payload.timestamp or datetime.utcnow().isoformat()
        }
    else:
        message_preview = payload.body[:75] if payload.body else ""
        metadata_dict = {
            "channel": "system",
            "app_name": payload.app_name,
            "title": sender_name,
            "timestamp": payload.timestamp or datetime.utcnow().isoformat()
        }

    notif_id = None
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Dapatkan channel_id
                cur.execute("SELECT id FROM notification_channels WHERE channel_type = %s LIMIT 1", (channel_type,))
                ch_row = cur.fetchone()
                channel_id = ch_row[0] if ch_row else None

                cur.execute(
                    "INSERT INTO notification_log (channel_id, sender_name, message_preview, is_announced, app_name, metadata, received_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, NOW()) RETURNING id",
                    (
                        channel_id,
                        sender_name,
                        message_preview,
                        False,
                        payload.app_name,
                        json.dumps(metadata_dict)
                    )
                )
                notif_id = cur.fetchone()[0]
                conn.commit()
    except Exception as e:
        print(f"[NotifyHub] DB Error inserting notification: {e}", flush=True)

    if notif_id:
        if is_whatsapp:
            spoken_text = f"Ada pesan WhatsApp baru dari {sender_name}, Bos."
        else:
            if sender_name and sender_name != "Windows System":
                spoken_text = f"Notifikasi baru dari {payload.app_name}: {sender_name}, Bos."
            else:
                spoken_text = f"Ada notifikasi baru dari {payload.app_name}, Bos."

        asyncio.create_task(broadcast_notification_audio(spoken_text))

        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("UPDATE notification_log SET is_announced = TRUE, announced_at = NOW() WHERE id = %s", (notif_id,))
                    conn.commit()
        except Exception as mark_err:
            print(f"[NotifyHub] Error marking announced: {mark_err}", flush=True)

    return {
        "status": "success",
        "notification_id": notif_id,
        "channel": channel_type,
        "sender": sender_name
    }

@notify_router.get("/recent")
def get_recent_notifications(limit: int = 10, unread_only: bool = False) -> Dict[str, Any]:
    """Mengambil daftar notifikasi terbaru dari log."""
    query = "SELECT id, channel_id, sender_name, message_preview, is_announced, app_name, metadata, received_at FROM notification_log "
    params = []

    if unread_only:
        query += "WHERE is_announced = FALSE "

    query += "ORDER BY received_at DESC LIMIT %s"
    params.append(limit)

    items = []
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, tuple(params))
                rows = cur.fetchall()
                for r in rows:
                    meta = r[6] if isinstance(r[6], dict) else json.loads(r[6] or "{}")
                    items.append({
                        "id": r[0],
                        "channel_id": r[1],
                        "sender_name": r[2],
                        "message_preview": r[3],
                        "is_announced": r[4],
                        "app_name": r[5],
                        "metadata": meta,
                        "received_at": r[7].isoformat() if r[7] else ""
                    })
    except Exception as e:
        print(f"[NotifyHub] DB Error querying notifications: {e}", flush=True)

    return {"status": "success", "count": len(items), "notifications": items}

@notify_router.get("/summary")
def get_notification_summary() -> Dict[str, Any]:
    """Menghasilkan ringkasan kalimat natural untuk dibacakan oleh iBot Voice Agent."""
    unread_notifs = get_recent_notifications(limit=5, unread_only=True).get("notifications", [])
    
    if not unread_notifs:
        return {
            "status": "success",
            "has_unread": False,
            "spoken_summary": "Tidak ada notifikasi baru yang belum dibaca, Bos."
        }

    wa_senders = []
    system_apps = []

    for n in unread_notifs:
        meta = n.get("metadata", {})
        if meta.get("channel") == "whatsapp":
            sender = n.get("sender_name") or meta.get("sender") or "seseorang"
            if sender not in wa_senders:
                wa_senders.append(sender)
        else:
            app = n.get("app_name") or meta.get("app_name") or "sistem"
            if app not in system_apps:
                system_apps.append(app)

    parts = []
    if wa_senders:
        if len(wa_senders) == 1:
            parts.append(f"pesan WhatsApp dari {wa_senders[0]}")
        else:
            parts.append(f"pesan WhatsApp dari {', '.join(wa_senders[:-1])} dan {wa_senders[-1]}")

    if system_apps:
        parts.append(f"notifikasi dari {', '.join(system_apps)}")

    spoken_summary = f"Ada {len(unread_notifs)} notifikasi baru, Bos: " + " serta ".join(parts) + "."

    return {
        "status": "success",
        "has_unread": True,
        "unread_count": len(unread_notifs),
        "spoken_summary": spoken_summary
    }

@notify_router.post("/read")
def mark_notifications_as_read(payload: MarkReadRequest) -> Dict[str, Any]:
    """Menandai notifikasi sebagai telah diumumkan / dibaca."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                if payload.mark_all:
                    cur.execute("UPDATE notification_log SET is_announced = TRUE, announced_at = NOW() WHERE is_announced = FALSE")
                elif payload.notification_ids:
                    cur.execute("UPDATE notification_log SET is_announced = TRUE, announced_at = NOW() WHERE id = ANY(%s)", (payload.notification_ids,))
                conn.commit()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal memperbarui status notifikasi: {e}")

    return {"status": "success", "message": "Status notifikasi berhasil diperbarui."}
