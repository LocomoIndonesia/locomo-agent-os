"""
intent_extractor.py — Pre-LLM Intent Extractor & Fast Mutator for Locomo Agent OS (v11)

Prinsip:
1. Regex & Rule-First Fast Matching (< 1ms): Untuk perintah mutasi & query state umum,
   langsung dieksekusi secara lokal tanpa membuang waktu memanggil API LLM eksternal.
2. Fallback Fast LLM Classifier (0.3s): Hanya dipicu jika ada indikasi perintah samar yang butuh penalaran JSON.
3. Safe DB Management: Menggunakan context manager untuk mencegah connection leak.
"""

import os
import re
import json
import psycopg2
from typing import Dict, Any, Tuple
from domains.models_engine.service import execute_prompt, resolve_fast_voice_model
from core.database import get_db_connection

INTENT_SYSTEM_PROMPT = """
Anda adalah Locomo Voice Intent Extractor yang sangat cepat.
Tugas: Klasifikasikan teks pengguna ke dalam format JSON MURNI tanpa markdown.

Pilihan intent:
1. "change_setting" -> Permintaan mengubah konfigurasi (misal model, suara, persona).
2. "query_state" -> Pertanyaan tentang status internal sistem (proyek aktif, model aktif, persona).
3. "normal_chat" -> Pertanyaan umum, obrolan, instruksi coding.

Format Output (JSON Murni):
{
  "intent": "change_setting" | "query_state" | "normal_chat",
  "extracted_key": "voice_response_mode" | "voice_primary_model" | "active_persona_code" | "",
  "extracted_value": "notification" | "disabled" | "full_readout" | "model_name" | "persona_name" | ""
}
"""

def extract_intent_and_execute(user_text: str, current_project: str) -> Tuple[bool, str, str]:
    """
    Menganalisa teks pengguna.
    Returns: (is_handled, direct_tts_response, injected_context)
      - is_handled=True: Langsung dijawab / dieksekusi, bypass LLM utama.
      - is_handled=False, injected_context!='': LLM utama tetap berjalan, tapi disuntikkan info status.
      - is_handled=False, injected_context='': Obrolan normal biasa tanpa overhead.
    """
    if not user_text or not user_text.strip():
        return False, "", ""

    text_clean = re.sub(r"[?.!,;:\"]+$", "", user_text.strip()).strip()
    text_lower = text_clean.lower()

    # =========================================================================
    # TIER 1: REGEX & RULE-FIRST FAST MATCHING (< 1ms, ZERO LLM OVERHEAD)
    # =========================================================================

    # 1. Mutasi Voice Response Mode
    if re.search(r"\b(mode\s+notifikasi|suara\s+notifikasi(\s+saja)?|jadikan\s+notifikasi)\b", text_lower):
        return _update_config_and_reply("voice_response_mode", "notification", "Siap Bos, mode suara sekarang diatur hanya notifikasi.")

    if re.search(r"\b(matikan\s+suara|nonaktifkan\s+suara|mute\s+suara|tanpa\s+suara|jangan\s+bersuara)\b", text_lower):
        return _update_config_and_reply("voice_response_mode", "disabled", "Suara dinonaktifkan. Saya hanya akan merespon lewat tampilan layar.")

    if re.search(r"\b(suara\s+penuh|bacakan\s+seluruh(nya)?|full\s+(suara|readout)|baca\s+lengkap|aktifkan\s+suara)\b", text_lower):
        return _update_config_and_reply("voice_response_mode", "full_readout", "Siap, saya akan membacakan seluruh respon secara lengkap.")

    # 2. Query Status / Proyek Aktif
    if re.search(r"\b(proyek\s+apa|project\s+apa|apa\s+project(nya)?|sedang\s+mengerjakan\s+apa|workspace\s+saat\s+ini)\b", text_lower):
        return handle_query_state(text_clean, current_project)

    # 3. Query Model / Info Persona
    if re.search(r"\b(model\s+apa|pakai\s+model\s+apa|siapa\s+namamu|kamu\s+siapa|identitas\s+kamu)\b", text_lower):
        return handle_query_state(text_clean, current_project)

    # 4. Query Notifikasi / Pesan Masuk
    if re.search(r"\b(ada\s+notifikasi(\s+apa)?|bacakan\s+notifikasi|ada\s+pesan(\s+baru|\s+masuk)?|cek\s+notifikasi)\b", text_lower):
        try:
            from notify_router import get_notification_summary
            summary_res = get_notification_summary()
            spoken = summary_res.get("spoken_summary", "Tidak ada notifikasi baru, Bos.")
            return True, spoken, ""
        except Exception as notif_err:
            print(f"[IntentExtractor] Notification Summary Error: {notif_err}", flush=True)
            return True, "Maaf Bos, sistem belum dapat membaca log notifikasi.", ""

    # 5. Query Task / Agenda Hari Ini
    if re.search(r"\b(ada\s+tugas(\s+apa)?|cek\s+tugas|daftar\s+task|agenda\s+hari\s+ini|tugas\s+hari\s+ini|apa\s+task(nya)?)\b", text_lower):
        try:
            from domains.productivity.service import get_today_agenda
            agenda = get_today_agenda(project_code=current_project)
            due_count = agenda.get("tasks_due_count", 0)
            rem_count = agenda.get("reminders_count", 0)
            due_tasks = agenda.get("due_tasks", [])

            if due_count == 0 and rem_count == 0:
                spoken = "Tidak ada tugas mendesak atau agenda jatuh tempo hari ini, Bos. Semuanya beres."
            else:
                task_titles = [t.get("title", "") for t in due_tasks[:3] if t.get("title")]
                summary_titles = ", ".join(task_titles) if task_titles else "beberapa task pending"
                spoken = f"Ada {due_count} tugas aktif hari ini, Bos. Di antaranya: {summary_titles}."
            return True, spoken, ""
        except Exception as task_err:
            print(f"[IntentExtractor] Task Query Error: {task_err}", flush=True)
            return True, "Maaf Bos, sistem belum dapat membaca daftar tugas.", ""

    # 6. DYNAMIC DATABASE-DRIVEN CAPABILITIES MATCHING (Zero Hardcode)
    try:
        from capabilities_router import get_all_capabilities
        caps_data = get_all_capabilities()
        for cap in caps_data.get("capabilities", []):
            params = cap.get("params", {})
            triggers = params.get("triggers", [])
            resp_template = params.get("response_template", "Siap Bos, perintah sedang diproses.")

            if isinstance(triggers, list):
                for trig_pattern in triggers:
                    m = re.search(trig_pattern, text_lower)
                    if m:
                        extracted_val = m.group(1).strip() if m.groups() else ""
                        extracted_val = re.sub(r"[?.!,;:\"]+$", "", extracted_val).strip()
                        
                        # Handle specific template variables
                        spoken_reply = resp_template
                        if "{query}" in spoken_reply:
                            spoken_reply = spoken_reply.replace("{query}", extracted_val)
                        if "{cmd}" in spoken_reply:
                            spoken_reply = spoken_reply.replace("{cmd}", extracted_val)
                        if "{user_salutation}" in spoken_reply:
                            spoken_reply = spoken_reply.replace("{user_salutation}", "Bos")
                        if "{display_name}" in spoken_reply:
                            app_maps = params.get("app_mappings", {})
                            display = app_maps.get(extracted_val, {}).get("display", extracted_val.title()) if isinstance(app_maps, dict) else extracted_val.title()
                            spoken_reply = spoken_reply.replace("{display_name}", display)

                        return True, spoken_reply, ""
    except Exception as cap_err:
        print(f"[IntentExtractor] Dynamic Capability Match Error: {cap_err}", flush=True)

    # Cek apakah teks mengandung indikasi perubahan setting tapi polanya tidak pasti
    triggers_setting = ["ganti", "ubah", "atur", "setel", "switch", "pindah"]
    is_potential_command = any(trig in text_lower for trig in triggers_setting) and any(
        kw in text_lower for kw in ["model", "suara", "persona", "respons", "mode", "vad", "kecepatan"]
    )

    if not is_potential_command:
        # 95%+ teks biasa langsung lolos ke percakapan normal tanpa latency LLM Intent
        return False, "", ""

    # =========================================================================
    # TIER 2: FALLBACK FAST LLM CLASSIFIER (Hanya jika terindikasi perintah samar)
    # =========================================================================
    try:
        provider, model = resolve_fast_voice_model()
        prompt = f"Teks Pengguna: {text_clean}"
        res = execute_prompt(
            provider=provider,
            model=model,
            prompt=prompt,
            system_prompt=INTENT_SYSTEM_PROMPT,
            temperature=0.1
        )
        output = res.get("response", "").strip()

        if output.startswith("```json"):
            output = output[7:]
        if output.startswith("```"):
            output = output[3:]
        if output.endswith("```"):
            output = output[:-3]

        data = json.loads(output.strip())
        intent = data.get("intent", "normal_chat")
        key = data.get("extracted_key", "")
        val = data.get("extracted_value", "")

        if intent == "change_setting":
            return handle_change_setting(text_clean, key, val)
        elif intent == "query_state":
            return handle_query_state(text_clean, current_project)
    except Exception as e:
        print(f"[IntentExtractor] Fast LLM Fallback Warning: {e}", flush=True)

    return False, "", ""

def _update_config_and_reply(key: str, value: str, reply_text: str) -> Tuple[bool, str, str]:
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE global_agent_configs SET config_value = %s, updated_at = NOW() WHERE config_key = %s",
                    (value, key)
                )
                conn.commit()
        return True, reply_text, ""
    except Exception as e:
        print(f"[IntentExtractor] DB Update Error: {e}", flush=True)
        return True, f"Maaf Bos, gagal memperbarui pengaturan {key}.", ""

def handle_change_setting(text: str, key: str, val: str) -> Tuple[bool, str, str]:
    """Menangani mutasi setting yang diekstraksi dari Fallback LLM."""
    if key and val:
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE global_agent_configs SET config_value = %s, updated_at = NOW() WHERE config_key = %s RETURNING id",
                        (val, key)
                    )
                    if cur.fetchone():
                        conn.commit()
                        return True, f"Pengaturan {key} telah berhasil diubah menjadi {val}, Bos.", ""
        except Exception as e:
            print(f"[IntentExtractor] Setting Update DB Error: {e}", flush=True)

    return False, "", "Pengguna ingin mengubah konfigurasi sistem. Mohon konfirmasi dan jelaskan pilihan yang tersedia."

def handle_query_state(text: str, project_code: str) -> Tuple[bool, str, str]:
    """Mengambil status aktif dari DB PostgreSQL dan menyuntikkannya sebagai konteks LLM."""
    config_dict = {}
    active_persona = ("iBot", "Bos", "santai, lugas namun profesional")

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT config_key, config_value FROM global_agent_configs")
                configs = cur.fetchall()
                config_dict = {k: v for k, v in configs}

                cur.execute(
                    "SELECT agent_name, user_salutation, tone_style FROM agent_personas "
                    "WHERE persona_code = %s",
                    (config_dict.get("active_persona_code", "ibot_default"),)
                )
                row = cur.fetchone()
                if row:
                    active_persona = row
    except Exception as e:
        print(f"[IntentExtractor] Query State DB Warning: {e}", flush=True)

    context = (
        f"[SYSTEM INJECTED STATE]\n"
        f"- Proyek Aktif: {project_code}\n"
        f"- Identitas Persona: {active_persona[0]} (Panggilan: {active_persona[1]}, Gaya: {active_persona[2]})\n"
        f"- Mode Respon Suara: {config_dict.get('voice_response_mode', 'full_readout')}\n"
        f"- Model LLM Utama: {config_dict.get('voice_primary_model', 'openai/gpt-4o-mini')}\n"
        f"- Model Fallback: {config_dict.get('voice_fallback_model', 'google/gemini-flash-lite-latest')}\n"
    )

    return False, "", context
