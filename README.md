# Locomo Agent OS (v12.5)

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Status](https://img.shields.io/badge/Visibility-Public_Open--Source-brightgreen.svg)](https://github.com/LocomoIndonesia/locomo-agent-os)
[![Version](https://img.shields.io/badge/Release-v12.5.0_Control_Plane-indigo.svg)](CHANGELOG.md)

> **Multi-Agent Cognitive Orchestration Platform & Local-First AI Software Factory.**
> Menghubungkan berbagai agen AI coding (`Antigravity`, `Codex`, `OpenCode`, `OpenClaw`, dll.) dan client desktop/suara (`LocomoVoice`) ke satu *Central Brain* dengan memori semantik lokal, isolasi proyek *Zero-Bleed*, *Live Stream Event Bus*, dan *WikiSkill*.

---

## Visi & Filosofi

Model AI bersifat *interchangeable* — **Harness dan Context Layer adalah aset inti** (`Agent = Model + Harness`). Locomo Agent OS dibangun sebagai platform orkestrasi netral dan terbuka di atas Docker / WSL / Windows:

- **Agent-Agnostic:** `Antigravity`, `Codex`, `OpenCode`, dan `OpenClaw` semuanya adalah *klien* platform, bukan pemiliknya.
- **Zero-Bleed Multi-Tenant:** Banyak proyek dikelola paralel tanpa konteks saling bocor (`context_boundary` per proyek).
- **Local-First Semantic Memory:** Embedding 100% lokal via Ollama (`qwen3-embedding:0.6b`, `VECTOR(1024)` native — `AD-015`) di PostgreSQL 15 + `pgvector` HNSW — **zero pseudo-hashing**.
- **Dev-First Pipeline:** Isolasi penuh antara sandbox `DEV` (`:8100`, DB `locomo_memory_dev`) dan runtime stabil `LIVE` (`:8000`, DB `locomo_memory`).
- **Zero-Amnesia Continuity:** Setiap fase kognitif, progres, keputusan arsitektur, dan error tercatat terstruktur melalui Gateway API & MCP.
- **Open Ecosystem (*Dual-Mode Access*):** Terintegrasi opsional dengan pustaka global **`locomo.id/mcp`** — siapa pun dapat mengakses `locomo.id/mcp` secara langsung (*Mode A*) tanpa wajib menginstall `locomo.agent` OS, sementara `locomo.agent` OS memberi peningkatan *offline-first*, privasi lokal, dan *verification receipts* (*Mode B*).

---

## Arsitektur Sistem

```text
  [Antigravity]   [Codex]   [OpenCode]   [OpenClaw]   [LocomoVoice WPF]
        │            │          │            │               │
        └────────────┴──────────┴────────────┴───────────────┘
                         HTTP / MCP / WebSocket
                                   ▼
            ┌─────────────────────────────────────────────┐
            │   Locomo Gateway (FastAPI) — Central Brain  │
            │       DEV :8100   │   LIVE :8000            │
            │                                             │
            │  cortex · agents · voice · skills · mcp     │
            │  registry · scheduler · finops · events     │
            │  models_engine · productivity · integrations│
            │  Daemons: scheduler · graphify · watchdog   │
            └──────────────────────┬──────────────────────┘
                                   │
              ┌────────────────────┴────────────────────┐
              ▼                                         ▼
  ┌───────────────────────┐                 ┌───────────────────────┐
  │ PostgreSQL 15         │                 │ Ollama Local (:11434) │
  │ + pgvector HNSW       │                 │ qwen3-embedding:0.6b  │
  │ VECTOR(1024) (AD-015) │                 │ 100% lokal (zero-API) │
  └───────────────────────┘                 └───────────────────────┘
```

---

## Peta Direktori Repositori

| Path | Peran |
|---|---|
| `drivers/api/domains/` | Modul domain FastAPI Gateway (`cortex`, `agents`, `voice`, `skills`, `mcp`, `registry`, `scheduler`, `finops`, `models_engine`, `productivity`, `integrations`, `events`, `system_overview`) |
| `drivers/api/core/` | Konfigurasi SSOT (`config.py`), PostgreSQL (`database.py`), Policy Engine (`policy.py`), Hash-Chained Audit (`audit_chain.py`), DLP (`dlp.py`), dan Auth (`auth.py`) |
| `drivers/api/utils/` | Path resolver lintas WSL/Windows & ignore rules |
| `drivers/docker-compose*.yml` | Stack container `LIVE` & `DEV` (menggunakan variabel `.env`, tanpa secret hardcoded) |
| `clients/LocomoVoice/` | WPF Desktop Companion client (WASAPI Shared, VAD, Wake Word `"Hey, Locomo"`) |
| `cli/` & `locomo` | Antarmuka CLI lintas host (`locomo`, `locomo.py`, `locomo.cmd`) |
| `skills/` | Library *WikiSkill*, role definitions, hooks, dan pattern aturan arsitektur |
| `scripts/` | Skrip operasional, migrasi, dan deployment pipeline `DEV → LIVE` |
| `docs/wiki/` | Wiki ringkas & panduan navigasi untuk developer maupun AI agent |
| `docs/architecture/` | **Arsip lengkap 19 dokumen rancangan v12** (`F0-00`, `F1-01` s/d `F6-01`, `API_MAP`, `00-INDEX`) |
| `docs/research/` | **Arsip lengkap 6 dokumen riset strategis** (Central Brain, WikiSkill, Generative UI, ACE/SDD/Proactive/LLM Wiki, Cloud MCP Sync, `locomo.id/mcp` UX) |

---

## Konstanta Arsitektur v12.5 (`AD-001`–`AD-018`)

| Komponen | Spesifikasi |
|---|---|
| Embedding Provider | Ollama lokal (`http://localhost:11434` / `http://ollama-local:11434`) |
| Canonical Embedding Model (`AD-015`) | **`qwen3-embedding:0.6b`** (dedicated embedding, ~639 MB — menggantikan `qwen2.5:1.5b` LLM generatif) |
| Vector Dimension (`AD-015`) | Tepat **`1024`** (`embedding_v2 VECTOR(1024)`, HNSW `vector_cosine_ops`; kolom legacy `1536` dipertahankan selama transisi Blue-Green) |
| OS Control Plane (`AD-018`, `v12.5.0`) | Decoupled Service & MCP Registry (`<slug>__<tool>`), Schema Pinning (`OWASP MCP03`), PG15 `SKIP LOCKED` Scheduler, AI FinOps, HMAC Webhooks, & Audit Chain |
| DEV Gateway | Port `127.0.0.1:8100` / `8101` — DB `locomo_memory_dev` (termasuk endpoint bootstrap) |
| LIVE Gateway | Port `127.0.0.1:8000` / `8001` — DB `locomo_memory` (bootstrap endpoints dikecualikan) |
| Audio / Wake Word | `"Hey, Locomo"` (ONNX lokal), Two-State (`Standby ⇄ Active Live-Stream`) |
| Fallback Rule | **Zero pseudo-hashing** — kegagalan model wajib me-raise error eksplisit |

---

## Mulai Cepat

Panduan lengkap tersedia di [docs/wiki/Getting-Started.md](docs/wiki/Getting-Started.md).

```bash
# 1. Clone repositori publik
git clone https://github.com/LocomoIndonesia/locomo-agent-os.git
cd locomo-agent-os

# 2. Salin template environment & isi POSTGRES_PASSWORD lokal Anda (jangan commit .env)
cp drivers/.env.example drivers/.env

# 3. Pastikan layanan pgvector & Ollama (qwen3-embedding:0.6b) berjalan
# 4. Cek kesehatan Gateway DEV / LIVE
curl http://localhost:8100/health
curl http://localhost:8000/health
```

---

## Dokumentasi & Arsip Rancangan

### Wiki (`docs/wiki/`) & Release Notes
- [CHANGELOG.md](CHANGELOG.md) — Catatan perubahan lengkap tiap versi (`v12.5.0`, `v12.0.0`)
- [Wiki Home](docs/wiki/Home.md) — Indeks utama seluruh dokumentasi
- [Control Plane v12.5 (`AD-018`)](docs/wiki/Control-Plane-v12.5.md) — Service & MCP Registry, Scheduler, FinOps, Webhooks, & Security
- [Architecture](docs/wiki/Architecture.md) — Domain Gateway, aliran data, *Zero-Bleed*, & `AD-001`–`AD-015`
- [Ecosystem Integration](docs/wiki/Ecosystem-Integration.md) — *Dual-Mode Access*: `locomo.id/mcp` (Mode A terbuka) ↔ `locomo.agent` OS (Mode B opsional)
- [Research Index](docs/wiki/Research-Index.md) — Ringkasan & peta seluruh 6 riset fundamental
- [Getting Started](docs/wiki/Getting-Started.md) — Setup lokal, `.env`, dan alur branch `dev → main`
- [Roadmap](docs/wiki/Roadmap.md) — Status rilis & rencana evolusi Wave 1–4

### Arsip Desain & Riset Lengkap
- **Blueprint v12 (`F0`–`F6`):** [docs/architecture/00-INDEX.md](docs/architecture/00-INDEX.md) · [F0-00 Master Orchestration](docs/architecture/F0-00-agent-os-orchestration.md) · [API Map](docs/architecture/API_MAP.md)
- **Riset Fundamental & Strategis:** [ACE, Proactive Agent & LLM Wiki](docs/research/RISET-KONSEP-FUNDAMENTAL-AGENT-ORCHESTRATOR-DAN-SOFTWARE-FACTORY.md) · [Cloud MCP Sync (Dual-Mode)](docs/research/RISET-LANJUTAN-SINKRONISASI-CLOUD-MCP-DAN-AGENT-OS.md) · [Central Brain Assessment](docs/research/Locomo-Central-Brain-Riset-dan-Analisis.md)

### Panduan Kontribusi & Keamanan
- [CONTRIBUTING.md](CONTRIBUTING.md) — Standar branch, commit, *Safe SQL*, dan *Dev-First Pipeline*
- [SECURITY.md](SECURITY.md) — Kebijakan kredensial, *Zero-Bleed*, dan pelaporan kerentanan

---

## Lisensi

Dilisensikan di bawah **Apache License 2.0** — lihat berkas [LICENSE](LICENSE). Hak cipta © 2026 **LocomoIndonesia**.
