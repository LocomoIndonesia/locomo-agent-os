# OS Control Plane & Service Registry (`v12.5.0` / `AD-018`)

> **Status:** `[LIVE]` di `locomo-gateway :8000` & `[DEV]` di `locomo-dev-gateway :8100`
> **Prinsip Utama:** *Decoupled Microkernel + Federated Control Plane* — `locomo.agent` tidak mengandung kode bisnis aplikasi lain, tetapi mampu mendaftarkan, mengawasi, dan mem-proxy MCP server maupun API service secara aman.

---

## 1. Arsitektur 6 Lapisan Komunikasi

| Lapisan | Nama | Komponen Utama |
|---|---|---|
| **L0** | **Kernel Core & Governance** | `cortex`, `skills`, `agents`, `models_engine`, `events`, `core/dlp.py`, `core/policy.py`, `core/audit_chain.py`, `domains/finops/` |
| **L1** | **OS Daemons & Unified Job Scheduler** | `domains/scheduler/` (PG15 `FOR UPDATE SKIP LOCKED`), `task_watchdog`, `graphify_daemon` |
| **L2** | **Universal Service & MCP Registry + Federation** | `domains/registry/` + dynamic MCP proxy (`domains/mcp/`) + `os_tools_registry` |
| **L3** | **Application & GUI Plane** | Kontrak API `GET /system/overview`, `GET /events/sse/{project_code}`, `WS /events/ws/{project_code}` (siap dikonsumsi `locomo.vision` & `LocomoVoice`) |
| **L4** | **Third-Party Integrations & Webhook Hub** | `domains/integrations/` (HMAC-SHA256 webhook verification + Event Bus dispatch) |
| **L5** | **Client Agent Harness Layer** | Antigravity, Claude Code, Codex, OpenCode, OpenClaw |

---

## 2. Universal Service & MCP Registry (`/registry/*`)

### Konvensi & Eksposur
- **4 `service_kind`:** `mcp_server`, `http_api`, `app_ui`, `plugin_pack`.
- **Naming Convention Tool Terfederasi:** `<slug>__<tool>` dengan `deduplicate_prefix = true` (contoh: `keylocker_ssh_exec` pada service `keylocker` menjadi **`keylocker__ssh_exec`**).
- **2 Mode Eksposur MCP:**
  - `on_demand` *(default global, hemat context window)*: diakses lewat `registry_discover_tools` (pencarian hybrid `qwen3-embedding:0.6b` 1024-dim + lexical) dan `registry_invoke_tool`.
  - `eager`: tool muncul langsung pada `tools/list` MCP `locomo.agent`.

### Kontrol Keamanan Wajib (`AD-017` & `OWASP MCP03`)
1. **Zero Plaintext Secret di Database:** `auth_ref` hanya menerima `env:<ENV_VAR>` atau `file:<ABS_PATH_0600>` (anti symlink, dibatasi ke direktori `/run/secrets`, `/etc/locomo`, atau `LOCOMO_SECRET_FILE_DIRS`).
2. **Schema Hash Pinning:** Setiap `/sync` menghitung `schema_sha256` kanonis. Jika manifest berubah tanpa persetujuan, service dibekukan ke **`QUARANTINED`** dan `pending_manifest_json` menunggu `/approve`. Mengubah `base_url` otomatis mereset pin & status ke `PENDING_APPROVAL`.
3. **SSRF & Header Guards:** `validate_service_base_url`, DNS check saat connect (`assert_resolved_host_safe`), `follow_redirects=False`, batas response 2 MiB, `validate_endpoint_path`, dan anti CRLF header injection.
4. **Zero-Bleed Project Binding:** Service hanya dapat ditemukan (`discover_tools`) dan dipanggil (`invoke_federated_tool`) oleh proyek yang memiliki baris aktif di `os_project_service_bindings`.
5. **Hash-Chained Audit Trail:** Setiap keputusan registry, scheduler, dan webhook tercatat ke `os_audit_chain` (verifikasi via `GET /registry/audit/verify`).

---

## 3. Unified Persistent Job Scheduler (`/scheduler/*`)

- **Trigger:** `cron` (5-field Vixie termasuk `1-5/2`, `dow=7`, OR rule), `interval`, `once`, dan `event_rule` (otomatis terpicu dari `emit_event()`).
- **Target:** `internal_handler`, `service_tool`, `agent_task`, `webhook_notify`.
- **Reliabilitas:** Klaim atomik `FOR UPDATE SKIP LOCKED`, `idempotency_key`, `timeout_seconds` enforcement, exponential backoff berbasis kegagalan beruntun (reset otomatis setelah `SUCCEEDED`), dan transisi `DEAD_LETTER`.
- **OS Daemon Bawaan:** `os.registry.health_probe` (tiap 120s) dan `os.registry.schema_drift_check` (tiap 15m, skip re-embedding bila schema hash tidak berubah).

---

## 4. AI FinOps (`/finops/*`) & Hardened Webhooks (`/integrations/webhook/{service}`)

- **FinOps Ledger (`os_finops_ledger`):** mencatat `tokens_in`, `tokens_out`, `estimated_cost_usd`, `latency_ms`, dan `project_code` dari `models_engine` (termasuk kegagalan primary sebelum fallback) dan federated MCP calls.
  - Env opsional: `LOCOMO_DAILY_BUDGET_USD` (pelaporan) dan `LOCOMO_ENFORCE_BUDGET=1` (hard cap).
- **HMAC-SHA256 Webhooks:** memeriksa header `X-Hub-Signature-256` / `X-Locomo-Signature-256` terhadap env `LOCOMO_WEBHOOK_SECRET_<SERVICE>` atau `LOCOMO_WEBHOOK_SECRET`.
  - Di `LIVE` (`LOCOMO_ENV=production`), webhook tanpa secret konfigurasi otomatis ditolak (**fail-closed `HTTP 503`**).

---

## 5. Keamanan Akses: `COGNITIVE_API_KEY` (Opt-In)

Diatur oleh [core/auth.py](../../drivers/api/core/auth.py):
- **Saat kosong (default lokal `127.0.0.1`-only):** seluruh client IDE/MCP dan script lokal langsung terhubung tanpa header tambahan.
- **Saat diisi:** seluruh endpoint (kecuali `/health`, `/docs`, `/redoc`, `/openapi.json`) mewajibkan header `X-API-Key` atau `Authorization: Bearer <key>` (`401 Unauthorized` jika tidak cocok). Disarankan aktif saat dipakai pada lingkungan bersama / multi-container / VM.

---

Kembali ke [Wiki Home](Home.md) · [CHANGELOG.md](../../CHANGELOG.md)
