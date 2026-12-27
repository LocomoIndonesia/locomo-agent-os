# Locomo Agent OS Auto-Boot Rules (v12.5)

Every AI coding agent (AntiGravity, Claude Code, Gemini CLI, Codex, Cursor, OpenCode, Aider, OpenClaw) operating inside this workspace **MUST** follow the **Zero-Touch & Zero-Amnesia** protocol:

## 1. Zero-Touch Auto-Boot
- Resolve `project_code` from `.locomo`.
- Sync state from `GET http://localhost:8000/memory/cortex?project_code=<project_code>` (or MCP tool `get_cortex_state` via `http://localhost:8000/mcp`).
- Check the latest entries of `~/.locomo.agent/docs/<project_code>/changelog.md` and `error-traces.log`.

## 2. Multi-Host Topology & Execution Tiers
- When both Windows and WSL2 exist, **WSL2 `~/.locomo.agent` is the Single Source of Truth (SSoT)**; Windows `%USERPROFILE%\.locomo.agent` is a thin Mirror Bridge.
- Execution tiers: **Tier 1** Docker container -> **Tier 2** WSL/Linux native -> **Tier 3** Windows host tools (when Windows ecosystem is required).

## 3. Canonical Guardrails
- **AD-015:** Local embedding model `qwen3-embedding:0.6b` (`1024`-dim) in `embedding_v2 VECTOR(1024)`. Zero pseudo-hashing.
- **AD-017:** Zero plaintext secrets in chat, git, changelogs, or `cognitive_memories`. Use `locomo.keylocker` (`lkl://...`).
- **Zero-Amnesia Tracing:** Always include `X-Agent-Name: <agent_name>` on `POST /memory/changelog`, `POST /memory/error`, `POST /memory/cortex/transition`, and `POST /memory/store`.
