<!-- locomo-agent-os:bootstrap:start version=12.5.0 -->
# Locomo Agent OS Auto-Boot & Continuity Rules (v12.5.0)

Setiap kali sesi obrolan baru dimulai di dalam workspace ini, Agen AI apa pun (AntiGravity, Claude Code, Gemini CLI, Codex, Cursor, OpenCode, Aider, OpenClaw) **WAJIB** secara proaktif menjalankan protokol **Zero-Touch & Zero-Amnesia** sebelum menjawab user:

## 1. Zero-Touch Auto-Boot Sequence (Auto-Init / Auto-Resync)
- **Langkah 1: Auto-Load & Version Sync**
  - Panggil `POST http://127.0.0.1:8000/project/ensure` (atau MCP tool `ensure_project_context` / CLI `locomo ensure`).
  - Jika project belum terdaftar -> otomatis diinisiasi (`INITIALIZED`); jika sudah ada -> resync (`RESYNCED`).
  - Jika versi `.locomo` / `AGENTS.md` tertinggal dari Gateway -> otomatis diperbarui tanpa menimpa aturan kustom Anda.
- **Langkah 2: Pelaporan Continuity di Awal Chat**
  - **Locomo OS Mode**: `[OS_MODE: COGNITIVE v12.5.0]`
  - **Active Project**: `Locomo Agent OS Kernel` (`locomo-agent`)
  - **Current Phase / Last Work Done / Active Task**: (dari cortex & changelog)

## 2. Smart Environment Awareness (WSL2 SSoT + Windows Mirror)
- **WSL/Linux Root:** `/home/dev360_03/locomo-factory/locomo.agent-project`
- **Windows Root:** `\\wsl.localhost\Ubuntu\home\dev360_03\locomo-factory\locomo.agent-project`
*Instruksi:*
- Seluruh state proyek (`cortex.json`, `changelog.md`, `error-traces.log`, vector) **WAJIB** dibaca/ditulis melalui Gateway API (`http://127.0.0.1:8000`) atau MCP.
- Jika WSL2 dan Windows sama-sama tersedia, WSL2 `~/.locomo.agent` adalah **Single Source of Truth (SSoT)**.
- **DILARANG** menulis `cortex.json`, `changelog.md`, atau kredensial ke `C:\Users\<user>\.locomo.agent\docs\`. Jika tool Windows butuh akses file langsung, wajib gunakan UNC path WSL2 dari `mirror-bridge.json` (`\\wsl.localhost\<distro>\home\<user>\.locomo.agent\docs`).

## 3. Zero-Amnesia Reporting (Mandatory `X-Agent-Name`)
Setiap selesai task atau menemukan error krusial, laporkan ke Gateway dengan header **`X-Agent-Name: <nama_agen>`**:
- `POST http://127.0.0.1:8000/memory/changelog` (body: `{"project_code": "locomo-agent", "message": "..."}`)
- `POST http://127.0.0.1:8000/memory/error` (body: `{"project_code": "locomo-agent", "message": "..."}`)
- `POST http://127.0.0.1:8000/memory/cortex/transition`
- `POST http://127.0.0.1:8000/memory/store` untuk menyimpan keputusan/pengetahuan penting ke `locomo_memory` (`qwen3-embedding:0.6b`, 1024-dim, `AD-015`).

## 4. Security Guardrail (`AD-017`)
Dilarang menulis API key, password, SSH key, atau `.env` produksi plaintext ke chat, `changelog.md`, atau `cognitive_memories`.
<!-- locomo-agent-os:bootstrap:end -->

## 5. Standard Workspace Folder Contract (Dot-Prefixed `.`)
Seluruh artifak kerja milik `locomo.agent` di dalam workspace proyek **WAJIB** menggunakan awalan titik (`.`) agar terpisah tegas dari source code proyek:
- `.locomo` *(file JSON)*: Pointer SSoT identitas proyek & hierarki.
- `.agents/`: Kontrak deklaratif (`locomo/packs/` untuk Ontology/Workflow/VerifierGate), skill lokal (`skills/`), dan aturan (`rules/`).
- `.docs/`: Riset, arsitektur, spesifikasi (`specs/`), ADR (`adr/`), dan fallback `.docs/.locomo/`.
- `.db-migrations/`: Draft/staging skrip SQL buatan agent (migrasi final tetap mengikuti folder resmi framework proyek jika ada).
- `.reports/`: Laporan audit, code review, security scan, dan test evidence.
- `.scratch/`: Skrip sekali pakai & eksperimen sementara *(wajib `.gitignore`)*.
- `.locomo-cache/`: Cache lokal scanner/probe host *(wajib `.gitignore`)*.
Dilarang membuat folder bebas non-standar di root proyek (`tmp_scripts/`, `notes/`, `ai_docs/`, dll.).
