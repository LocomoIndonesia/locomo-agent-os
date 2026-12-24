# Architecture — Locomo Agent OS v12

## 1. Peran Sistem (`Agent = Model + Harness`)

**Locomo Agent OS** adalah lapisan orkestrasi (*harness & control plane*) yang netral terhadap model dan IDE. Ia menghubungkan berbagai klien AI coding (`Antigravity`, `Codex`, `OpenCode`, `OpenClaw`) serta antarmuka desktop/suara (`LocomoVoice` WPF) ke satu **Central Brain (FastAPI Gateway)**.

## 2. Domain Gateway (`drivers/api/domains/`)

| Domain | Tanggung Jawab Utama | Blueprint |
|---|---|---|
| `cortex` | Status kognitif proyek (`cortex.json`), changelog, error traces, context bundle, symbol lookup, dan bootstrap sync (DEV-only) | [F1-04](../architecture/F1-04-auto-bootstrap-upgrade.md) |
| `agents` | Registry agen, *Global Task Bus* (`claim`, `heartbeat`, `complete`, `handoff`), file locks, dan capability routing | [F4-02](../architecture/F4-02-multi-agent.md) |
| `voice` | Pipeline STT (Faster-Whisper lokal) & TTS (Edge-TTS / Piper fallback), intent extractor regex, WebSocket full-duplex | [F2-01](../architecture/F2-01-mic-wasapi-vad.md) |
| `skills` | *WikiSkill* lifecycle & pencarian semantik (`VECTOR(1536)` via `pgvector`) | [F4-01](../architecture/F4-01-wikiskill.md) |
| `mcp` | Streamable HTTP MCP host, dynamic tool registry, manifest allowlist per proyek, `tool_usage_log` | [F3-03](../architecture/F3-03-tool-adapter.md) |
| `models_engine` | Multi-provider LLM hub + embedding lokal Ollama (`qwen2.5:1.5b`, `1536-dim`) | [F3-02](../architecture/F3-02-gateway-v12.md) |
| `productivity` | Task, reminder, dan alarm berorientasi pengguna | [F5-01](../architecture/F5-01-project-management.md) |
| `integrations` | Adapter layanan pihak ketiga (kalender, email, messaging) | [F5-02](../architecture/F5-02-integrations.md) |
| `events` | *Live Stream Context* (`live_stream.jsonl` + `project_event_stream`) & async episodic compaction | [F6-01](../architecture/F6-01-live-stream-context.md) |

**Background Daemons:** `graphify_daemon.py` (file watcher & symbol index, lihat [F3-01](../architecture/F3-01-graphify-daemon.md)) dan `task_watchdog.py` (STALE task detection & lock recovery).

## 3. Topologi Memori 4 Lapis (*Hybrid Target*)

1. **Working Memory:** State aktif sesi saat ini (fase cortex, active task, token-budgeted context bundle).
2. **Episodic Memory:** `live_stream.jsonl` + `project_event_stream` (jejak peristiwa terurut).
3. **Semantic & Declarative Memory:** PostgreSQL `pgvector` `VECTOR(1536)` (indeks cepat <5ms) + rencana *Hybrid Compiled LLM Wiki* per proyek.
4. **Procedural Memory:** `WikiSkill` (SOP & kode eksekutabel) + rencana *ACE Playbook* (*incremental delta updates*).

## 4. Keputusan Arsitektur Immutable (`AD-001`–`AD-014`)

| ID | Keputusan |
|---|---|
| `AD-001` | Embedding provider: Ollama lokal (`qwen2.5:1.5b`) |
| `AD-002` | Dimensi vektor tepat `1536` (`VECTOR(1536)`, HNSW `vector_cosine_ops`) |
| `AD-003` | Ollama shared antara DEV dan LIVE (`:11434`) |
| `AD-004` | Database DEV terpisah (`locomo_memory_dev`) di container PostgreSQL yang sama |
| `AD-005` | Gateway DEV memakai source ter-mount dari repo ini (`drivers/api`, port `:8100`) |
| `AD-006` | Deploy ke LIVE wajib konfirmasi eksplisit developer |
| `AD-007` | Container group LIVE: `locomo.agent-live` (`:8000`) |
| `AD-008` | Container group DEV: `locomo.agent-dev` (`:8100`) |
| `AD-009` | Master/canonical source dikelola di repo publik `LocomoIndonesia/locomo-agent-os` |
| `AD-010` | Wake Word resmi: `"Hey, Locomo"` |
| `AD-011` | Sesi audio: Two-State (`Standby ⇄ Active Live-Stream`) |
| `AD-012` | Voice confirmation gate untuk aksi destruktif/kritis |
| `AD-013` | Manajemen RAM Ollama on-demand via `/api/ps` (natural 5m unload) |
| `AD-014` | Event Sourcing + Append-Only Stream + Async Episodic Compaction |

---

Kembali ke [Wiki Home](Home.md).
