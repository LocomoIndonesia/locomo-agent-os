# Roadmap — Locomo Agent OS

Roadmap ini merangkum capaian terkini dan prioritas evolusi **Locomo Agent OS** menuju *AI Software Factory* yang otonom, aman, dan terbuka.

## Selesai (Baseline v12 + Open-Source Launch)
- [x] Arsitektur modular FastAPI Gateway 9 domain (`DEV :8100` / `LIVE :8000`) & isolasi DB terpisah.
- [x] Bootstrap Auto-Upgrade & Version Sync (`F1-04`, DEV-only) dengan verifikasi & rollback.
- [x] Live Stream Event Bus (`F6-01`), Graphify Daemon (`F3-01`), dan `WikiSkill` search (`embedding_v2 VECTOR(1024)` via `qwen3-embedding:0.6b`, `AD-015`).
- [x] Audit keamanan pra-publik (secret/path cleanup, Apache License 2.0, author `noreply` GitHub).
- [x] Rilis publik repositori **[`LocomoIndonesia/locomo-agent-os`](https://github.com/LocomoIndonesia/locomo-agent-os)** + arsip 25 dokumen desain & riset.

## Wave 1 (P0) — Software Factory Core Loop
- [ ] Aktivasi penuh worker loop (`claim → heartbeat → execute → verify → complete`) di `domains/agents` dengan `FOR UPDATE SKIP LOCKED` + `fencing_token`.
- [ ] Isolasi eksekusi paralel menggunakan `git worktree` per attempt worker.
- [ ] Kontrak *Spec-Driven Development (SDD)* pada `task_registry` (`spec_ref`, `acceptance_criteria`) dengan verifier deterministik.
- [ ] Perbaikan non-fatal backlog trigger `update_updated_at_column` pada `_record_project_agent`.

## Wave 2 (P1) — Cognitive Upgrade (ACE + Hybrid LLM Wiki)
- [ ] Tabel `context_playbook_entries` (pola **ACE**: Generator → Reflector → Curator dengan *incremental delta updates*).
- [ ] Progressive disclosure berbasis *token budget* pada `Context Bundle`.
- [ ] Otomatisasi *Sleep-Time Wiki Compiler & Linter* untuk memori deklaratif per proyek yang bersinergi dengan `pgvector` dan `WikiSkill`.

## Wave 3 (P1) — Proactive / Ambient Agent Layer
- [ ] *Proactive Decision Engine* (`Act Now / Wait / Stay Silent`) dengan *Deterministic Salience Gate*.
- [ ] *Shadow-mode calibration* sebelum mengaktifkan notifikasi otomatis ke WPF Companion, `LocomoVoice`, dan kanal messaging.

## Wave 4 (P2) — Dual-Mode Cloud Sync, Temporal Memory & Interoperabilitas
- [ ] *Fail-Closed Privacy Scrubber*, *Schema Hash Pinning*, dan *Transactional Outbox* untuk integrasi opsional `locomo.id/mcp` (Mode B).
- [ ] *Verification Receipts* teranonimisasi untuk publikasi *bug post-mortem* bebas *AI slop*.
- [ ] Bi-temporal validity (`valid_from`, `valid_until`, `superseded_by`) untuk fakta & keputusan arsitektur.
- [ ] *A2A Agent Card* (`/.well-known/agent-card.json`) melengkapi MCP.

---

Kembali ke [Wiki Home](Home.md).
