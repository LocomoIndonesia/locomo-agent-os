# Ecosystem Integration — Dual-Mode Access (`locomo.id/mcp` ↔ `locomo.agent`)

Ekosistem Locomo memisahkan **pustaka pengetahuan global terbuka** (`locomo.id/mcp`) dari **orkestrator lokal opsional** (`locomo.agent` OS) melalui prinsip **Dual-Mode Access**.

## Prinsip Utama

> **`locomo.id` adalah pustaka global terbuka untuk semua developer dan pengguna AI coding agent.**
> Developer **tidak wajib** menginstall `locomo.agent` OS untuk terhubung ke `locomo.id/mcp`.

## Mode A — Direct Open Access (Tanpa `locomo.agent`)

```text
[Cursor / Antigravity / Claude / Codex / Windsurf] ── HTTPS ──► [locomo.id/mcp]
```

- Cocok untuk semua developer & pengguna amatir (*vibe coders*).
- Akses baca pustaka global (`SearchLocomoKnowledgeTool`, `ReadLocomoArticleTool`) terbuka & *rate-limited*.
- Keamanan ditegakkan di sisi **Cloud (`locomo.id`)**: OAuth 2.1 + PKCE + RFC 8707 untuk aksi *write*, default `draft`, sanitasi HTML/Markdown ketat, dan framing *untrusted data*.

## Mode B — Enhanced / Managed Access (Opsional — dengan `locomo.agent` OS)

```text
[AI Coding Agent] ──► [locomo.agent Gateway :8000 (Optional Local Proxy)] ──► [locomo.id/mcp]
```

- Nilai tambah bagi developer yang memilih memasang `locomo.agent` OS:
  1. **Fail-Closed Privacy Scrubber lokal** — menyamarkan kredensial/path/alias proyek *sebelum* payload keluar dari mesin.
  2. **Cryptographic Schema Pinning** — membekukan tool remote bila skema berubah (*anti-rug-pull*).
  3. **Quarantine Zone** — konten komunitas masuk dengan `trust_tier = community_untrusted` sebelum dipromosikan ke `pgvector` / *ACE Playbook* lokal.
  4. **Transactional Outbox** — sinkronisasi *offline-first* berbasis PostgreSQL 15.
  5. **Verification Receipts** — melampirkan bukti teranonimisasi hasil test runner lokal (`before_exit_code: 1 → after_exit_code: 0`) saat berkontribusi *bug post-mortem* ke `locomo.id`.

## Sinkronisasi Bebas Konflik Embedding

Sinkronisasi cloud ↔ lokal **selalu berupa artefak teks/Markdown & JSON terstruktur** (bukan vektor float mentah). `locomo.agent` lokal meng-embed ulang secara mandiri dengan Ollama `qwen2.5:1.5b` (`VECTOR(1536)`) agar tetap 100% patuh pada `AD-001` dan `AD-002`.

---

Bacaan detail: [Riset Lanjutan Sinkronisasi Cloud MCP & Agent OS](../research/RISET-LANJUTAN-SINKRONISASI-CLOUD-MCP-DAN-AGENT-OS.md) · [Riset Kapabilitas `locomo.id/mcp` untuk Pemula](../research/RISET-KAPABILITAS-LOCOMO-ID-MCP-UNTUK-PENGGUNA-AMATIR.md) · [Wiki Home](Home.md).
