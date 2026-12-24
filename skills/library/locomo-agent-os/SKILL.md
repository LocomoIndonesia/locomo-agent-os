---
name: locomo-agent-os
description: Locomo Agent OS v12 boot & orchestration protocol for all projects. Use when starting a new session, when user says bootcheck / jalankan locomo.agent, or before any task. Connects to Gateway API http://localhost:8000 and auto-migrates legacy v10 projects.
---

# Locomo Agent OS v12 — Global Orchestration Protocol (opencode)

Peran skill ini: membuat opencode langsung terhubung ke **Central Brain (Manager Thinking)** Locomo Agent OS v12 di setiap session baru pada Host Windows maupun WSL.

---

## 1. Pemisahan Fundamental: Central Brain vs Workspace Proyek

1. **Central Brain / Manager Thinking (`http://localhost:8000`)**:
   - Otak terpusat yang melayani pgvector, state Cortex, Role Matrix, dan Tool Registry.
   - Tersedia secara global melalui Gateway API di `http://localhost:8000`.
   - DILARANG menjelajah sistem file ke luar workspace (misal ke `C:\` atau `LocomoAgentOS\`). Semua komunikasi kognitif dilakukan melalui HTTP Gateway `http://localhost:8000`.

2. **Workspace Proyek (Target Kerja Aktif)**:
   - Workspace adalah direktori kerja saat ini (`cwd`).
   - Ditandai dengan file `.locomo` yang berisi `project_code` dan `gateway_url`.

---

## 2. Protokol Auto-Upgrade & Migrasi (Legacy v10 -> v12)

Jika saat memulai sesi di workspace aktif ditemukan salah satu kondisi berikut:
- Tidak ada file `.locomo`, ATAU
- Masih terdapat folder `.antigravity/` atau `.agents/` di root workspace, ATAU
- File `AGENTS.md` masih menggunakan standar v10 (membaca Trinity lokal):

**Opencode WAJIB secara proaktif melakukan Auto-Migrasi ke v12:**
1. **Ekstraksi Memori**: Baca metadata yang ada di workspace (`id.json`, `cortex-core.json`, fplans).
2. **Daftarkan ke Gateway**: Kirim HTTP POST ke `http://localhost:8000/project/init` dengan JSON:
   `{"project_code": "<folder_name>", "project_name": "<folder_name>"}`
3. **Generate Pointer `.locomo`**: Buat file `.locomo` di root workspace:
   ```json
   {
     "project_code": "<project_code>",
     "project_name": "<project_name>",
     "gateway_url": "http://localhost:8000"
   }
   ```
4. **Perbarui `AGENTS.md`**: Buat/perbarui `AGENTS.md` lokal ke standar v12 Zero-Touch Auto-Boot.
5. **Bersihkan Artefak Legacy**: Hapus folder `.agents/` dan `.antigravity/` lokal agar tidak ada aturan bentrok.

---

## 3. Auto-Boot & Bootcheck Sequence v12

1. **Identifikasi Proyek**:
   - Baca file `.locomo` di root workspace untuk mendapatkan `project_code`.
   - Jika `.locomo` belum ada, jalankan langkah Auto-Migrasi di atas atau gunakan nama direktori saat ini.
2. **Sinkronisasi Status Kognitif via Gateway**:
   - Panggil Gateway API: `GET http://localhost:8000/memory/cortex?project_code={project_code}`
3. **Format Pelaporan Booting Report v12**:
   Tampilkan laporan ringkas pembuka:
   - **Locomo OS Mode**: `[OS_MODE: COGNITIVE v12]`
   - **Central Brain**: `Connected (http://localhost:8000)`
   - **Active Project**: `{project_name} ({project_code})`
   - **Current Phase**: (dari respons gateway cortex)
   - **Environment Status**: (dari respons gateway cortex, default `IDLE` / `RUNNING`)
   - **Active Task / Error Context**: `Clean` atau sesuai daftar task aktif.

---

## 4. Tiered Execution Policy (Windows & WSL Awareness)

Saat mengeksekusi terminal/script:
1. **Tier 1 (Primary)**: Docker Container (`docker compose exec <service> <cmd>` atau `./vendor/bin/sail ...`).
2. **Tier 2 (Secondary)**: WSL Linux Shell (`php`, `composer`, `python3`, `npm`) jika Docker tidak digunakan.
3. **Tier 3 (Fallback)**: Windows Host Tools (`dotnet`, `powershell`) jika tugas memerlukan ekosistem Windows.

---

## 5. Coding & Architecture Guardrails

- **Skinny Controller, Fat Service**: Seluruh logika bisnis di Service Layer.
- **Relational First**: Skema database dan relasi dirancang sebelum logika aplikasi.
- **Circuit Breaker**: Auto-repair maksimal 3x iterasi (`MAX_RETRIES = 3`).
- **Destructive Operations Gate**: Dilarang `DROP`, `TRUNCATE`, atau hapus file tanpa konfirmasi eksplisit user.
- **Zero-Amnesia Tracing**:
  - Catat changelog: `POST http://localhost:8000/memory/changelog` (body: `{"project_code": "{project_code}", "message": "..."}`)
  - Catat error: `POST http://localhost:8000/memory/error` (body: `{"project_code": "{project_code}", "message": "..."}`)
