"""cli/agent_probe.py — Single-Active-Agent Capability Discovery (Skills, Plugins, MCP).

Strictly inspects ONLY the single currently running agent harness (never dumps
skills/configs of other installed agents on the device) and extracts ONLY safe
metadata (names, descriptions, enabled flags — zero credentials per AD-017).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

KNOWN_AGENTS = (
    "antigravity",
    "claude",
    "codex",
    "cursor",
    "opencode",
    "openclaw",
    "windsurf",
    "aider",
    "hermes",
    "copilot",
)

# Strictly scoped per-agent paths; NEVER scanned across all agents at once.
AGENT_CAPABILITY_PROFILES: Dict[str, Dict[str, List[str]]] = {
    "antigravity": {
        "skill_dirs": [
            "~/.gemini/antigravity/builtin/skills",
            "~/.gemini/config/skills",
            "~/.gemini/antigravity/skills",
        ],
        "plugin_dirs": [
            "~/.gemini/config/plugins",
            "~/.gemini/antigravity/plugins",
        ],
        "mcp_files": [
            "~/.gemini/antigravity/mcp_config.json",
            "~/.gemini/settings.json",
        ],
    },
    "claude": {
        "skill_dirs": ["~/.claude/skills"],
        "plugin_dirs": ["~/.claude/plugins"],
        "mcp_files": ["~/.claude.json", "~/.claude/settings.json"],
    },
    "cursor": {
        "skill_dirs": ["~/.cursor/skills"],
        "plugin_dirs": ["~/.cursor/extensions"],
        "mcp_files": ["~/.cursor/mcp.json"],
    },
    "codex": {
        "skill_dirs": ["~/.codex/skills"],
        "plugin_dirs": [],
        "mcp_files": ["~/.codex/config.toml", "~/.codex/mcp.json"],
    },
    "opencode": {
        "skill_dirs": ["~/.config/opencode/skills"],
        "plugin_dirs": ["~/.config/opencode/plugins"],
        "mcp_files": ["~/.config/opencode/opencode.json"],
    },
    "openclaw": {
        "skill_dirs": ["~/.openclaw/skills"],
        "plugin_dirs": ["~/.openclaw/plugins"],
        "mcp_files": ["~/.openclaw/openclaw.json"],
    },
    "windsurf": {
        "skill_dirs": ["~/.codeium/windsurf/skills"],
        "plugin_dirs": [],
        "mcp_files": ["~/.codeium/windsurf/mcp_config.json"],
    },
}

_ENV_HINTS: List[Tuple[str, str]] = [
    ("ANTIGRAVITY_AGENT", "antigravity"),
    ("ANTIGRAVITY_HOME", "antigravity"),
    ("GEMINI_CLI", "antigravity"),
    ("CLAUDECODE", "claude"),
    ("CLAUDE_CODE", "claude"),
    ("CLAUDE_CODE_ENTRYPOINT", "claude"),
    ("CODEX_SANDBOX", "codex"),
    ("CODEX_CI", "codex"),
    ("CODEX_HOME", "codex"),
    ("CURSOR_TRACE_ID", "cursor"),
    ("CURSOR_AGENT", "cursor"),
    ("OPENCODE", "opencode"),
    ("OPENCODE_CLIENT", "opencode"),
    ("OPENCLAW", "openclaw"),
    ("OPENCLAW_HOME", "openclaw"),
    ("WINDSURF_AGENT", "windsurf"),
    ("AIDER_MODEL", "aider"),
]


def _normalize_agent(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    low = str(name).strip().lower()
    if not low or low == "unknown-agent":
        return None
    for agent in KNOWN_AGENTS:
        if agent in low:
            return agent
    return re.sub(r"[^a-z0-9_-]", "", low)[:40] or None


def _detect_from_proc_tree(max_depth: int = 12) -> Optional[str]:
    """Walk Linux /proc/<pid> ancestry to identify the active host harness."""
    pid = os.getpid()
    seen = set()
    for _ in range(max_depth):
        if pid <= 1 or pid in seen:
            break
        seen.add(pid)
        proc_dir = Path(f"/proc/{pid}")
        if not proc_dir.is_dir():
            break
        try:
            comm = (proc_dir / "comm").read_text(encoding="utf-8", errors="ignore").strip().lower()
            cmdline = (proc_dir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
            hay = f"{comm} {cmdline}"
            for agent in KNOWN_AGENTS:
                if agent in hay:
                    return agent
            stat_text = (proc_dir / "stat").read_text(encoding="utf-8", errors="ignore")
            rparen = stat_text.rfind(")")
            if rparen != -1:
                fields = stat_text[rparen + 2 :].split()
                pid = int(fields[1])  # ppid
                continue
        except Exception:
            break
        break
    return None


def detect_active_agent(
    explicit_agent: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], str]:
    """Detect ONLY the single currently running agent harness. Never guesses 'all'."""
    norm = _normalize_agent(explicit_agent)
    if norm:
        return norm, "explicit"

    environ = env if env is not None else os.environ
    for key in ("LOCOMO_AGENT_NAME", "X_AGENT_NAME", "AGENT_NAME"):
        norm = _normalize_agent(environ.get(key))
        if norm:
            return norm, f"env:{key}"

    for env_key, agent in _ENV_HINTS:
        if environ.get(env_key):
            return agent, f"env:{env_key}"

    proc_hit = _detect_from_proc_tree()
    if proc_hit:
        return proc_hit, "process_tree"

    return None, "undetected"


def _read_skill_frontmatter(skill_md: Path) -> Dict[str, str]:
    meta: Dict[str, str] = {}
    try:
        head = skill_md.read_text(encoding="utf-8", errors="ignore")[:2048]
    except Exception:
        return meta
    m = re.match(r"^---\r?\n([\s\S]*?)\r?\n---", head)
    if not m:
        return meta
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            k_clean = k.strip().lower()
            if k_clean in ("name", "description", "category"):
                meta[k_clean] = v.strip().strip('"').strip("'")[:240]
    return meta


def _scan_skill_dirs(dirs: List[Path], source_scope: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen: set = set()
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except Exception:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            skill_md = entry / "SKILL.md"
            if not skill_md.is_file():
                continue
            slug = entry.name.strip().lower()
            if slug in seen:
                continue
            seen.add(slug)
            fm = _read_skill_frontmatter(skill_md)
            items.append({
                "name": fm.get("name") or slug,
                "slug": slug,
                "description": fm.get("description") or "",
                "scope": source_scope,
            })
    return items


def _scan_plugin_dirs(dirs: List[Path]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen: set = set()
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except Exception:
            continue
        for entry in entries:
            if entry.is_dir():
                name = entry.name.strip()
                if name.startswith(".") or name in seen:
                    continue
                seen.add(name)
                items.append({"name": name, "enabled": True})
            elif entry.is_file() and entry.name == "installed_plugins.json":
                try:
                    data = json.loads(entry.read_text(encoding="utf-8", errors="ignore"))
                    plugins = data.get("plugins") if isinstance(data, dict) else data
                    if isinstance(plugins, dict):
                        for p_name, p_meta in plugins.items():
                            if p_name not in seen:
                                seen.add(p_name)
                                enabled = bool(p_meta.get("enabled", True)) if isinstance(p_meta, dict) else True
                                items.append({"name": str(p_name), "enabled": enabled})
                except Exception:
                    pass
    return items


def _scan_mcp_files(files: List[Path]) -> List[Dict[str, Any]]:
    """Extract ONLY MCP server names and enabled flags — NEVER env/headers/tokens."""
    servers: List[Dict[str, Any]] = []
    seen: set = set()
    for f in files:
        if not f.is_file():
            continue
        try:
            raw = f.read_text(encoding="utf-8", errors="ignore")
            if f.suffix.lower() == ".json":
                data = json.loads(raw)
                mcp_map = data.get("mcpServers") or data.get("mcp_servers") or data.get("mcp") or {}
                if isinstance(mcp_map, dict):
                    for srv_name, cfg in mcp_map.items():
                        if srv_name in seen:
                            continue
                        seen.add(srv_name)
                        disabled = bool(cfg.get("disabled", False)) if isinstance(cfg, dict) else False
                        servers.append({"name": str(srv_name), "enabled": not disabled})
            elif f.suffix.lower() == ".toml":
                for m in re.finditer(r"^\s*\[mcp_servers\.([A-Za-z0-9_.-]+)\]", raw, re.MULTILINE):
                    srv_name = m.group(1)
                    if srv_name not in seen:
                        seen.add(srv_name)
                        servers.append({"name": srv_name, "enabled": True})
        except Exception:
            continue
    return servers


def probe_active_agent_capabilities(
    explicit_agent: Optional[str] = None,
    workspace_path: Optional[str] = None,
    home_dir: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Audit native skills, plugins, and MCP servers ONLY for the active agent."""
    agent_name, detected_via = detect_active_agent(explicit_agent=explicit_agent, env=env)
    if not agent_name:
        return {
            "status": "undetected",
            "agent_name": None,
            "detected_via": detected_via,
            "detail": "Tidak dapat mendeteksi agent yang sedang berjalan. Gunakan --agent <nama> atau set LOCOMO_AGENT_NAME.",
            "skills": [],
            "plugins": [],
            "mcp_servers": [],
        }

    home = Path(home_dir).expanduser() if home_dir else Path.home()
    profile = AGENT_CAPABILITY_PROFILES.get(agent_name, {"skill_dirs": [], "plugin_dirs": [], "mcp_files": []})

    def _expand(raw_path: str) -> Path:
        if raw_path.startswith("~/"):
            return home / raw_path[2:]
        return Path(raw_path)

    skill_dirs = [_expand(p) for p in profile.get("skill_dirs", [])]
    plugin_dirs = [_expand(p) for p in profile.get("plugin_dirs", [])]
    mcp_files = [_expand(p) for p in profile.get("mcp_files", [])]

    skills = _scan_skill_dirs(skill_dirs, source_scope="agent_native")
    if workspace_path:
        ws = Path(workspace_path)
        ws_skills = _scan_skill_dirs([ws / ".agents" / "skills"], source_scope="workspace")
        existing_slugs = {s["slug"] for s in skills}
        for s in ws_skills:
            if s["slug"] not in existing_slugs:
                skills.append(s)
        mcp_files.append(ws / ".mcp.json")

    plugins = _scan_plugin_dirs(plugin_dirs)
    mcp_servers = _scan_mcp_files(mcp_files)

    payload = {
        "agent_name": agent_name,
        "detected_via": detected_via,
        "skills": skills,
        "plugins": plugins,
        "mcp_servers": mcp_servers,
    }
    snap_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    payload["snapshot_hash"] = snap_hash
    payload["status"] = "success"
    payload["counts"] = {
        "skills": len(skills),
        "plugins": len(plugins),
        "mcp_servers": len(mcp_servers),
    }
    return payload
