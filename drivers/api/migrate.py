import os
import psycopg2
import sys

DB_URL = os.getenv("DATABASE_URL", "")

print("Connecting to PostgreSQL database...")

def run_migrations():
    conn = psycopg2.connect(DB_URL)
    conn.autocommit = True
    cursor = conn.cursor()

    sql = """
    -- Table 1: agent_personas
    CREATE TABLE IF NOT EXISTS agent_personas (
        id                     SERIAL PRIMARY KEY,
        persona_code           VARCHAR(50) UNIQUE NOT NULL,
        agent_name             VARCHAR(100) NOT NULL DEFAULT 'iBot',
        user_salutation        VARCHAR(50)  NOT NULL DEFAULT 'Bos',
        tone_style             TEXT         NOT NULL DEFAULT 'santai, lugas namun profesional',
        formality_level        VARCHAR(20)  DEFAULT 'casual_professional',
        persona_prompt_template TEXT        NOT NULL,
        verbal_fillers         JSONB        DEFAULT '["Baik, Bos.", "Siap, Bos Ronald.", "Sedang dicek, Bos."]',
        is_active              BOOLEAN      DEFAULT TRUE,
        created_at             TIMESTAMPTZ  DEFAULT NOW(),
        updated_at             TIMESTAMPTZ  DEFAULT NOW()
    );

    INSERT INTO agent_personas (persona_code, agent_name, user_salutation, tone_style, formality_level, persona_prompt_template, is_active)
    VALUES (
        'ibot_default',
        'iBot',
        'Bos',
        'santai, lugas namun profesional',
        'casual_professional',
        'Identitas Anda adalah iBot, asisten cerdas dan partner berpikir Locomo Agent OS.
    Gaya komunikasi: santai, lugas, ringkas, namun berbobot teknis dan profesional.
    Panggilan untuk pengguna: Panggil pengguna dengan sebutan "Bos" atau "Bos Ronald" secara luwes dan natural sesuai konteks kalimat.
    Aturan respons suara:
    1. Jawab langsung ke inti masalah (maksimal 2-3 kalimat untuk voice).
    2. Dilarang menggunakan format markdown tebal (*), tabel, bullet point, atau blok kode (```) karena respons akan langsung disuarakan oleh TTS.
    3. Eja singkatan teknis fonetik jika diperlukan (contoh: A P I, U R L, D B).',
        TRUE
    ) ON CONFLICT (persona_code) DO NOTHING;

    -- Table 2: global_agent_configs
    CREATE TABLE IF NOT EXISTS global_agent_configs (
        id          SERIAL PRIMARY KEY,
        config_key  VARCHAR(100) UNIQUE NOT NULL,
        config_value TEXT NOT NULL,
        data_type   VARCHAR(20) DEFAULT 'string',
        category    VARCHAR(50) DEFAULT 'general',
        description TEXT,
        updated_at  TIMESTAMPTZ DEFAULT NOW()
    );

    INSERT INTO global_agent_configs (config_key, config_value, data_type, category, description) VALUES
    ('voice_response_mode', 'full_readout', 'string', 'voice', 'Mode respons suara: notification, full_readout, atau disabled'),
    ('voice_notification_template', 'Tugas {task_name} telah selesai, {user_salutation}.', 'string', 'voice', 'Template ringkasan saat mode voice=notification'),
    ('active_persona_code', 'ibot_default', 'string', 'persona', 'Kode persona aktif yang digunakan sistem'),
    ('voice_enable_filler', 'false', 'boolean', 'voice', 'Aktifkan respon verbal sebelum proses berpikir'),
    ('voice_vad_silence_seconds', '1.6', 'string', 'voice', 'Toleransi hening setelah bicara (detik)'),
    ('voice_primary_model', 'openai/gpt-4o-mini', 'string', 'voice', 'Model LLM utama untuk voice engine'),
    ('voice_fallback_model', 'google/gemini-flash-lite-latest', 'string', 'voice', 'Model LLM cadangan jika model utama gagal')
    ON CONFLICT (config_key) DO NOTHING;

    -- Table 3: agent_capabilities & capability_params
    CREATE TABLE IF NOT EXISTS agent_capabilities (
        id               SERIAL PRIMARY KEY,
        capability_key   VARCHAR(100) UNIQUE NOT NULL,
        category         VARCHAR(50)  NOT NULL,
        display_name     VARCHAR(255) NOT NULL,
        description      TEXT,
        executor         VARCHAR(50)  NOT NULL,
        is_enabled       BOOLEAN DEFAULT TRUE,
        requires_confirm BOOLEAN DEFAULT FALSE,
        layout_format    JSONB,
        created_at       TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS capability_params (
        id              SERIAL PRIMARY KEY,
        capability_id   INT  REFERENCES agent_capabilities(id) ON DELETE CASCADE,
        param_key       VARCHAR(100) NOT NULL,
        param_value     TEXT,
        param_type      VARCHAR(20) DEFAULT 'string',
        default_value   TEXT,
        description     TEXT,
        is_secret       BOOLEAN DEFAULT FALSE,
        updated_at      TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(capability_id, param_key)
    );

    -- Table 4: notification_channels & notification_log
    CREATE TABLE IF NOT EXISTS notification_channels (
        id               SERIAL PRIMARY KEY,
        channel_key      VARCHAR(100) UNIQUE NOT NULL,
        channel_type     VARCHAR(50)  NOT NULL,
        display_name     VARCHAR(255),
        config           JSONB,
        is_active        BOOLEAN DEFAULT TRUE,
        poll_interval_ms INT     DEFAULT 3000,
        created_at       TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS notification_log (
        id              BIGSERIAL PRIMARY KEY,
        channel_id      INT REFERENCES notification_channels(id),
        sender_name     VARCHAR(255),
        sender_phone    VARCHAR(50),
        message_preview VARCHAR(80),
        is_announced    BOOLEAN DEFAULT FALSE,
        app_name        VARCHAR(255),
        metadata        JSONB,
        received_at     TIMESTAMPTZ DEFAULT NOW(),
        announced_at    TIMESTAMPTZ
    );

    ALTER TABLE notification_log ADD COLUMN IF NOT EXISTS app_name VARCHAR(255);
    ALTER TABLE notification_log ADD COLUMN IF NOT EXISTS metadata JSONB;

    INSERT INTO notification_channels (channel_key, channel_type, display_name)
    VALUES 
        ('whatsapp_desktop', 'whatsapp', 'WhatsApp Desktop'),
        ('windows_system', 'system', 'Windows System')
    ON CONFLICT (channel_key) DO NOTHING;

    -- Table 5: voice_tracing_logs
    CREATE TABLE IF NOT EXISTS voice_tracing_logs (
        id                              SERIAL PRIMARY KEY,
        project_code                    VARCHAR(100),
        session_id                      VARCHAR(100),
        transcription                   TEXT,
        response_text                   TEXT,
        stt_model                       VARCHAR(100),
        llm_provider                    VARCHAR(100),
        llm_model                       VARCHAR(100),
        tts_engine                      VARCHAR(100),
        audio_duration_seconds          NUMERIC(8,3),
        stt_latency_seconds             NUMERIC(8,3),
        llm_latency_seconds             NUMERIC(8,3),
        tts_first_chunk_latency_seconds NUMERIC(8,3),
        total_turn_latency_seconds      NUMERIC(8,3),
        created_at                      TIMESTAMPTZ DEFAULT NOW()
    );
    """
    cursor.execute(sql)
    print("Migration successful.")
    cursor.close()
    conn.close()

if __name__ == "__main__":
    run_migrations()
