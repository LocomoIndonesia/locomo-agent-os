"""
seed_capabilities.py — Canonical Capabilities & Intent Rules Seeder for Locomo Agent OS
Synchronizes agent_capabilities and capability_params across both:
  1. locomo_memory (Live :8000)
  2. locomo_memory_dev (Dev :8100)
"""

import os
import json
import psycopg2

DATABASES = [
    os.getenv("DATABASE_URL_DEV", ""),
    os.getenv("DATABASE_URL_LIVE", "")
]

CAPABILITIES_DATA = [
    {
        "capability_key": "browser_search",
        "category": "web_browsing",
        "display_name": "Pencarian Web & Google Search",
        "description": "Membuka browser dan melakukan pencarian Google secara instan berdasarkan kata kunci.",
        "executor": "browser_search",
        "is_enabled": True,
        "requires_confirm": False,
        "layout_format": None,
        "params": [
            {
                "param_key": "triggers",
                "param_value": json.dumps([
                    r"(?:buka\s+)?(?:tutorial|resep|informasi|berita|artikel|info|video)\s+(.+?)(?:\s+di\s+google|\s+ligogo|\s+google)?$",
                    r"cari\s+di\s+google\s+(.+)",
                    r"carikan\s+di\s+google\s+(.+)",
                    r"cari\s+tentang\s+(.+)",
                    r"carikan\s+tentang\s+(.+)",
                    r"cari\s+info\s+(.+)",
                    r"carikan\s+info\s+(.+)",
                    r"cari\s+informasi\s+(.+)",
                    r"carikan\s+informasi\s+(.+)",
                    r"googling\s+(.+)",
                    r"browsing\s+(.+)",
                    r"search\s+di\s+google\s+(.+)",
                    r"search\s+(.+)",
                    r"tutorial\s+(.+)",
                    r"cara\s+(.+)",
                    r"cari\s+(.+)",
                    r"carikan\s+(.+)"
                ]),
                "param_type": "json_array",
                "description": "Daftar regex triggers untuk mengekstrak {query}"
            },
            {
                "param_key": "url_template",
                "param_value": "https://www.google.com/search?q={query}",
                "param_type": "string",
                "description": "Template URL pencarian"
            },
            {
                "param_key": "response_template",
                "param_value": "Mencari '{query}' di Google untuk Anda, Bos.",
                "param_type": "string",
                "description": "Template respons suara TTS"
            }
        ]
    },
    {
        "capability_key": "launch_desktop_app",
        "category": "system_automation",
        "display_name": "Peluncur Aplikasi Desktop",
        "description": "Meluncurkan aplikasi desktop Windows (Chrome, VSCode, Terminal, Notepad, Spotify, dll).",
        "executor": "desktop_app",
        "is_enabled": True,
        "requires_confirm": False,
        "layout_format": None,
        "params": [
            {
                "param_key": "triggers",
                "param_value": json.dumps([
                    r"(?:tolong\s+|coba\s+)?(?:buka|kukar|muka|bukar|jalankan|jalan\s+ini|start|launch|open)?\s*(?:aplikasi\s+|program\s+)?(chrome|google\s+chrome|browser|google|youtube|yt|github|chatgpt|vscode|code|vs\s+code|visual\s+studio\s+code|visual\s+studio|terminal|windows\s+terminal|powershell|cmd|command\s+prompt|notepad|catatan|calculator|kalkulator|calc|explorer|file\s+manager|folder|berkas|spotify|musik|whatsapp|wa|settings|pengaturan|task\s+manager|taskmgr|control\s+panel|word|excel|git\s+bash)",
                    r"tolong\s+jalankan\s+aplikasi\s+(.+)",
                    r"tolong\s+buka\s+aplikasi\s+(.+)",
                    r"tolong\s+jalankan\s+program\s+(.+)",
                    r"tolong\s+buka\s+program\s+(.+)",
                    r"tolong\s+jalankan\s+(.+)",
                    r"tolong\s+buka\s+(.+)",
                    r"coba\s+jalankan\s+aplikasi\s+(.+)",
                    r"coba\s+buka\s+aplikasi\s+(.+)",
                    r"coba\s+jalankan\s+(.+)",
                    r"coba\s+buka\s+(.+)",
                    r"jalankan\s+aplikasi\s+(.+)",
                    r"jalankan\s+program\s+(.+)",
                    r"jalankan\s+(.+)",
                    r"buka\s+aplikasi\s+(.+)",
                    r"buka\s+program\s+(.+)",
                    r"buka\s+(.+)"
                ]),
                "param_type": "json_array",
                "description": "Daftar regex triggers untuk mengekstrak {app}"
            },
            {
                "param_key": "app_mappings",
                "param_value": json.dumps({
                    "chrome": {"type": "browser", "exe": "chrome.exe", "display": "Google Chrome"},
                    "google chrome": {"type": "browser", "exe": "chrome.exe", "display": "Google Chrome"},
                    "browser": {"type": "browser", "exe": "chrome.exe", "display": "Browser"},
                    "youtube": {"type": "url", "target": "https://www.youtube.com", "display": "YouTube"},
                    "yt": {"type": "url", "target": "https://www.youtube.com", "display": "YouTube"},
                    "google": {"type": "url", "target": "https://www.google.com", "display": "Google"},
                    "github": {"type": "url", "target": "https://www.github.com", "display": "GitHub"},
                    "chatgpt": {"type": "url", "target": "https://chatgpt.com", "display": "ChatGPT"},
                    "vscode": {"type": "exe", "exe": "code", "display": "VS Code"},
                    "code": {"type": "exe", "exe": "code", "display": "VS Code"},
                    "vs code": {"type": "exe", "exe": "code", "display": "VS Code"},
                    "visual studio code": {"type": "exe", "exe": "code", "display": "VS Code"},
                    "visual studio": {"type": "exe", "exe": "devenv.exe", "display": "Visual Studio"},
                    "terminal": {"type": "exe", "exe": "wt.exe", "display": "Windows Terminal"},
                    "windows terminal": {"type": "exe", "exe": "wt.exe", "display": "Windows Terminal"},
                    "powershell": {"type": "exe", "exe": "powershell.exe", "display": "PowerShell"},
                    "cmd": {"type": "exe", "exe": "cmd.exe", "display": "Command Prompt"},
                    "command prompt": {"type": "exe", "exe": "cmd.exe", "display": "Command Prompt"},
                    "notepad": {"type": "exe", "exe": "notepad.exe", "display": "Notepad"},
                    "catatan": {"type": "exe", "exe": "notepad.exe", "display": "Notepad"},
                    "calculator": {"type": "exe", "exe": "calc.exe", "display": "Kalkulator"},
                    "kalkulator": {"type": "exe", "exe": "calc.exe", "display": "Kalkulator"},
                    "calc": {"type": "exe", "exe": "calc.exe", "display": "Kalkulator"},
                    "explorer": {"type": "exe", "exe": "explorer.exe", "display": "File Explorer"},
                    "file manager": {"type": "exe", "exe": "explorer.exe", "display": "File Explorer"},
                    "berkas": {"type": "exe", "exe": "explorer.exe", "display": "File Explorer"},
                    "folder": {"type": "exe", "exe": "explorer.exe", "display": "File Explorer"},
                    "spotify": {"type": "exe", "exe": "spotify.exe", "display": "Spotify"},
                    "musik": {"type": "exe", "exe": "spotify.exe", "display": "Spotify"},
                    "whatsapp": {"type": "protocol", "target": "whatsapp:", "display": "WhatsApp"},
                    "wa": {"type": "protocol", "target": "whatsapp:", "display": "WhatsApp"},
                    "settings": {"type": "protocol", "target": "ms-settings:", "display": "Pengaturan Windows"},
                    "pengaturan": {"type": "protocol", "target": "ms-settings:", "display": "Pengaturan Windows"},
                    "task manager": {"type": "exe", "exe": "taskmgr.exe", "display": "Task Manager"},
                    "taskmgr": {"type": "exe", "exe": "taskmgr.exe", "display": "Task Manager"},
                    "control panel": {"type": "exe", "exe": "control.exe", "display": "Control Panel"},
                    "word": {"type": "exe", "exe": "winword.exe", "display": "Microsoft Word"},
                    "excel": {"type": "exe", "exe": "excel.exe", "display": "Microsoft Excel"},
                    "git bash": {"type": "exe", "exe": "git-bash.exe", "display": "Git Bash"}
                }),
                "param_type": "json_object",
                "description": "Mapping alias aplikasi ke binary / URL target"
            },
            {
                "param_key": "response_template",
                "param_value": "Membuka {display_name}, Bos.",
                "param_type": "string",
                "description": "Template respons suara TTS"
            }
        ]
    },
    {
        "capability_key": "type_antigravity",
        "category": "developer_tools",
        "display_name": "Input & Perintah Antigravity",
        "description": "Mengetikkan perintah teks secara otomatis ke jendela agen Antigravity / VS Code.",
        "executor": "shell_keystroke",
        "is_enabled": True,
        "requires_confirm": False,
        "layout_format": None,
        "params": [
            {
                "param_key": "triggers",
                "param_value": json.dumps([
                    r"ketik\s+di\s+antigravity\s+(.+)",
                    r"ketik\s+ke\s+antigravity\s+(.+)",
                    r"ketik\s+pada\s+antigravity\s+(.+)",
                    r"perintahkan\s+agen\s+(.+)",
                    r"perintah\s+ke\s+agen\s+(.+)",
                    r"suruh\s+antigravity\s+(.+)",
                    r"suruh\s+agen\s+(.+)",
                    r"tulis\s+di\s+antigravity\s+(.+)",
                    r"tulis\s+ke\s+antigravity\s+(.+)",
                    r"input\s+ke\s+antigravity\s+(.+)"
                ]),
                "param_type": "json_array",
                "description": "Daftar triggers untuk mengetik ke Antigravity"
            },
            {
                "param_key": "target_windows",
                "param_value": json.dumps(["Antigravity", "Visual Studio Code", "Code"]),
                "param_type": "json_array",
                "description": "Nama window target yang difokuskan"
            },
            {
                "param_key": "response_template",
                "param_value": "Mengetikkan perintah ke agen Antigravity, Bos.",
                "param_type": "string",
                "description": "Template respons suara TTS"
            }
        ]
    },
    {
        "capability_key": "open_task_hub",
        "category": "productivity",
        "display_name": "Task & Agenda Dynamic UI Hub",
        "description": "Membuka flyout UI interaktif berisi daftar tugas dan agenda developer.",
        "executor": "dynamic_ui_flyout",
        "is_enabled": True,
        "requires_confirm": False,
        "layout_format": {
            "type": "adaptive_card",
            "schema_version": "1.3",
            "title": "Locomo Task Hub"
        },
        "params": [
            {
                "param_key": "triggers",
                "param_value": json.dumps([
                    r"buka\s+task\s+menu",
                    r"buka\s+menu\s+task",
                    r"buka\s+daftar\s+tugas",
                    r"buka\s+task",
                    r"tampilkan\s+task",
                    r"tampilkan\s+tugas",
                    r"buka\s+agenda",
                    r"task\s+menu",
                    r"daftar\s+tugas"
                ]),
                "param_type": "json_array",
                "description": "Triggers untuk membuka UI Task Hub"
            },
            {
                "param_key": "response_template",
                "param_value": "Membuka Task Hub di samping layar, Bos.",
                "param_type": "string",
                "description": "Template respons suara TTS"
            }
        ]
    },
    {
        "capability_key": "wake_word_greet",
        "category": "voice_interaction",
        "display_name": "Wake Word Greeting & Standby Listener",
        "description": "Merespon sapaan pemicu suara awal ('Hey Locomo' / 'Halo iBot') dan mengaktifkan mode dengar.",
        "executor": "voice_greeting",
        "is_enabled": True,
        "requires_confirm": False,
        "layout_format": None,
        "params": [
            {
                "param_key": "triggers",
                "param_value": json.dumps([
                    r"hey\s+locomo",
                    r"hai\s+locomo",
                    r"halo\s+locomo",
                    r"hei\s+locomo",
                    r"ok\s+locomo",
                    r"hey\s+ibot",
                    r"hai\s+ibot",
                    r"halo\s+ibot",
                    r"hei\s+ibot",
                    r"ibot"
                ]),
                "param_type": "json_array",
                "description": "Triggers untuk wake word"
            },
            {
                "param_key": "response_template",
                "param_value": "Halo {user_salutation}, ada yang bisa saya bantu?",
                "param_type": "string",
                "description": "Template sambutan saat wake word terdeteksi"
            }
        ]
    }
]

def seed_database(db_url: str):
    print(f"\n[Seeder] Menghubungkan ke: {db_url}")
    try:
        conn = psycopg2.connect(db_url)
        cur = conn.cursor()

        for cap in CAPABILITIES_DATA:
            cur.execute("""
                INSERT INTO agent_capabilities (
                    capability_key, category, display_name, description, executor, is_enabled, requires_confirm, layout_format, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (capability_key) DO UPDATE SET
                    category = EXCLUDED.category,
                    display_name = EXCLUDED.display_name,
                    description = EXCLUDED.description,
                    executor = EXCLUDED.executor,
                    is_enabled = EXCLUDED.is_enabled,
                    requires_confirm = EXCLUDED.requires_confirm,
                    layout_format = EXCLUDED.layout_format
                RETURNING id;
            """, (
                cap["capability_key"],
                cap["category"],
                cap["display_name"],
                cap["description"],
                cap["executor"],
                cap["is_enabled"],
                cap["requires_confirm"],
                json.dumps(cap["layout_format"]) if cap["layout_format"] else None
            ))
            cap_id = cur.fetchone()[0]

            for p in cap.get("params", []):
                cur.execute("""
                    INSERT INTO capability_params (
                        capability_id, param_key, param_value, param_type, description, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (capability_id, param_key) DO UPDATE SET
                        param_value = EXCLUDED.param_value,
                        param_type = EXCLUDED.param_type,
                        description = EXCLUDED.description,
                        updated_at = NOW();
                """, (
                    cap_id,
                    p["param_key"],
                    p["param_value"],
                    p["param_type"],
                    p.get("description", "")
                ))

        # Update global_agent_configs for wake_word
        cur.execute("""
            INSERT INTO global_agent_configs (config_key, config_value, data_type)
            VALUES ('wake_word_phrase', 'Hey, Locomo', 'string')
            ON CONFLICT (config_key) DO UPDATE SET config_value = EXCLUDED.config_value;
        """)

        conn.commit()
        cur.close()
        conn.close()
        print(f"[Seeder] Sukses seeding {len(CAPABILITIES_DATA)} capabilities ke {db_url}")
    except Exception as e:
        print(f"[Seeder] Error seeding ke {db_url}: {e}")

def main():
    for db_url in DATABASES:
        seed_database(db_url)

if __name__ == "__main__":
    main()
