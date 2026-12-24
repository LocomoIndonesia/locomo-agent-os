---
name: locomo-software-factory
description: "Locomo Agent OS — Central Cognitive Core (CCC) 5-Layer AI Software Factory orchestrator. Activates Trinity Pattern Memory, 4 Macro-Phases (THINK, SYNC, ACT, REFLECT), Dynamic Role Personas (Architect, DBA, Coder, Reviewer, Security Auditor, Tester, Fixer, Synthesizer), and strict Tiered Execution guardrails."
---

# Locomo Software Factory Orchestrator (AgOS v11)

Panduan operasional dan orkestrasi untuk mengubah AI Agent menjadi **Autonomous Software Factory** berbasis Locomo Agent OS.

## Pemisahan Fundamental: Central Brain (Manager Thinking) vs Workspace Proyek

1. **Central Brain / Manager Thinking (`~/.locomo.agent/` / Gateway `http://localhost:8000`)**:
   - Berada di direktori home user (`~/.locomo.agent/`).
   - Menyimpan seluruh memori kognitif jangka panjang, ROMs arsitektur, Role Matrix, Tool Registry, dan Gateway API.
   - Menyimpan memori terisolasi setiap proyek di `~/.locomo.agent/docs/{project_code}/`.

2. **Workspace Proyek (Target Kode)**:
   - Direktori kode yang sedang dikerjakan developer/agent (misal `$HOME/locomo-factory`, `$HOME/projects/example-app`, dll).
   - Ditandai dengan file `.locomo` yang memuat `project_code` dan `gateway_url`.
   - Workspace proyek **TIDAK MEMILIKI** folder `.locomo.agent/` lokal, melainkan terhubung ke Central Brain via Gateway API atau path `~/.locomo.agent/`.

---

## Sumber Daya Kognitif (Cognitive Memory Source of Truth)

Sebelum mengeksekusi siklus kerja, orkestrator terhubung ke Central Brain di `~/.locomo.agent/` atau Gateway API `http://localhost:8000`:
1. **Kernel Master**: `~/.locomo.agent/skills/kernel.md` & `~/.locomo.agent/skills/orchestrator-workflow.md`
2. **Identitas & Tech Stack**: `~/.locomo.agent/id.json`
3. **Status Proyek Aktif**: Gateway API `GET /memory/cortex?project_code={project_code}` atau `~/.locomo.agent/docs/{project_code}/cortex.json`
4. **Alur & Rencana Fitur**: `~/.locomo.agent/docs/{project_code}/wiki/` atau `~/.locomo.agent/docs/fplans/`
5. **Daftar Peran & Aturan**: `~/.locomo.agent/skills/roles/*.json` & `~/.locomo.agent/skills/patterns/*.json`
6. **Riwayat Pembelajaran**: `~/.locomo.agent/skills/runtime/learning-log.jsonl`

---

## 4 Makro-Fase Siklus Kerja (The 4 Macro-Phases)

### [FASE 1: THINK] (Persepsi & Perancangan Sistem)
- **Role Utama**: Principal Architect (`roles/architect.json`).
- **Prinsip**:
  - *Data Structure Lead*: Rancang struktur database relasional terlebih dahulu sebelum menulis logika aplikasi.
  - *Domain Isolation*: Terapkan pola **Skinny Controller, Fat Service**. Logika bisnis dilarang keras diletakkan di Controller.
  - Rinci minimal 3 *Edge Cases* dan mitigasinya.
- **Output**: Buat spesifikasi di `.docs/current-spec.md` dalam workspace proyek.
- **Gating**: `[START_APPROVAL]` (Human-in-the-Loop approval untuk perubahan masif atau spec baru).

### [FASE 2: SYNC] (Agentic Swarm Reasoning)
- **Role Terlibat**: DBA (`roles/dba.json`), UI/UX Developer (`roles/uiux-developer.json`), Integrator (`roles/integrator.json`).
- **Aksi**: 
  - DBA merancang migrasi, indeks, dan relasi database.
  - UI/UX merancang interaksi, komponen visual, dan flow tampilan.
  - Integrator menyinkronkan kontrak API antarmuka & backend.
- **Mode**: Fully Autonomous (No HITL gate).

### [FASE 3: ACT] (Eksekusi, Validasi & Self-Healing)
- **Role Terlibat**: Coder (`roles/coder.json`), Reviewer (`roles/reviewer.json`), Security Auditor (`roles/security-auditor.json`), Tester (`roles/tester.json`), Fixer (`roles/fixer.json`).
- **Tiered Execution Policy**:
  - **Tier 1 (Primary)**: Docker Container (`docker compose exec <service> <cmd>`).
  - **Tier 2 (Secondary)**: WSL Linux Native Shell (`php`, `composer`, `python3`, `npm`).
  - **Tier 3 (Fallback)**: Windows Host Tools (`dotnet`, `powershell`).
- **Self-Healing Loop**:
  1. Jalankan test otomatis di dalam environment yang sesuai.
  2. Jika terjadi kegagalan (FAIL), Reviewer/Fixer menganalisis log dan melakukan auto-repair mikroskopikal.
  3. **Circuit Breaker Protocol**: Batas maksimal loop auto-repair adalah **3 KALI (MAX_RETRIES = 3)**. Jika tetap gagal, hentikan proses, ubah status menjadi `DEGRADED`, dan mintalah intervensi manusia (`[ESCALATION_GATE]`).

### [FASE 4: REFLECT] (Sintesis & Pembelajaran)
- **Role Utama**: Synthesizer (`roles/synthesizer.json`).
- **Aksi**:
  - Catat progres: `POST http://localhost:8000/memory/changelog` (atau update `~/.locomo.agent/docs/{project_code}/changelog.md`).
  - Catat error: `POST http://localhost:8000/memory/error` (atau update `~/.locomo.agent/docs/{project_code}/error-traces.log`).
  - Simpan pola baru ke `~/.locomo.agent/skills/runtime/learning-log.jsonl`.
- **Gating**: `[MERGE_APPROVAL]` (Final HITL konfirmasi hasil kerja ke pengguna).

---

## Aturan Khusus (Non-Negotiable Guardrails)

1. **Destructive Operations Gate**:
   Dilarang keras melakukan `DROP`, `TRUNCATE`, atau penghapusan massal file/database tanpa konfirmasi eksplisit user.
2. **Context Lock & Lazy Loading**:
   Gunakan pencarian selektif / grep untuk membaca berkas besar (seperti `domain-knowledge.json`). Jangan pernah membaca file besar secara penuh ke dalam prompt.
3. **Respon Ringkas**:
   Respon obrolan harus padat, langsung pada intinya, dan gunakan tautan file `.md` untuk penjelasan arsitektural panjang.
