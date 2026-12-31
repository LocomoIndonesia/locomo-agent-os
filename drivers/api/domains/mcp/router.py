from fastapi import APIRouter, HTTPException, Request, Header
from typing import Optional, List, Dict, Any
import json
import os

from core.config import settings
from core.database import get_db_connection
from utils.path_resolver import lookup_project_metadata
from tools_registry import get_all_tools, register_tool, resolve_command
from domains.mcp.models import ToolRegisterPayload, ToolResolvePayload, ToolLogPayload
from domains.mcp.manifest import MCP_MANIFEST
from domains.agents.router import _resolve_agent_name

router = APIRouter(tags=["Tools & MCP Gateway"])

@router.get("/tools")
def list_tools():
    conn = get_db_connection()
    tools = get_all_tools(conn)
    conn.close()
    return {"status": "success", "count": len(tools), "tools": tools}


@router.post("/tools/register")
def api_register_tool(data: ToolRegisterPayload):
    conn = get_db_connection()
    res = register_tool(conn, data.dict(), settings.LOCOMO_HOME)
    conn.close()
    return {"status": "success", "tool": res}


@router.post("/tools/resolve")
def api_resolve_tool(data: ToolResolvePayload, x_runtime_os: Optional[str] = Header(default=None)):
    target_os = data.runtime_os or x_runtime_os or "wsl"
    conn = get_db_connection()
    cmd = resolve_command(conn, data.tool_name, data.args or "", target_os, data.service_name)
    conn.close()
    return {
        "status": "success",
        "tool_name": data.tool_name,
        "runtime_os": target_os,
        "command": cmd
    }


@router.get("/tools/{project_code}/manifest")
def api_get_tool_manifest(project_code: str):
    """
    Dynamic Tool Allowlist API:
    Menghasilkan manifest tool yang diizinkan dan relevan sesuai sidik jari tech stack proyek aktif.
    """
    conn = get_db_connection(register=False)
    meta = lookup_project_metadata(conn, project_code)
    conn.close()

    tech_stack = meta.get("tech_stack") if meta else {}
    if isinstance(tech_stack, str):
        try:
            tech_stack = json.loads(tech_stack)
        except Exception:
            tech_stack = {}
    elif not tech_stack:
        tech_stack = {}

    detected_tech = []
    allowed_tools = [
        {"name": "git", "tier": 2, "environment": "wsl_native", "executable": "git", "allowed_subcommands": ["status", "diff", "add", "commit", "push", "checkout", "log"]}
    ]
    forbidden_tools = []

    tech_keys_str = " ".join([f"{k} {v}" for k, v in tech_stack.items()]).lower()

    if "dotnet" in tech_keys_str or "csproj" in tech_keys_str or "csharp" in tech_keys_str:
        detected_tech.append("dotnet_wpf")
        allowed_tools.append({
            "name": "dotnet",
            "tier": 3,
            "environment": "windows_host",
            "executable": "dotnet",
            "allowed_subcommands": ["build", "run", "test", "restore", "clean"]
        })
        allowed_tools.append({
            "name": "sqlcmd",
            "tier": 3,
            "environment": "windows_host",
            "executable": "sqlcmd",
            "allowed_subcommands": ["-S", "-U", "-P", "-Q", "-i"]
        })

    if "python" in tech_keys_str or "fastapi" in tech_keys_str or "requirements" in tech_keys_str:
        detected_tech.append("python_fastapi")
        allowed_tools.append({
            "name": "python3",
            "tier": 2,
            "environment": "wsl_native",
            "executable": "python3",
            "allowed_subcommands": ["-m", "pytest", "script.py"]
        })
        allowed_tools.append({
            "name": "pytest",
            "tier": 2,
            "environment": "wsl_native",
            "executable": "pytest",
            "allowed_subcommands": ["-v", "-k", "--tb=short"]
        })

    if "docker" in tech_keys_str or "compose" in tech_keys_str or "container" in tech_keys_str:
        detected_tech.append("docker")
        allowed_tools.append({
            "name": "docker compose",
            "tier": 1,
            "environment": "wsl_docker",
            "executable": "docker compose",
            "allowed_subcommands": ["up", "down", "restart", "logs", "exec", "ps"]
        })

    if "php" in tech_keys_str or "laravel" in tech_keys_str:
        detected_tech.append("php_laravel")
        allowed_tools.append({
            "name": "php artisan",
            "tier": 1,
            "environment": "wsl_docker",
            "executable": "php artisan",
            "allowed_subcommands": ["migrate", "test", "route:list", "make:model", "make:migration"]
        })
        allowed_tools.append({
            "name": "composer",
            "tier": 1,
            "environment": "wsl_docker",
            "executable": "composer",
            "allowed_subcommands": ["install", "update", "require", "dump-autoload"]
        })
    else:
        forbidden_tools.extend(["php artisan", "composer"])

    if "node" in tech_keys_str or "react" in tech_keys_str or "vue" in tech_keys_str:
        detected_tech.append("node_frontend")
        allowed_tools.append({
            "name": "npm",
            "tier": 2,
            "environment": "wsl_native",
            "executable": "npm",
            "allowed_subcommands": ["run build", "run dev", "test", "install"]
        })
    else:
        if "php_laravel" not in detected_tech:
            forbidden_tools.extend(["npm", "pnpm", "yarn"])

    return {
        "status": "success",
        "project_code": project_code,
        "detected_tech": list(set(detected_tech)),
        "allowed_tools": allowed_tools,
        "forbidden_tools": list(set(forbidden_tools))
    }


@router.post("/tools/log")
def api_log_tool_usage(data: ToolLogPayload, request: Request):
    """
    Mencatat eksekusi tool ke tabel tool_usage_log untuk analitik performa dan observabilitas OS.
    """
    agent_name = _resolve_agent_name(request, data.agent_id)
    from core.dlp import scrub_dlp_text
    safe_cmd = scrub_dlp_text(data.command_used) if data.command_used else data.command_used
    safe_args = scrub_dlp_text(data.args_summary) if data.args_summary else data.args_summary
    conn = get_db_connection(register=False)
    cur = conn.cursor()
    raw_env = str(data.env_target or "dev").strip().lower()
    env_target = "dev" if raw_env.startswith("dev") else ("live" if raw_env in ("prod", "production", "live") else raw_env[:10])
    cur.execute("""
        INSERT INTO tool_usage_log
            (project_code, tool_name, agent_id, session_id, command_used, args_summary, exit_code, duration_ms, success, env_target, used_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
        RETURNING id, used_at;
    """, (
        data.project_code, data.tool_name, agent_name, data.session_id,
        safe_cmd, safe_args, data.exit_code, data.duration_ms,
        data.success, env_target
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return {
        "status": "success",
        "log_id": str(row[0]),
        "used_at": str(row[1])
    }


@router.get("/mcp/manifest")
def get_mcp_manifest(profile: str = "full"):
    from domains.mcp.service import filter_tools_for_profile

    norm_profile = (profile or "full").strip().lower()
    if norm_profile not in ("core", "orchestrator", "full"):
        norm_profile = "full"
    if norm_profile == "full":
        return MCP_MANIFEST
    filtered = dict(MCP_MANIFEST)
    filtered["profile"] = norm_profile
    filtered["tools"] = filter_tools_for_profile(MCP_MANIFEST.get("tools") or [], norm_profile)
    return filtered
