"""
config_router.py — FastAPI Router for CRUD on Global Configs and Agent Personas (v11)
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, field_validator
from typing import Dict, Any, List, Optional
import psycopg2
from contextlib import contextmanager
import os

from core.database import get_db_connection

config_router = APIRouter()

@contextmanager
def db_session():
    conn = get_db_connection()
    try:
        yield conn
    finally:
        conn.close()

class ConfigUpdate(BaseModel):
    config_value: str

    @field_validator("config_value")
    def validate_value(cls, v):
        if v is None:
            raise ValueError("config_value tidak boleh null")
        return v.strip()

class PersonaUpdate(BaseModel):
    agent_name: Optional[str] = None
    user_salutation: Optional[str] = None
    tone_style: Optional[str] = None
    formality_level: Optional[str] = None
    persona_prompt_template: Optional[str] = None
    is_active: Optional[bool] = None

VALID_CONFIG_OPTIONS = {
    "voice_response_mode": ["full_readout", "notification", "disabled"],
}

def get_active_persona_prompt() -> str:
    """
    Mengambil prompt persona aktif langsung dari database PostgreSQL.
    Jika DB tidak tersedia, fallback ke standar iBot.
    """
    default_prompt = (
        "Identitas Anda adalah iBot, asisten cerdas dan partner berpikir Locomo Agent OS.\n"
        "Gaya komunikasi: santai, lugas, ringkas, namun berbobot teknis dan profesional.\n"
        "Panggilan untuk pengguna: Panggil pengguna dengan sebutan \"Bos\" atau \"Bos Ronald\" secara luwes.\n"
        "Aturan respons suara: Jawab langsung ke inti (maks 2-3 kalimat), tanpa markdown tebal/tabel/kode."
    )
    try:
        with db_session() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT config_value FROM global_agent_configs WHERE config_key = 'active_persona_code'")
                res = cur.fetchone()
                active_code = res[0] if res else "ibot_default"

                cur.execute(
                    "SELECT persona_prompt_template, agent_name, user_salutation, tone_style "
                    "FROM agent_personas WHERE persona_code = %s",
                    (active_code,)
                )
                row = cur.fetchone()
                if row and row[0]:
                    return row[0].strip()
    except Exception as e:
        print(f"[PersonaEngine] Warning: Gagal query persona aktif ({e}), menggunakan default.", flush=True)

    return default_prompt


def get_voice_response_settings() -> tuple[str, str, str]:
    """
    Mengambil konfigurasi respon suara terkini:
    Returns: (voice_mode, notification_template, user_salutation)
    """
    voice_mode = "full_readout"
    template = "Tugas selesai, {user_salutation}."
    salutation = "Bos"
    try:
        with db_session() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT config_key, config_value FROM global_agent_configs "
                    "WHERE config_key IN ('voice_response_mode', 'voice_notification_template', 'active_persona_code')"
                )
                rows = dict(cur.fetchall())
                voice_mode = rows.get("voice_response_mode", "full_readout")
                template = rows.get("voice_notification_template", "Tugas selesai, {user_salutation}.")
                active_code = rows.get("active_persona_code", "ibot_default")

                cur.execute("SELECT user_salutation FROM agent_personas WHERE persona_code = %s", (active_code,))
                res = cur.fetchone()
                if res and res[0]:
                    salutation = res[0]
    except Exception as e:
        print(f"[ConfigEngine] Warning get_voice_response_settings: {e}", flush=True)

    return voice_mode, template, salutation


@config_router.get("/configs")
def get_all_configs():
    with db_session() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT config_key, config_value, data_type, category, description FROM global_agent_configs")
            rows = cur.fetchall()

    configs = {}
    for row in rows:
        val = row[1]
        if row[2] == 'boolean':
            val = val.lower() == 'true'
        configs[row[0]] = val
    return {"status": "success", "configs": configs}

@config_router.put("/configs/{key}")
def update_config(key: str, payload: ConfigUpdate):
    # Validasi opsi tertentu jika ada
    if key in VALID_CONFIG_OPTIONS:
        allowed = VALID_CONFIG_OPTIONS[key]
        if payload.config_value not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Nilai tidak valid untuk '{key}'. Nilai yang diperbolehkan: {', '.join(allowed)}"
            )

    with db_session() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE global_agent_configs SET config_value = %s, updated_at = NOW() WHERE config_key = %s RETURNING id",
                (payload.config_value, key)
            )
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail=f"Config key '{key}' tidak ditemukan.")
            conn.commit()

    return {"status": "success", "message": f"Config '{key}' berhasil diperbarui ke '{payload.config_value}'"}

@config_router.get("/personas/active")
def get_active_persona():
    with db_session() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT config_value FROM global_agent_configs WHERE config_key = 'active_persona_code'")
            res = cur.fetchone()
            if not res:
                raise HTTPException(status_code=404, detail="active_persona_code belum diatur di database.")
            active_code = res[0]

            cur.execute(
                "SELECT persona_code, agent_name, user_salutation, tone_style, formality_level, persona_prompt_template, is_active "
                "FROM agent_personas WHERE persona_code = %s",
                (active_code,)
            )
            row = cur.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail=f"Persona aktif '{active_code}' tidak ditemukan di tabel agent_personas.")

    return {
        "status": "success",
        "persona": {
            "persona_code": row[0],
            "agent_name": row[1],
            "user_salutation": row[2],
            "tone_style": row[3],
            "formality_level": row[4],
            "persona_prompt_template": row[5],
            "is_active": row[6]
        }
    }

@config_router.put("/personas/{code}")
def update_persona(code: str, payload: PersonaUpdate):
    updates = []
    params = []

    for k, v in payload.model_dump(exclude_unset=True).items():
        updates.append(f"{k} = %s")
        params.append(v)

    if not updates:
        return {"status": "success", "message": "Tidak ada kolom yang diubah."}

    updates.append("updated_at = NOW()")
    params.append(code)

    query = f"UPDATE agent_personas SET {', '.join(updates)} WHERE persona_code = %s RETURNING id"

    with db_session() as conn:
        with conn.cursor() as cur:
            cur.execute(query, tuple(params))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail=f"Persona code '{code}' tidak ditemukan.")
            conn.commit()

    return {"status": "success", "message": f"Persona '{code}' berhasil diperbarui."}
