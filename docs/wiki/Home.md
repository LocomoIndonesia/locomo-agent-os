# Locomo Agent OS — Wiki

Selamat datang di pusat dokumentasi & arsip rancangan **Locomo Agent OS (`v12.5`)** (`LocomoIndonesia/locomo-agent-os`, **PUBLIC · Apache-2.0**).

Dokumentasi ini disusun agar mudah dibaca baik oleh **developer manusia** maupun **AI coding agent** yang ingin memahami arsitektur, keputusan desain, dan arah evolusi platform.

## 1. Panduan Utama (`docs/wiki/`)

1. **[Control Plane v12.5 (`AD-018`)](Control-Plane-v12.5.md)** — Universal Service & MCP Registry + Federation, PG15 Job Scheduler, FinOps, Hardened Webhooks, SSE/WS Stream, & Audit Chain.
2. **[Architecture](Architecture.md)** — Arsitektur modular Gateway, aliran data, *Zero-Bleed*, dan konstanta immutable `AD-001`–`AD-015`.
2. **[Ecosystem Integration](Ecosystem-Integration.md)** — Arsitektur **Dual-Mode Access** antara pustaka global terbuka `locomo.id/mcp` (Mode A) dan `locomo.agent` OS lokal opsional (Mode B).
3. **[Research Index](Research-Index.md)** — Indeks & ringkasan eksekutif dari 6 dokumen riset strategis di repositori ini.
4. **[Getting Started](Getting-Started.md)** — Setup lokal, konfigurasi `.env`, dan alur branch *Dev-First* (`dev → main`).
5. **[Roadmap](Roadmap.md)** — Status capaian dan peta evolusi Wave 1–4.

## 2. Arsip Blueprint Teknis (`docs/architecture/`)

- **[00-INDEX.md](../architecture/00-INDEX.md)** — Indeks seluruh dokumen rancangan `F1`–`F6`
- **[F0-00-agent-os-orchestration.md](../architecture/F0-00-agent-os-orchestration.md)** — Master reference orkestrasi seluruh domain
- **[API_MAP.md](../architecture/API_MAP.md)** — Peta endpoint Gateway API (OpenAPI 3.1)
- **Fase 1 (Fondasi):** [F1-01 Zero-Bleed DevOps](../architecture/F1-01-zero-bleed-devops.md) · [F1-02 ERD 16 Tabel](../architecture/F1-02-erd-komprehensif.md) · [F1-03 Tech Stack Registry](../architecture/F1-03-tech-stack-registry.md) · [F1-04 Auto-Bootstrap & Version Sync](../architecture/F1-04-auto-bootstrap-upgrade.md)
- **Fase 2 (Voice & UI):** [F2-01 WASAPI/VAD/WakeWord](../architecture/F2-01-mic-wasapi-vad.md) · [F2-02 Desktop Companion UI](../architecture/F2-02-desktop-companion-ui.md) · [F2-03 Dynamic UI Platform](../architecture/F2-03-dynamic-ui-platform.md)
- **Fase 3 (Runtime):** [F3-01 Graphify Daemon](../architecture/F3-01-graphify-daemon.md) · [F3-02 Gateway v12](../architecture/F3-02-gateway-v12.md) · [F3-03 Tool Adapter](../architecture/F3-03-tool-adapter.md)
- **Fase 4 (Kognitif):** [F4-01 WikiSkill](../architecture/F4-01-wikiskill.md) · [F4-02 Multi-Agent Orchestration](../architecture/F4-02-multi-agent.md)
- **Fase 5 (Produktivitas):** [F5-01 Project Management](../architecture/F5-01-project-management.md) · [F5-02 Integrations](../architecture/F5-02-integrations.md)
- **Fase 6 (Event Bus):** [F6-01 Live Stream Context](../architecture/F6-01-live-stream-context.md)

## 3. Navigasi Cepat Repositori

- [README.md](../../README.md) · [CHANGELOG.md](../../CHANGELOG.md) · [CONTRIBUTING.md](../../CONTRIBUTING.md) · [SECURITY.md](../../SECURITY.md) · [LICENSE](../../LICENSE)
