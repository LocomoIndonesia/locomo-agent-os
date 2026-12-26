# Changelog — Locomo Agent OS

Seluruh perubahan penting pada **Locomo Agent OS** (`LocomoIndonesia/locomo-agent-os`) dicatat di sini mengikuti konvensi [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) dan Semantic Versioning.

---

## [12.5.0] — 2026-12-26 (`AD-018` OS Control Plane)

Rilis besar yang meningkatkan `locomo.agent` menjadi **Decoupled Microkernel OS Control Plane** dengan Universal Service & MCP Registry, Unified Persistent Job Scheduler, AI FinOps Ledger, Hardened Webhooks, dan Tamper-Evident Audit Chain — **100% decoupled** dari layanan ekosistem mandiri seperti `locomo.keylocker`.

### Added
- **Universal Service & MCP Registry + Federation Proxy (`domains/registry/`):**
  - Mendukung 4 `service_kind` (`mcp_server`, `http_api`, `app_ui`, `plugin_pack`) dengan konvensi nama tool terfederasi `<slug>__<tool>` (*prefix deduplication* otomatis).
  - **Schema Hash Pinning (`OWASP MCP03`):** menghitung `schema_sha256` kanonis saat `/sync`; perubahan manifest tanpa approval membekukan service ke status `QUARANTINED` dan menyimpan `pending_manifest_json` hingga disetujui manusia (`/approve`).
  - **Progressive Tool Discovery (`AD-015`):** mode `on_demand` (`registry_discover_tools` + `registry_invoke_tool` dengan pencarian hybrid `qwen3-embedding:0.6b` 1024-dim + lexical) dan mode `eager` per-service.
  - **Zero-Secret Runtime Auth (`AD-017`):** `auth_ref` di DB hanya menerima referensi `env:<VAR>` atau `file:<PATH_0600>` (anti symlink, direktori aman terbatas) — menolak plaintext secret.
- **Deterministic Policy Engine & Tamper-Evident Audit (`core/policy.py`, `core/audit_chain.py`):**
  - Guard SSRF (`validate_service_base_url`, `assert_resolved_host_safe`, `follow_redirects=False`, batas response 2 MiB), `validate_endpoint_path`, `validate_auth_header` (anti CRLF), zero-bleed `os_project_service_bindings`, dan sliding-window rate limiter.
  - Audit log SHA-256 hash-chained (`os_audit_chain`) dengan `pg_advisory_xact_lock` dan endpoint verifikasi `/registry/audit/verify`.
- **Unified Persistent Job Scheduler (`domains/scheduler/`):**
  - Native PostgreSQL 15 (`FOR UPDATE SKIP LOCKED`, `make_interval`) mendukung trigger `cron` (Vixie 5-field + `1-5/2` + `dow=7` + OR rule), `interval`, `once`, dan `event_rule`.
  - Dilengkapi `idempotency_key`, `timeout_seconds` enforcement, retry + exponential backoff (berbasis kegagalan beruntun sejak `SUCCEEDED` terakhir), dan `DEAD_LETTER` state.
  - Auto-seed 2 daemon OS bawaan: `os.registry.health_probe` (120s) dan `os.registry.schema_drift_check` (`*/15 * * * *`, skip re-embed saat schema unchanged).
- **AI FinOps & Execution Ledger (`domains/finops/`):**
  - Endpoint `GET /finops/summary`, `GET /finops/ledger`, `POST /finops/record` di atas tabel `os_finops_ledger`.
  - Tracking token, estimasi biaya USD, dan latency dari `domains/registry/federation.py` dan `domains/models_engine/service.py` (atribusi per `project_code`, mencatat kegagalan primary sebelum fallback).
  - Safe parsing `LOCOMO_DAILY_BUDGET_USD` + hard cap opt-in (`LOCOMO_ENFORCE_BUDGET=1`).
- **Real-Time Stream & Kontrak GUI (`locomo.vision` Foundation):**
  - `GET /events/sse/{project_code}` (SSE) dan `WS /events/ws/{project_code}` (WebSocket) dengan validasi `project_code` dan `seen_ids` bounded (`deque(maxlen=500)`).
  - `GET /system/overview` mengembalikan snapshot Kernel, projects, tasks, registry, scheduler, finops, dan integritas audit chain.
- **Migrasi DB Aditif (`migrate_v12_5_os_control_plane.sql`):**
  - 8 tabel baru: `os_service_registry`, `os_service_tools_cache` (`VECTOR(1024)` HNSW), `os_project_service_bindings`, `os_catalog_cache`, `os_scheduled_jobs`, `os_job_runs`, `os_finops_ledger`, dan `os_audit_chain`.
- **Regression Test Suite (`drivers/api/tests/test_v12_5_control_plane.py`):** 10 unit/integration test regresi (`unittest`).

### Changed
- **Hardened Inbound Webhooks (`domains/integrations/router.py`):**
  - Mengganti stub lama dengan verifikasi HMAC-SHA256 (`X-Hub-Signature-256` / `X-Locomo-Signature-256`), batas payload 1 MiB, *fail-closed `HTTP 503`* di `production` (`LOCOMO_ENV=production`) jika secret belum dikonfigurasi, recursive DLP scrubbing, dan auto-dispatch ke Event Bus → `event_rule` scheduler.
- **Recursive DLP (`core/dlp.py`):** `scrub_mcp_args_for_log()` kini menyaring key sensitif secara rekursif di dalam dict/list bersarang.
- **SSOT Version & OpenAPI:** `OS_VERSION="12.5"` dan `GATEWAY_VERSION="12.5.0"` di `core/config.py`; regenerasi `openapi.json` & `API_MAP.md` (113 paths LIVE / 118 paths DEV, 129 endpoints).

### Security
- Binding seluruh port Docker (`locomo-gateway`, `locomo-dev-gateway`, `locomo-pgvector-db`, `locomo-ollama-local`) secara eksklusif ke `127.0.0.1` (`599f6ee`).
- `locomo.agent` dibersihkan 100% dari hard-coupling KeyLocker; komunikasi ke service eksternal bersifat opsional melalui Generic MCP Registry (`AD-018`).

---

## [12.0.0] — 2026-12-25 (`AD-015` & Open-Source Public Baseline)

### Added
- **Migrasi Embedding Kanonis (`AD-015`):** beralih ke `qwen3-embedding:0.6b` (`VECTOR(1024)` pada kolom `embedding_v2` + index HNSW `vector_cosine_ops` + `hnsw.iterative_scan`) menggantikan `qwen2.5:1.5b` 1536-dim, dengan *zero pseudo-hashing*.
- **SSOT Konfigurasi (`core/config.py`):** sentralisasi konstanta versi, model, URL internal, dan `LOCOMO_HOME` (menghilangkan nilai hardcoded lintas modul).
- **Generic Fail-Safe DLP (`core/dlp.py`):** penyaringan pola secret sebelum penulisan `changelog`, `error_traces`, `cognitive_memories`, dan `tool_usage_log`.
- **Rilis Publik Apache-2.0:** `LICENSE`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/wiki/`, arsip 19 dokumen arsitektur (`docs/architecture/`), dan 6 dokumen riset (`docs/research/`).

### Fixed
- Perbaikan trigger `update_updated_at_column` pada `task_registry` (kolom `updated_at`) dan `DROP TRIGGER IF EXISTS` pada `migrate_schema_v12.sql`.
- Sinkronisasi `/mcp/manifest` (`12.0.0`) dan judul OpenAPI dinamis `(Modular DEV)` vs `(Modular LIVE)`.
- Penggantian bare/silent `except: pass` menjadi `logger.debug(...)` di seluruh domain Gateway.
