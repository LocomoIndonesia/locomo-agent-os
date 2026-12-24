# Roadmap — Locomo Agent OS

Roadmap ini merangkum prioritas evolusi **Locomo Agent OS** dari fondasi v12 menuju *AI Software Factory* yang lebih otonom, terukur, dan siap dirilis ke publik (*open-source*).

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
- [ ] *Shadow-mode calibration* sebelum mengaktifkan notifikasi otomatis ke WPF Companion, `LocomoVoice`, dan `locomo.ibot`.

## Wave 4 (P2) — Temporal Memory, Interoperabilitas & Open-Source Release
- [ ] Bi-temporal validity (`valid_from`, `valid_until`, `superseded_by`) untuk fakta & keputusan arsitektur.
- [ ] *A2A Agent Card* (`/.well-known/agent-card.json`) melengkapi MCP.
- [ ] Audit secret menyeluruh (`gitleaks`), finalisasi lisensi (MIT / Apache-2.0), dan transisi visibilitas repo ke **public**.

---

Kembali ke [Wiki Home](Home.md).
