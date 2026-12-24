# Locomo Agent OS (v12)

> **Multi-Agent Cognitive Orchestration Platform & Local-First AI Software Factory.**
> Menghubungkan berbagai agen AI coding (`Antigravity`, `Codex`, `OpenCode`, `OpenClaw`, dll.) ke satu *Central Brain* dengan memori persisten, isolasi proyek *Zero-Bleed*, *Live Stream Event Bus*, dan *WikiSkill*.

> [!NOTE]
> Repositori ini saat ini berstatus **private** selama tahap konsolidasi arsitektur, pembersihan konfigurasi lokal, dan audit keamanan menuju rilis *open-source* publik di bawah organisasi **LocomoIndonesia**.

---

## Visi & Filosofi

Model AI bersifat *interchangeable* — **Harness dan Context Layer adalah aset inti**. Locomo Agent OS dirancang sebagai platform orkestrasi netral di atas Docker/WSL/Windows dengan prinsip:

- **Agent-Agnostic:** `Antigravity`, `Codex`, `OpenCode`, dan `OpenClaw` adalah *klien*, bukan pemilik platform.
- **Zero-Bleed Multi-Tenant:** Banyak proyek dikelola paralel tanpa konteks saling bocor (`context_boundary` per proyek).
- **Local-First Semantic Memory:** Embedding 100% lokal via Ollama (`qwen2.5:1.5b`, `VECTOR(1536)`) di PostgreSQL + `pgvector` HNSW — tanpa pseudo-hashing.
- **Dev-First Pipeline:** Isolasi penuh antara lingkungan `DEV` (`:8100`, DB `locomo_memory_dev`) dan `LIVE` (`:8000`, DB `locomo_memory`).
- **Zero-Amnesia Continuity:** Setiap progres, keputusan arsitektur, dan error tercatat terstruktur via Gateway API & MCP.

---

## Peta Direktori

| Path | Peran |
|---|---|
| `drivers/api/domains/` | Modul domain FastAPI Gateway (`cortex`, `agents`, `voice`, `skills`, `mcp`, `models_engine`, `productivity`, `integrations`, `events`) |
| `drivers/api/core/` | Konfigurasi runtime (`config.py`) dan koneksi database (`database.py`) |
| `drivers/api/utils/` | Path resolver lintas WSL/Windows & ignore rules |
| `clients/LocomoVoice/` | WPF Desktop Companion client (WASAPI Shared, VAD, Wake Word `"Hey, Locomo"`) |
| `cli/` & `locomo` | Antarmuka CLI lintas host (`locomo`, `locomo.py`, `locomo.cmd`) |
| `skills/` | Library WikiSkill & pattern aturan arsitektur |
| `scripts/` | Skrip operasional, migrasi, dan utilitas |
| `docs/wiki/` | Dokumentasi terstruktur siap pakai (arsitektur, setup, roadmap) |

---

## Arsitektur Singkat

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
            │  models_engine · productivity · events      │
            │  Daemons: graphify_daemon · task_watchdog   │
            └──────────────────────┬──────────────────────┘
                                   │
              ┌────────────────────┴────────────────────┐
              ▼                                         ▼
  ┌───────────────────────┐                 ┌───────────────────────┐
  │ PostgreSQL 15         │                 │ Ollama Local (:11434) │
  │ + pgvector HNSW       │                 │ qwen2.5:1.5b          │
  │ VECTOR(1536)          │                 │ 100% lokal (zero-API) │
  └───────────────────────┘                 └───────────────────────┘
```

---

## Spesifikasi Konstanta v12

| Komponen | Spesifikasi |
|---|---|
| Embedding Provider | Ollama lokal (`http://localhost:11434` / `http://ollama-local:11434`) |
| Canonical Model | `qwen2.5:1.5b` |
| Vector Dimension | Tepat `1536` (`VECTOR(1536)`, HNSW `vector_cosine_ops`) |
| DEV Gateway | Port `8100` / `8101` — DB `locomo_memory_dev` |
| LIVE Gateway | Port `8000` / `8001` — DB `locomo_memory` |
| Fallback Rule | **Zero pseudo-hashing** — kegagalan model wajib me-raise error eksplisit |

---

## Mulai Cepat

Lihat panduan lengkap di [docs/wiki/Getting-Started.md](docs/wiki/Getting-Started.md).

```bash
# 1. Salin template environment (jangan pernah commit file .env)
cp drivers/.env.example drivers/.env

# 2. Pastikan service infrastruktur aktif (pgvector + Ollama qwen2.5:1.5b)
# 3. Verifikasi kesehatan Gateway DEV
curl http://localhost:8100/health
```

---

## Dokumentasi Wiki

- [Wiki Home](docs/wiki/Home.md) — Indeks dokumentasi utama
- [Architecture](docs/wiki/Architecture.md) — Gambaran arsitektur, 9 domain Gateway, & AD-001–AD-014
- [Getting Started](docs/wiki/Getting-Started.md) — Panduan setup DEV/LIVE & alur branch
- [Roadmap](docs/wiki/Roadmap.md) — Peta evolusi menuju ACE, Proactive Engine, LLM Wiki, & SDD
- [Contributing](CONTRIBUTING.md) — Standar branch, commit, dan *Dev-First Pipeline*
- [Security Policy](SECURITY.md) — Kebijakan secret, *Zero-Bleed*, dan pelaporan kerentanan

---

## Lisensi

Dilisensikan di bawah **Apache License 2.0** — lihat berkas [LICENSE](LICENSE). Hak cipta © 2026 **LocomoIndonesia**.
