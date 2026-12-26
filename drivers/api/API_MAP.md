# Locomo Cognitive Gateway & MCP Host v12.5 (Modular DEV) — Canonical API Reference Map

> **Version**: `12.5.0-dev` | **OpenAPI Spec**: `3.1.0` | **Standard**: Locomo Agent OS v12.5 (Universal Control Plane)
> **Deskripsi**: Cognitive Operating System for AI Coding Agents

Dokumen ini dihasilkan secara otomatis sebagai **Single Source of Truth** peta API untuk seluruh agent AI (AntiGravity, Cursor, OpenClaw, dll) dan klien eksternal yang terhubung ke Locomo Gateway.

## Daftar Domain & Tag Endpoint

- [Agent Capabilities Hub](#agent-capabilities-hub) (2 endpoints)
- [Agents & Tasks](#agents--tasks) (19 endpoints)
- [Bootstrap & Version Sync](#bootstrap--version-sync) (5 endpoints)
- [Cortex & Memory](#cortex--memory) (31 endpoints)
- [Event Bus & Live Stream Context](#event-bus--live-stream-context) (4 endpoints)
- [Global Config](#global-config) (4 endpoints)
- [Model Engine](#model-engine) (4 endpoints)
- [Notifications](#notifications) (4 endpoints)
- [OS AI FinOps & Budgets](#os-ai-finops--budgets) (3 endpoints)
- [OS Job Scheduler](#os-job-scheduler) (9 endpoints)
- [OS Service & MCP Registry](#os-service--mcp-registry) (15 endpoints)
- [OS System Overview](#os-system-overview) (1 endpoints)
- [Productivity & Task Management](#productivity--task-management) (13 endpoints)
- [System Health](#system-health) (1 endpoints)
- [Third-Party Integrations Hub](#third-party-integrations-hub) (7 endpoints)
- [Tools & MCP](#tools--mcp) (6 endpoints)
- [Voice Engine](#voice-engine) (6 endpoints)
- [WhatsApp Integration](#whatsapp-integration) (3 endpoints)
- [WikiSkills](#wikiskills) (5 endpoints)

---

## Agent Capabilities Hub

### `GET` `/capabilities`

Mengambil seluruh daftar kapabilitas aktif beserta parameternya dari PostgreSQL.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `category` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/capabilities/{capability_key}`

Mengambil satu kapabilitas spesifik berdasarkan kuncinya.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `capability_key` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Agents & Tasks

### `POST` `/agent/delegate`

Mendelegasikan tugas penalaran/strategi tingkat tinggi kepada Worker Agent terdaftar
dengan safe structured subprocess execution dan dynamic model injection.

**Request Body (`application/json`):**

- Payload Model: `AgentDelegatePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/agents`

Api List Worker Agents

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/agents/health`

Menjalankan health check live ke seluruh Worker Agent (atau agent_id spesifik)
dan mengupdate status kesehatan di database.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `agent_id` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/agents/register`

Api Register Agent

**Request Body (`application/json`):**

- Payload Model: `AgentRegisterPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/agents/{agent_id}/health`

Api Get Agent Health

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `agent_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/locks/acquire`

Mengunci berkas untuk mencegah konflik edit simultan antar-agen (Zero Race Condition).

**Request Body (`application/json`):**

- Payload Model: `LockAcquirePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/locks/active`

Melihat seluruh berkas yang saat ini sedang dikunci di sistem.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/locks/release`

Melepaskan kunci berkas yang dipegang oleh seorang agen.

**Request Body (`application/json`):**

- Payload Model: `LockReleasePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/projects`

Api List Projects

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `GET` `/roles`

Daftar seluruh role terstruktur dari skills/roles/.

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `GET` `/roles/{role_id}`

Api Get Role

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `role_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/tasks`

Api List Tasks

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `status` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/claim`

Api Claim Task

**Request Body (`application/json`):**

- Payload Model: `TaskClaimPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/claim-next`

Atomic Queue Claim menggunakan PostgreSQL FOR UPDATE SKIP LOCKED + Fencing Token.

**Request Body (`application/json`):**

- Payload Model: `TaskClaimNextPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/complete`

Api Complete Task

**Request Body (`application/json`):**

- Payload Model: `TaskCompletePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/create`

Api Create Task

**Request Body (`application/json`):**

- Payload Model: `TaskCreatePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/heartbeat`

Api Report Heartbeat

**Request Body (`application/json`):**

- Payload Model: `TaskHeartbeatPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/recover`

Agent Substitution: memindahkan task yang worker-nya crash/hang kembali ke STALE tanpa menghapus state task.

**Request Body (`application/json`):**

- Payload Model: `TaskRecoverPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tasks/{task_id}/handoff`

Protokol Handoff Antar-Agen v12 (Context Inheritance):
1. Memverifikasi status tugas (harus IN_PROGRESS atau PENDING).
2. Mengalihkan kepemilikan file locks secara atomik ke agen penerima.
3. Memperbarui worker_id dan kolom handoff_from di task_registry.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `task_id` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `TaskHandoffPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Bootstrap & Version Sync

### `POST` `/bootstrap/auto-migrate`

Execute full automated migration pipeline.

Runs all migration steps sequentially with verification gates.
Supports dry-run mode for safe testing.

**Request Body (`application/json`):**

- Payload Model: `MigrationRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/bootstrap/migration-status/{project_code}`

Get migration status for a project.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/bootstrap/project/init-with-migration`

Enhanced project init that auto-detects version and migrates if needed.

**Request Body (`application/json`):**

- Payload Model: `ProjectInitWithMigration`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/bootstrap/verify`

Run post-migration verification suite on a project.

Checks all components: cortex.json, .locomo, AGENTS.md, gateway, skills.

**Request Body (`application/json`):**

- Payload Model: `VersionCheckRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/bootstrap/version-check`

Detect project's current Locomo Agent OS version and compare with gateway.

Returns version info, confidence score, and migration plan if needed.

**Request Body (`application/json`):**

- Payload Model: `VersionCheckRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Cortex & Memory

### `POST` `/context/bundle`

Api Post Context Bundle

**Request Body (`application/json`):**

- Payload Model: `ContextBundlePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/context/repo-map`

Mengembalikan Zero-Body AST Skeleton (repo-map.txt) proyek aktif.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `x-runtime-os` | `header` | `any` | No | - |

**Request Body (`application/json`):**

- Payload Model: `RepoMapPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/context/symbol/lookup`

Pencarian simbol via payload POST (kompatibel MCP dan REST).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `x-runtime-os` | `header` | `any` | No | - |

**Request Body (`application/json`):**

- Payload Model: `SymbolLookupPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/context/{project_code}/bundle`

Menyajikan Unified Context Bundle (~600 token) untuk konsumsi instan para Worker Agents.
Merangkum Cortex state, Active Tasks, Tech Stack & Allowed Tools, Structural AST Skeleton, dan 3 Changelog terakhir.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |
| `task_focus` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/context/{project_code}/graph`

Menerima hasil AST repo-map.txt + symbols.json dari Host Watcher atau CLI `locomo scan` (Zero Docker Mount).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `GraphPushPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/context/{project_code}/repo-map`

Api Get Repo Map Get

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |
| `force_refresh` | `query` | `any` | No | - |
| `x-runtime-os` | `header` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/context/{project_code}/symbol/{symbol_name}`

Precision Symbol Lookup API:
Menemukan lokasi file, nomor baris, kind, dan signature cuplikan dari simbol kode dalam <5ms.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |
| `symbol_name` | `path` | `string` | Yes | - |
| `x-runtime-os` | `header` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/edge/execute`

Endpoint khusus untuk mendelegasikan task murni ke Chrome Extension (Gemini Nano & Browser).
Tidak melakukan fallback ke provider berbayar (OpenRouter/Gemini Cloud).

**Request Body (`application/json`):**

- Payload Model: `EdgeExecutePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/archive`

List Soft-Deleted Rows in cognitive_memories_archive

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `batch_id` | `query` | `any` | No | - |
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/archive/restore`

Restore Archived Memories Back to cognitive_memories

**Request Body (`application/json`):**

- Payload Model: `MemoryArchiveRestorePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/backfill/cancel`

Gracefully Cancel Running embedding_v2 Backfill Worker

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/memory/backfill/start`

Start Resumable Single-Flight embedding_v2 Backfill Batch

**Request Body (`application/json`):**

- Payload Model: `MemoryBackfillStartPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/backfill/status`

Get Live embedding_v2 Backfill Worker Status

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/memory/changelog`

Append Changelog

**Request Body (`application/json`):**

- Payload Model: `LogPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/changelog`

Read Structured Changelog Entries for a Project

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `string` | Yes | - |
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/cortex`

Get Cortex State

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/cortex/backups`

List Available cortex.json Backup Snapshots

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/cortex/rollback`

Rollback cortex.json from a Backup Snapshot & Sync DB

**Request Body (`application/json`):**

- Payload Model: `CortexRollbackPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/cortex/tasks/resolve`

Selesaikan atau hapus satu task dari active_tasks di cortex.json secara atomic + sinkron ke DB cortex_state.

**Request Body (`application/json`):**

- Payload Model: `CortexTaskResolvePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/cortex/transition`

Update Cortex State

**Request Body (`application/json`):**

- Payload Model: `CortexTransition`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/error`

Membaca error traces terbaru proyek (DB error_traces terstruktur + mirror error-traces.log).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `string` | Yes | - |
| `limit` | `query` | `integer` | No | - |
| `status` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/error`

Append Error

**Request Body (`application/json`):**

- Payload Model: `LogPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/error/resolve`

Tandai error trace sebagai RESOLVED di DB error_traces dan catat penutup di error-traces.log.

**Request Body (`application/json`):**

- Payload Model: `ErrorResolvePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/index/build-hnsw-v2`

Build HNSW Index on embedding_v2 (CONCURRENTLY)

**Request Body (`application/json`):**


**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/query`

Query Memory

**Request Body (`application/json`):**

- Payload Model: `MemoryQuery`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/resolve`

Soft-Delete (deduplicate/archive) or Re-Embed Cognitive Memories

**Request Body (`application/json`):**

- Payload Model: `MemoryResolvePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/memory/status`

Cognitive Memory Coverage, Duplicates & HNSW v2 Diagnostics

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `top_projects` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/memory/store`

Store Memory

**Request Body (`application/json`):**

- Payload Model: `MemoryStore`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/project/init`

Init Project

**Request Body (`application/json`):**

- Payload Model: `ProjectInit`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/project/metadata`

Get Project Metadata

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `string` | Yes | - |
| `x-runtime-os` | `header` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/project/tree/{workspace_code}`

Mengembalikan hierarki multi-project (parent workspace + seluruh sub-proyek).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `workspace_code` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Event Bus & Live Stream Context

### `POST` `/events/compact`

Trigger Episodic Compaction for Task / Project

**Request Body (`application/json`):**

- Payload Model: `CompactionPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/events/emit`

Emit Telemetry Event to Live Stream Context

**Request Body (`application/json`):**

- Payload Model: `EventEmitPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/events/sse/{project_code}`

Stream recent/new events as Server-Sent Events (supports `max_events` for bounded tests).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |
| `max_events` | `query` | `integer` | No | - |
| `poll_seconds` | `query` | `number` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/events/stream/{project_code}`

Get Recent Event Stream (Active Window)

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |
| `limit` | `query` | `integer` | No | - |
| `task_id` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Global Config

### `GET` `/configs`

Get All Configs

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `PUT` `/configs/{key}`

Update Config

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `key` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `ConfigUpdate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/personas/active`

Get Active Persona

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `PUT` `/personas/{code}`

Update Persona

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `code` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `PersonaUpdate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Model Engine

### `GET` `/models`

Api List Models

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/models/test`

Menguji eksekusi inferensi live ke seluruh model online & lokal.

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/semantic/ask`

Eksekusi inferensi model AI dengan Grounding Context otomatis dari pgvector + Cortex State.

**Request Body (`application/json`):**

- Payload Model: `SemanticAskPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/semantic/search`

Melakukan riset dan memberikan ringkasan menggunakan LLM Gateway.

**Request Body (`application/json`):**

- Payload Model: `SemanticSearchPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Notifications

### `POST` `/notify/inbound`

Menerima event notifikasi dari Windows Desktop dan mencatatnya ke DB dengan kepatuhan privasi.

**Request Body (`application/json`):**

- Payload Model: `InboundNotificationRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/notify/read`

Menandai notifikasi sebagai telah diumumkan / dibaca.

**Request Body (`application/json`):**

- Payload Model: `MarkReadRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/notify/recent`

Mengambil daftar notifikasi terbaru dari log.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `limit` | `query` | `integer` | No | - |
| `unread_only` | `query` | `boolean` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/notify/summary`

Menghasilkan ringkasan kalimat natural untuk dibacakan oleh iBot Voice Agent.

**Responses:**

- **`HTTP 200`**: Successful Response

---

## OS AI FinOps & Budgets

### `GET` `/finops/ledger`

Api Finops Ledger

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `provider` | `query` | `any` | No | - |
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/finops/record`

Api Finops Record

**Request Body (`application/json`):**

- Payload Model: `FinOpsRecordPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/finops/summary`

Api Finops Summary

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `days` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## OS Job Scheduler

### `GET` `/scheduler/jobs`

Api List Jobs

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `enabled_only` | `query` | `boolean` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/scheduler/jobs`

Api Create Job

**Request Body (`application/json`):**

- Payload Model: `ScheduledJobCreatePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/scheduler/jobs/{job_key}`

Api Get Job

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `job_key` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `DELETE` `/scheduler/jobs/{job_key}`

Api Delete Job

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `job_key` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/scheduler/jobs/{job_key}/run`

Api Run Job Now

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `job_key` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/scheduler/jobs/{job_key}/toggle`

Api Toggle Job

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `job_key` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/scheduler/runs`

Api List Runs

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `job_key` | `query` | `any` | No | - |
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/scheduler/status`

Api Scheduler Status

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/scheduler/trigger-event`

Api Trigger Event Rules

**Request Body (`application/json`):**

- Payload Model: `TriggerEventMatchPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## OS Service & MCP Registry

### `GET` `/registry/audit`

Api List Audit

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `limit` | `query` | `integer` | No | - |
| `project_code` | `query` | `any` | No | - |
| `action_prefix` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/registry/audit/verify`

Api Verify Audit

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/registry/bindings`

Api List Bindings

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `query` | `any` | No | - |
| `project_code` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/registry/services`

Api List Services

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `service_kind` | `query` | `any` | No | - |
| `status` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/services`

Api Register Service

**Request Body (`application/json`):**

- Payload Model: `ServiceRegisterPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/registry/services/{slug}`

Api Get Service

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `PUT` `/registry/services/{slug}`

Api Update Service

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `ServiceUpdatePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `DELETE` `/registry/services/{slug}`

Api Delete Service

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/services/{slug}/approve`

Api Approve Service

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `ServiceApprovePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/services/{slug}/bindings`

Api Upsert Binding

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `BindingUpsertPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/services/{slug}/health`

Api Probe Service Health

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/services/{slug}/sync`

Api Sync Service

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/registry/tools`

Api List Cached Tools

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/tools/discover`

Api Discover Tools

**Request Body (`application/json`):**

- Payload Model: `ToolDiscoverPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/registry/tools/invoke`

Api Invoke Tool

**Request Body (`application/json`):**

- Payload Model: `ToolInvokePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## OS System Overview

### `GET` `/system/overview`

Unified OS Control Plane Snapshot (locomo.vision contract)

**Responses:**

- **`HTTP 200`**: Successful Response

---

## Productivity & Task Management

### `GET` `/productivity/alarms`

Mengambil daftar seluruh alarm sistem yang terkonfigurasi.

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/productivity/alarms`

Membuat alarm baru (cron berulang atau one-shot).

**Request Body (`application/json`):**

- Payload Model: `SystemAlarmCreate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `DELETE` `/productivity/alarms/{alarm_id}`

Menghapus alarm sistem.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `alarm_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `PUT` `/productivity/alarms/{alarm_id}/toggle`

Mengaktifkan atau menonaktifkan status alarm.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `alarm_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/productivity/reminders`

Mendaftarkan jadwal reminder baru untuk task atau event tertentu.

**Request Body (`application/json`):**

- Payload Model: `ProjectReminderCreate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/productivity/reminders/pending`

Melihat seluruh antrean reminder yang menunggu waktu picu.

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/productivity/reminders/{reminder_id}/dismiss`

Menandai reminder telah terkirim atau di-dismiss oleh pengguna.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `reminder_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/productivity/tasks`

Mengambil daftar task/sub-task developer dengan filter opsional.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |
| `status` | `query` | `any` | No | - |
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/productivity/tasks`

Membuat task baru atau sub-task untuk proyek tertentu.

**Request Body (`application/json`):**

- Payload Model: `ProjectTaskCreate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/productivity/tasks/today`

Mengambil agenda kerja hari ini (task overdue/due today, reminders pending, alarms aktif).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/productivity/tasks/{task_id}`

Mengambil detail lengkap task beserta sub-task dan daftar pengingatnya.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `task_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `PUT` `/productivity/tasks/{task_id}`

Memperbarui status, prioritas, atau detail task.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `task_id` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `ProjectTaskUpdate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `DELETE` `/productivity/tasks/{task_id}`

Menghapus task beserta sub-task turunannya.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `task_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## System Health

### `GET` `/health`

Api Health

**Responses:**

- **`HTTP 200`**: Successful Response

---

## Third-Party Integrations Hub

### `GET` `/integrations`

Mengambil daftar integrasi layanan eksternal yang terdaftar.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/integrations/register`

Mendaftarkan integrasi layanan pihak ketiga baru (Google Calendar, Outlook, WhatsApp, dll).

**Request Body (`application/json`):**

- Payload Model: `IntegrationRegister`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/integrations/webhook/{service_name}`

Hardened Inbound Webhook Receiver (v12.5.0 / AD-018).
- Verifies HMAC-SHA256 (`X-Hub-Signature-256` or `X-Locomo-Signature-256`) when
  `LOCOMO_WEBHOOK_SECRET_<SERVICE>` or `LOCOMO_WEBHOOK_SECRET` is configured (fail-closed 401).
- Scrubs payload with recursive DLP before emitting to Event Bus (which triggers `event_rule` jobs).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `service_name` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/integrations/{integration_id}`

Mendapatkan detail profil dan konfigurasi integrasi tertentu.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `integration_id` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/integrations/{integration_id}/credentials`

Menyimpan atau memperbarui kredensial/token otentikasi terenkripsi.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `integration_id` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `IntegrationCredentialSet`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/integrations/{integration_id}/events`

Mengambil riwayat event/sinkronisasi dari integrasi layanan tertentu.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `integration_id` | `path` | `string` | Yes | - |
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/integrations/{integration_id}/events`

Mencatat event sinkronisasi data yang berhasil diambil dari provider eksternal.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `integration_id` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `IntegrationEventCreate`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Tools & MCP

### `GET` `/mcp/manifest`

Get Mcp Manifest

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `GET` `/tools`

List Tools

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `POST` `/tools/log`

Mencatat eksekusi tool ke tabel tool_usage_log untuk analitik performa dan observabilitas OS.

**Request Body (`application/json`):**

- Payload Model: `ToolLogPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tools/register`

Api Register Tool

**Request Body (`application/json`):**

- Payload Model: `ToolRegisterPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/tools/resolve`

Api Resolve Tool

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `x-runtime-os` | `header` | `any` | No | - |

**Request Body (`application/json`):**

- Payload Model: `ToolResolvePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/tools/{project_code}/manifest`

Dynamic Tool Allowlist API:
Menghasilkan manifest tool yang diizinkan dan relevan sesuai sidik jari tech stack proyek aktif.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## Voice Engine

### `POST` `/voice/ask`

End-to-End REST: Menerima teks pertanyaan -> LLM Kognitif berkonteks -> Menghasilkan audio jawaban.

**Request Body (`application/json`):**

- Payload Model: `AskRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/voice/greeting`

Mengembalikan byte audio sambutan pembuka dinamis (MP3/WAV) untuk diputar saat aplikasi boot.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `project_code` | `query` | `string` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/voice/status`

Pemeriksaan kesehatan STT (Faster-Whisper), TTS (Edge-TTS), dan Wyoming Piper.

**Responses:**

- **`HTTP 200`**: Successful Response

---

### `GET` `/voice/traces`

Mengambil riwayat log telemetri aktivitas suara dari PostgreSQL.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/voice/transcribe`

Transkripsi file audio (WAV/MP3) menjadi teks.

**Request Body (`application/json`):**


**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/voice/tts`

Sintesis teks menjadi file audio streaming.

**Request Body (`application/json`):**

- Payload Model: `TTSRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

## WhatsApp Integration

### `GET` `/whatsapp/messages`

Mengambil daftar ringkasan pesan terkini dari store lokal wacli (metadata only).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `limit` | `query` | `integer` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/whatsapp/send`

Mengirim pesan teks ke nomor WhatsApp penerima via wacli.

**Request Body (`application/json`):**

- Payload Model: `WASendRequest`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/whatsapp/status`

Memeriksa status pairing / login WhatsApp di wacli.

**Responses:**

- **`HTTP 200`**: Successful Response

---

## WikiSkills

### `GET` `/skills/catalog/all`

Menampilkan seluruh katalog skill yang terindeks di sistem.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `category` | `query` | `any` | No | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/skills/ingest`

Memicu proses ingestion dan embedding semantik seluruh skill dari library.

**Request Body (`application/json`):**

- Payload Model: `IngestPayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/skills/search`

Pencarian semantik berbasis Vektor HNSW (AD-015: 1024-dimensi via Ollama qwen3-embedding:0.6b).
Mengembalikan daftar skill paling relevan untuk diinjeksikan secara selektif (Progressive Disclosure).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `q` | `query` | `string` | Yes | Query pencarian semantik (niat developer / error) |
| `limit` | `query` | `integer` | No | - |
| `category` | `query` | `any` | No | - |
| `threshold` | `query` | `number` | No | Batas minimum cosine similarity |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `GET` `/skills/{slug}`

Mengambil isi instruksi lengkap markdown (Tier 2) untuk diinjeksikan ke prompt agen aktif.

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---

### `POST` `/skills/{slug}/rate`

Mencatat telemetri hasil eksekusi skill ke tabel wiki_skill_executions
dan memperbarui success_count / failure_count (Validation Gating).

**Parameters:**

| Parameter | In | Type | Required | Description |
|:---|:---:|:---:|:---:|:---|
| `slug` | `path` | `string` | Yes | - |

**Request Body (`application/json`):**

- Payload Model: `SkillRatePayload`

**Responses:**

- **`HTTP 200`**: Successful Response
- **`HTTP 422`**: Validation Error

---
