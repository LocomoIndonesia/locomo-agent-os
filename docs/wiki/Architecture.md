# Architecture — Locomo Agent OS v12

## 1. Peran Sistem

**Locomo Agent OS** adalah lapisan orkestrasi (*harness & control plane*) yang menghubungkan beberapa agen AI coding (`Antigravity`, `Codex`, `OpenCode`, `OpenClaw`) serta antarmuka desktop/suara (`LocomoVoice` WPF) ke satu **Central Brain (FastAPI Gateway)**.

## 2. Domain Gateway (`drivers/api/domains/`)

| Domain | Tanggung Jawab Utama |
|---|---|
| `cortex` | Status kognitif proyek (`cortex.json`), changelog, error traces, context bundle, symbol lookup, dan bootstrap sync (DEV-only) |
| `agents` | Registry agen, *Global Task Bus* (`claim`, `heartbeat`, `complete`, `handoff`), file locks, dan capability routing |
| `voice` | Pipeline STT (Faster-Whisper lokal) & TTS (Edge-TTS / Piper fallback), intent extractor regex, WebSocket full-duplex |
| `skills` | *WikiSkill* lifecycle & pencarian semantik (`VECTOR(1536)` via `pgvector`) |
| `mcp` | Streamable HTTP MCP host, dynamic tool registry, manifest allowlist per proyek, `tool_usage_log` |
| `models_engine` | Multi-provider LLM hub + embedding lokal Ollama (`qwen2.5:1.5b`, `1536-dim`) |
| `productivity` | Task, reminder, dan alarm berorientasi pengguna |
| `integrations` | Adapter layanan pihak ketiga (kalender, email, messaging) |
| `events` | *Live Stream Context* (`live_stream.jsonl` + `project_event_stream`) & async episodic compaction |

**Background Daemons:** `graphify_daemon.py` (file watcher & symbol index) dan `task_watchdog.py` (STALE task detection & lock recovery).

## 3. Keputusan Arsitektur Immutable (`AD-001`–`AD-014`)

| ID | Keputusan |
|---|---|
| `AD-001` | Embedding provider: Ollama lokal (`qwen2.5:1.5b`) |
| `AD-002` | Dimensi vektor tepat `1536` (`VECTOR(1536)`, HNSW `vector_cosine_ops`) |
| `AD-003` | Ollama shared antara DEV dan LIVE (`:11434`) |
| `AD-004` | Database DEV terpisah (`locomo_memory_dev`) di container PostgreSQL yang sama |
| `AD-005` | Gateway DEV memakai source ter-mount dari `locomo.agent-project/drivers/api` (`:8100`) |
| `AD-006` | Deploy ke LIVE wajib konfirmasi eksplisit developer |
| `AD-007` | Container group LIVE: `locomo.agent-live` (`:8000`) |
| `AD-008` | Container group DEV: `locomo.agent-dev` (`:8100`) |
| `AD-009` | Master/canonical source dikelola di repo `LocomoIndonesia/locomo-agent-os` |
| `AD-010` | Wake Word resmi: `"Hey, Locomo"` |
| `AD-011` | Sesi audio: Two-State (`Standby ⇄ Active Live-Stream`) |
| `AD-012` | Voice confirmation gate untuk aksi destruktif/kritis |
| `AD-013` | Manajemen RAM Ollama on-demand via `/api/ps` (natural 5m unload) |
| `AD-014` | Event Sourcing + Append-Only Stream + Async Episodic Compaction |

---

Kembali ke [Wiki Home](Home.md).
