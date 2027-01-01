# Roadmap — Locomo Agent OS

Roadmap ini merangkum capaian terkini dan prioritas evolusi **Locomo Agent OS** menuju *AI Software Factory* yang otonom, aman, dan terbuka.

## Selesai (`v12.5.0` — Control Plane & Open-Source Baseline)
- [x] Arsitektur modular FastAPI Gateway (`DEV :8100` / `LIVE :8000`) & isolasi DB terpisah (seluruh port terikat eksklusif ke `127.0.0.1`).
- [x] Bootstrap Auto-Upgrade & Version Sync (`F1-04`, DEV-only) dengan verifikasi & rollback.
- [x] Live Stream Event Bus (`F6-01`, ditambah SSE/WebSocket), Graphify Daemon (`F3-01`), dan `WikiSkill` search (`embedding_v2 VECTOR(1024)` via `qwen3-embedding:0.6b`, `AD-015`).
- [x] **OS Control Plane `v12.5.0` (`AD-018`):** Universal Service & MCP Registry + Federation Proxy (`<slug>__<tool>`), Schema Hash Pinning (`OWASP MCP03`), Unified PG15 `SKIP LOCKED` Scheduler, AI FinOps Ledger, Hardened HMAC Webhooks, `GET /system/overview`, & SHA-256 Hash-Chained Audit.
- [x] Perbaikan non-fatal trigger `update_updated_at_column` pada `task_registry`, SSOT `core/config.py`, dan generic fail-safe DLP (`core/dlp.py`).
- [x] **Hardening & Control Plane Live (`v12.5.0-7f20a76`):** Auth strict fail-closed (`Q2`), 6 tabel identitas & Policy Kernel (`Q1`, `LOCOMO_POLICY_MODE=enforce` penuh lintas `cortex`, `agents`, `scheduler`, `registry`, `events`, & MCP), checkpoint `os_audit_chain` per jam (`Q5`), MCP `?profile=core|orchestrator|full` (`Q6`) + principal propagation + `tool_usage_log` aktif, dan `VerifierGatePack` aktif pada `tasks.complete` (path project pack: `.agents/locomo/packs/`, `Q9`).
- [x] Rilis publik repositori **[`LocomoIndonesia/locomo-agent-os`](https://github.com/LocomoIndonesia/locomo-agent-os)** (Apache-2.0) + arsip dokumen desain & riset.

## Wave 1 (P0) — Software Factory Core Loop
- [ ] Aktivasi penuh worker loop (`claim → heartbeat → execute → verify → complete`) di `domains/agents` dengan `FOR UPDATE SKIP LOCKED` + `fencing_token`.
- [ ] Isolasi eksekusi paralel menggunakan `git worktree` per attempt worker.
- [ ] Kontrak *Spec-Driven Development (SDD)* pada `task_registry` (`spec_ref`, `acceptance_criteria`) dengan verifier deterministik.
- [ ] Perbaikan non-fatal backlog trigger `update_updated_at_column` pada `_record_project_agent`.

## Wave 2 (P1) — Modular Services, Proxy & Agent Plugin Ecosystem *(selaras `doc 08`)*
- [ ] **`locomo-gateway-proxy` (`:8270`, `Q10` proposed):** Sidecar filter MCP/API, DLP pre-egress, IP-pinning anti-DNS-TOCTOU, & rate/budget gate.
- [ ] **`locomo-search-crawl` (`:8280`, `Q11` proposed):** Standalone MCP + SearXNG add-on + clean Markdown extractor + spotlighting (`ASI06`) untuk model gratis/lokal.
- [ ] **Kontrak Plugin `LAPC-1` (`locomo-plugin.json`) & `cli/adapters/` (`Q12` proposed):** Harness compiler otomatis (Antigravity, Claude Code, Cursor, OpenCode) + starter plugins (`context-guard`, `sdlc-gates`, `token-profiler`).

## Wave 2B / 3 (P1) — Cognitive Upgrade (ACE + Hybrid LLM Wiki)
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
