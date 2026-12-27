---
name: locomo-agent-os
description: Locomo Agent OS v12.5 — Cognitive Gateway, isolated per-project cortex, local pgvector embeddings (AD-015), and zero-exposure keylocker (AD-017).
---

# Locomo Agent OS System Protocol (v12.5)

## 1. Zero-Touch Auto-Boot Sequence
When starting work in any workspace containing `.locomo`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, or `.cursorrules`:
1. Resolve `project_code` from `.locomo`.
2. Fetch cognitive state from Gateway:
   - `GET http://localhost:8000/memory/cortex?project_code=<project_code>` (or MCP tool `get_cortex_state`)
   - Check latest lines of `~/.locomo.agent/docs/<project_code>/changelog.md` and `error-traces.log`.
3. Report concisely at session start:
   - **Locomo OS Mode:** `[OS_MODE: COGNITIVE v12.5]`
   - **Active Project:** `<project_name>` (`<project_code>`)
   - **Current Phase / Last Work Done / Active Task**

## 2. Canonical Stack & Services (v12.5)
- `locomo-gateway` (`http://127.0.0.1:8000` REST & Streamable HTTP MCP `/mcp`, `8001` WS, `18889` A2A)
- `locomo-pgvector-db` (`pgvector/pgvector:pg15`, `127.0.0.1:5433`, DB `locomo_memory`)
- `locomo-ollama-local` (`ollama/ollama`, `127.0.0.1:11434`)
- **Multi-Host SSoT Rule:** When both Windows and WSL2 are present, **WSL2 `~/.locomo.agent` is the Single Source of Truth (SSoT)** and Windows `%USERPROFILE%\.locomo.agent` is a thin **Mirror Bridge** (`cli/` + `mirror-bridge.json`).

## 3. Mandatory Architectural Guardrails
- **AD-015 (Local Embedding):** Canonical model `qwen3-embedding:0.6b` (exactly `1024` dimensions) in `embedding_v2 VECTOR(1024)`. Zero pseudo-hashing; raise explicit errors if embedding fails.
- **AD-017 (Zero-Exposure Secrets):** Never write plaintext API keys, passwords, SSH private keys, or production `.env` into chat, `changelog.md`, `cognitive_memories`, or git repos. Use `locomo.keylocker` (`lkl://...`).
- **Zero-Amnesia Reporting:** Always send header `X-Agent-Name: <agent_name>` when logging to:
  - `POST /memory/changelog`
  - `POST /memory/error`
  - `POST /memory/cortex/transition`
  - `POST /memory/store`

## 4. CLI Quick Reference
- Install / Update OS: `./install.sh` (Linux/WSL/macOS), `.\install.ps1` (Windows), `./update.sh` (update existing).
- Register Project + Universal Bootstrap (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.mcp.json`) + Auto-Scan: `locomo init <path>`
- Manual AST Repo-Map & Symbol Push: `locomo scan <path>`
- Status / Models / Log: `locomo status`, `locomo models`, `locomo log`
