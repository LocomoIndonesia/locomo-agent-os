#!/usr/bin/env python3
"""
setup_os.py — Locomo Agent OS Cross-Platform Installer, Updater & Container Synchronizer

Supports Linux, WSL2, macOS, and Windows (Python 3.8+ stdlib only).
Handles:
  1. Environment & Home detection (WSL/Linux ~/.locomo.agent or Windows %USERPROFILE%\\.locomo.agent)
  2. Automatic NEW_INSTALL vs UPDATE detection
  3. Clean source sync with strict protection for live tenant docs/, secrets/, backups/, and .env
  4. Legacy credential adoption & automatic strong secret generation for new installs
  5. Container layout synchronization (legacy v11 cleanup -> v12.5 compose stack, preserving volumes)
  6. Idempotent unified PostgreSQL schema migration runner (v11 -> v12.5)
  7. Non-destructive Cortex JSON schema upgrade & PostgreSQL os_projects/cortex_state upsert
  8. Ollama canonical embedding model check (qwen3-embedding:0.6b) & CLI PATH registration
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

OS_VERSION = "12.5"
GATEWAY_VERSION = "12.5.0"
COMPOSE_PROJECT = "locomo-agent-gateway"
REQUIRED_VOLUMES = ("locomo_pg_data", "locomo_ollama_data")
LEGACY_CONTAINERS = (
    "semantic-api",
    "locomo-semantic-api",
    "locomo-db",
    "db",
)
MANAGED_CONTAINERS = (
    "locomo-pgvector-db",
    "locomo-ollama-local",
    "locomo-gateway",
)
SYSTEM_DOCS_DIRS = {
    "architecture",
    "research",
    "wiki",
    "fplans",
    "_global",
    "changelogs",
    "_sql_backup",
}
MIGRATION_SQL_FILES = (
    "drivers/init-db.sql",
    "drivers/migrate_schema.sql",
    "drivers/migrate_schema_v12.sql",
    "drivers/api/migrate_schema_v12.sql",
    "drivers/api/migrate_bootstrap_v12.sql",
    "drivers/api/migrate_ad015_qwen3_1024.sql",
    "drivers/api/migrate_gel_e_durable.sql",
    "drivers/api/migrate_gel_f_embedding_meta.sql",
    "drivers/api/migrate_v12_5_fixes.sql",
    "drivers/api/migrate_v12_5_os_control_plane.sql",
    "drivers/api/migrate_p0_file_locks_scope.sql",
    "drivers/api/migrate_p1_hybrid_memory.sql",
    "drivers/api/migrate_p2_skills_hygiene.sql",
    "drivers/api/task_registry.sql",
)
CORE_SYNC_DIRS = (
    "cli",
    "scripts",
    "skills",
    "clients",
    "cortex/prompts",
)
CORE_DOC_SUBDIRS = (
    "architecture",
    "research",
    "wiki",
    "fplans",
)
CORE_ROOT_FILES = (
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    "SECURITY.md",
    "SKILL.md",
    "skills.json",
)
CORE_DRIVER_FILES = (
    "drivers/.env.example",
    "drivers/docker-compose.yml",
    "drivers/init-db.sql",
    "drivers/init-ollama.sh",
    "drivers/migrate_embedding_v11.py",
    "drivers/migrate_schema.sql",
    "drivers/migrate_schema_v12.sql",
)
API_EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".venv", "venv"}
API_EXCLUDE_FILES = {"query.py", "test_card.png"}
VALID_PHASES = {"TRIAGE", "THINK", "SYNC", "ACT", "REFLECT"}


def log(msg: str) -> None:
    print(f"[locomo-setup] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[locomo-setup][WARN] {msg}", file=sys.stderr, flush=True)


def run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    input_text: str | None = None,
    check: bool = True,
    capture: bool = True,
) -> subprocess.CompletedProcess:
    """Execute a subprocess safely without shell interpolation."""
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=input_text,
        text=True,
        capture_output=capture,
        check=check,
    )


def _find_windows_user_home_from_wsl() -> Path | None:
    """Locate the matching Windows user home (/mnt/c/Users/<user>) when running inside WSL2."""
    users_root = Path("/mnt/c/Users")
    if not users_root.exists():
        return None
    wsl_user = os.getenv("USER") or Path.home().name
    candidate = users_root / wsl_user
    if candidate.exists() and candidate.is_dir():
        return candidate
    # Fallback: check if any non-system user directory already has .locomo.agent
    skip_names = {"Public", "Default", "Default User", "All Users"}
    for entry in sorted(users_root.iterdir()):
        if entry.is_dir() and entry.name not in skip_names and (entry / ".locomo.agent").exists():
            return entry
    return None


def _detect_wsl_from_windows() -> tuple[bool, str | None]:
    """Detect whether WSL2 is available when running on Windows host."""
    res = run_cmd(["wsl", "-l", "-q"], check=False)
    if res.returncode != 0 or not res.stdout.strip():
        return False, None
    # Strip null bytes emitted by UTF-16LE wsl.exe output
    distros = [line.replace("\x00", "").strip() for line in res.stdout.splitlines()]
    distros = [d for d in distros if d and not d.lower().startswith("docker-desktop")]
    if not distros:
        return False, None
    return True, distros[0]


def detect_hosts(os_family: str | None = None, *, check_docker: bool = True) -> dict:
    """Detect all hosts available on this machine (win, wsl2, docker, mac, linux)."""
    if os_family is None:
        sys_name = platform.system().lower()
        if sys_name == "linux":
            is_wsl = bool(os.getenv("WSL_DISTRO_NAME"))
            if not is_wsl:
                try:
                    is_wsl = "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
                except OSError:
                    pass
            os_family = "wsl" if is_wsl else "linux"
        elif sys_name == "windows":
            os_family = "windows"
        elif sys_name == "darwin":
            os_family = "macos"
        else:
            os_family = sys_name

    hosts: list[str] = []
    win_home: Path | None = None
    wsl_distro: str | None = os.getenv("WSL_DISTRO_NAME") or None

    if os_family == "wsl":
        hosts.append("wsl2")
        if not wsl_distro:
            wsl_distro = "Ubuntu"
        win_home = _find_windows_user_home_from_wsl()
        if win_home is not None:
            hosts.append("windows")
    elif os_family == "windows":
        hosts.append("windows")
        win_home = Path.home().resolve()
        has_wsl, detected_distro = _detect_wsl_from_windows()
        if has_wsl:
            hosts.append("wsl2")
            wsl_distro = detected_distro
    elif os_family == "macos":
        hosts.append("macos")
    else:
        hosts.append("linux")

    docker_available = False
    if check_docker:
        res = run_cmd(["docker", "info"], check=False)
        docker_available = res.returncode == 0
        if docker_available:
            hosts.append("docker")

    return {
        "current_os": os_family,
        "hosts_detected": hosts,
        "has_windows": "windows" in hosts,
        "has_wsl2": "wsl2" in hosts,
        "has_docker": docker_available,
        "wsl_distro": wsl_distro,
        "windows_user_home": str(win_home) if win_home else None,
        "windows_mirror_home": str(win_home / ".locomo.agent") if win_home else None,
    }


def resolve_host_topology(host_info: dict, *, force_standalone_windows: bool = False) -> dict:
    """Apply SSoT policy: when both Windows and WSL2 exist, WSL2 is SSoT and Windows is Mirror Bridge."""
    has_win = bool(host_info.get("has_windows"))
    has_wsl2 = bool(host_info.get("has_wsl2"))
    current = host_info.get("current_os")

    if has_win and has_wsl2 and not force_standalone_windows:
        return {
            "topology": "dual_wsl2_ssot_win_mirror",
            "ssot_host": "wsl2",
            "mirror_hosts": ["windows"],
            "role_here": "ssot" if current == "wsl" else "mirror_bridge",
            "sync_windows_mirror": current == "wsl" and bool(host_info.get("windows_mirror_home")),
        }

    return {
        "topology": f"standalone_{current}",
        "ssot_host": current,
        "mirror_hosts": [],
        "role_here": "ssot",
        "sync_windows_mirror": False,
    }


def _to_windows_drive_path(path: Path) -> str:
    """Convert /mnt/c/Users/... to C:\\Users\\... for Windows bridge metadata."""
    s = str(path).replace("/", "\\")
    m = re.match(r"^\\mnt\\([a-zA-Z])\\(.*)$", s)
    if m:
        return f"{m.group(1).upper()}:\\{m.group(2)}"
    return s


def sync_windows_mirror_bridge(
    repo_root: Path,
    wsl_home: Path,
    win_mirror_home: Path,
    *,
    wsl_distro: str = "Ubuntu",
    dry_run: bool = False,
    archive_win_docs: bool = False,
) -> dict:
    """Sync thin Windows Mirror Bridge (cli/ + mirror-bridge.json + README.md) and detect/optionally archive split-brain docs."""
    split_brain_items: list[str] = []
    archived_items: list[str] = []
    archived_docs_to: str | None = None
    win_docs = win_mirror_home / "docs"
    if win_docs.exists():
        for entry in sorted(win_docs.iterdir()):
            split_brain_items.append(entry.name)

    if archive_win_docs and split_brain_items and not dry_run:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        archive_dir = win_mirror_home / f"_archive_legacy_win_docs_{ts}"
        archive_dir.mkdir(parents=True, exist_ok=True)
        for entry in sorted(win_docs.iterdir()):
            shutil.move(str(entry), str(archive_dir / entry.name))
            archived_items.append(entry.name)
        archived_docs_to = str(archive_dir)
        split_brain_items = []

    win_cli_src = repo_root / "cli"
    win_cli_dst = win_mirror_home / "cli"
    win_cli_files = ("locomo.py", "locomo.cmd", "locomo.ps1", "agent_probe.py", "graph_scanner.py")

    win_home_str = _to_windows_drive_path(win_mirror_home)
    bridge_meta = {
        "architecture": f"Locomo Agent OS v{OS_VERSION} - Dual Environment Bridge",
        "os_version": OS_VERSION,
        "gateway_version": GATEWAY_VERSION,
        "mirror_type": "windows_host_bridge",
        "ssot_host": "wsl2",
        "wsl_distro": wsl_distro,
        "wsl_home": str(wsl_home),
        "unc_path": f"\\\\wsl.localhost\\{wsl_distro}{str(wsl_home).replace('/', chr(92))}",
        "gateway_url": "http://localhost:8000",
        "memory_access": {
            "short_term_cortex": "http://localhost:8000/memory/cortex",
            "long_term_vector": "http://localhost:8000/memory/query",
            "direct_fs_docs": f"\\\\wsl.localhost\\{wsl_distro}{str(wsl_home).replace('/', chr(92))}\\docs",
        },
        "execution_policy": {
            "tier_1_primary": "Docker Container (docker compose exec <service> <cmd>)",
            "tier_2_secondary": "WSL2 Linux Shell (wsl <cmd>)",
            "tier_3_fallback": "Windows Native Host Tools (powershell / dotnet)",
        },
        "cli_windows_path": f"{win_home_str}\\cli",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    readme_text = (
        f"# Locomo Agent OS v{OS_VERSION} -- Windows Host Mirror Bridge\n\n"
        "Folder ini adalah **Mirror Bridge** pada host Windows.\n"
        "**Single Source of Truth (SSoT)** berada di WSL2.\n\n"
        "## Aturan Arsitektur Dual-Host\n"
        f"- **WSL2 SSoT:** `{wsl_home}` (`{bridge_meta['unc_path']}`)\n"
        f"- **Gateway API:** `http://localhost:8000`\n"
        f"- **Windows CLI:** `{win_home_str}\\cli\\locomo.cmd` atau `locomo.ps1`\n"
        "- Jangan menulis `cortex.json`, `changelog.md`, atau kredensial ke folder `docs/` Windows ini;\n"
        "  seluruh state proyek dikelola di WSL2 SSoT melalui Gateway API atau path UNC WSL2.\n"
        "- Untuk memindahkan file lama di `docs/` secara non-destruktif: jalankan `setup_os.py --archive-win-docs`.\n"
    )

    if not dry_run:
        win_cli_dst.mkdir(parents=True, exist_ok=True)
        for fname in win_cli_files:
            src = win_cli_src / fname
            if src.exists():
                shutil.copy2(src, win_cli_dst / fname)
        (win_mirror_home / "mirror-bridge.json").write_text(
            json.dumps(bridge_meta, indent=2) + "\n", encoding="utf-8"
        )
        (win_mirror_home / "README.md").write_text(readme_text, encoding="utf-8")

    return {
        "windows_mirror_home": str(win_mirror_home),
        "cli_synced": list(win_cli_files),
        "split_brain_docs_detected": split_brain_items,
        "archived_items": archived_items,
        "archived_docs_to": archived_docs_to,
    }


def detect_os_env(custom_home: str | None = None) -> dict:
    """Detect runtime OS (windows/wsl/linux/macos) and resolve LOCOMO_HOME."""
    sys_name = platform.system().lower()
    is_wsl = False
    if sys_name == "linux":
        if os.getenv("WSL_DISTRO_NAME"):
            is_wsl = True
        else:
            try:
                proc_ver = Path("/proc/version").read_text(encoding="utf-8", errors="ignore")
                if "microsoft" in proc_ver.lower():
                    is_wsl = True
            except OSError:
                pass
        os_family = "wsl" if is_wsl else "linux"
    elif sys_name == "windows":
        os_family = "windows"
    elif sys_name == "darwin":
        os_family = "macos"
    else:
        os_family = sys_name

    if custom_home:
        locomo_home = Path(custom_home).expanduser().resolve()
    elif os.getenv("LOCOMO_HOME"):
        locomo_home = Path(os.getenv("LOCOMO_HOME", "")).expanduser().resolve()
    else:
        locomo_home = (Path.home() / ".locomo.agent").resolve()

    return {
        "os_family": os_family,
        "is_wsl": is_wsl,
        "user_home": str(Path.home().resolve()),
        "locomo_home": locomo_home,
    }


def list_docker_containers() -> list[dict]:
    """Return all existing Docker containers with compose labels."""
    res = run_cmd(
        [
            "docker",
            "ps",
            "-a",
            "--format",
            '{{.Names}}|{{.State}}|{{.Image}}|{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}',
        ],
        check=False,
    )
    if res.returncode != 0:
        return []
    containers = []
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("|")
        while len(parts) < 5:
            parts.append("")
        containers.append(
            {
                "name": parts[0].strip(),
                "state": parts[1].strip(),
                "image": parts[2].strip(),
                "compose_project": parts[3].strip(),
                "compose_service": parts[4].strip(),
            }
        )
    return containers


def list_docker_volumes() -> set[str]:
    """Return set of existing Docker volume names."""
    res = run_cmd(["docker", "volume", "ls", "--format", "{{.Name}}"], check=False)
    if res.returncode != 0:
        return set()
    return {line.strip() for line in res.stdout.splitlines() if line.strip()}


def check_docker_ready() -> None:
    """Ensure Docker CLI, Compose v2, and Docker daemon are reachable."""
    try:
        run_cmd(["docker", "info"], check=True)
    except FileNotFoundError as exc:
        raise RuntimeError("Docker CLI tidak ditemukan. Install Docker Desktop / Docker Engine terlebih dahulu.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Docker daemon tidak aktif atau tidak dapat diakses: {exc.stderr.strip()}") from exc

    res = run_cmd(["docker", "compose", "version"], check=False)
    if res.returncode != 0:
        raise RuntimeError("Docker Compose v2 (`docker compose`) tidak tersedia.")


def detect_install_mode(
    locomo_home: Path,
    *,
    requested_mode: str = "auto",
    force: bool = False,
    check_docker: bool = True,
) -> dict:
    """Determine whether target environment requires NEW_INSTALL or UPDATE."""
    markers = [
        locomo_home / ".os_version",
        locomo_home / "drivers" / "docker-compose.yml",
        locomo_home / "drivers" / ".env",
        locomo_home / "id.json",
        locomo_home / "cortex",
        locomo_home / "docs",
    ]
    home_markers = [str(p.relative_to(locomo_home)) for p in markers if p.exists()]

    containers = list_docker_containers() if check_docker else []
    volumes = list_docker_volumes() if check_docker else set()

    matched_containers = [
        c["name"]
        for c in containers
        if c["name"] in LEGACY_CONTAINERS
        or c["name"] in MANAGED_CONTAINERS
        or c["compose_project"] == COMPOSE_PROJECT
    ]
    matched_volumes = sorted(v for v in REQUIRED_VOLUMES if v in volumes)

    existing_detected = bool(home_markers or matched_containers or matched_volumes)

    previous_version = None
    os_ver_file = locomo_home / ".os_version"
    if os_ver_file.exists():
        try:
            previous_version = json.loads(os_ver_file.read_text(encoding="utf-8")).get("os_version")
        except Exception:
            pass
    if not previous_version and (locomo_home / "cortex" / "cortex-core.json").exists():
        try:
            previous_version = json.loads(
                (locomo_home / "cortex" / "cortex-core.json").read_text(encoding="utf-8")
            ).get("version")
        except Exception:
            pass

    if requested_mode == "new":
        if existing_detected and not force:
            raise RuntimeError(
                f"Instalasi lama terdeteksi di {locomo_home} (markers={home_markers}, "
                f"containers={matched_containers}, volumes={matched_volumes}). "
                "Gunakan mode update atau tambahkan --force jika benar-benar yakin."
            )
        mode = "NEW_INSTALL"
    elif requested_mode == "update":
        mode = "UPDATE"
    else:
        mode = "UPDATE" if existing_detected else "NEW_INSTALL"

    return {
        "mode": mode,
        "previous_version": previous_version,
        "home_markers": home_markers,
        "matched_containers": matched_containers,
        "matched_volumes": matched_volumes,
    }


def _copy_tree_filtered(
    src_dir: Path,
    dst_dir: Path,
    *,
    exclude_dirs: set[str] | None = None,
    exclude_files: set[str] | None = None,
    prune_removed: bool = False,
) -> int:
    """Copy directory tree cleanly, optionally pruning removed code files."""
    exclude_dirs = exclude_dirs or set()
    exclude_files = exclude_files or set()
    copied = 0
    if not src_dir.exists():
        return 0
    dst_dir.mkdir(parents=True, exist_ok=True)

    expected_rel_files: set[Path] = set()
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in exclude_dirs]
        rel_root = Path(root).relative_to(src_dir)
        target_root = dst_dir / rel_root
        target_root.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if fname in exclude_files or fname.endswith((".pyc", ".pyo", ".bak", ".backup")):
                continue
            src_file = Path(root) / fname
            dst_file = target_root / fname
            expected_rel_files.add(rel_root / fname)
            shutil.copy2(src_file, dst_file)
            copied += 1

    if prune_removed and dst_dir.exists():
        for root, dirs, files in os.walk(dst_dir):
            dirs[:] = [d for d in dirs if d not in exclude_dirs]
            rel_root = Path(root).relative_to(dst_dir)
            for fname in files:
                if fname in exclude_files or fname.endswith((".pyc", ".pyo")):
                    continue
                rel_path = rel_root / fname
                if rel_path not in expected_rel_files:
                    (Path(root) / fname).unlink(missing_ok=True)
    return copied


def backup_existing_state(locomo_home: Path, dry_run: bool = False) -> Path | None:
    """Create a timestamped snapshot of critical configuration and cortex before UPDATE."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_dir = locomo_home / "backups" / f"pre-update-{ts}"
    targets = [
        ("drivers/.env", locomo_home / "drivers" / ".env"),
        ("drivers/docker-compose.yml", locomo_home / "drivers" / "docker-compose.yml"),
        ("drivers/docker-compose.dev.yml", locomo_home / "drivers" / "docker-compose.dev.yml"),
        ("cortex", locomo_home / "cortex"),
    ]
    if dry_run:
        return backup_dir

    backup_dir.mkdir(parents=True, exist_ok=True)
    for rel, src in targets:
        if not src.exists():
            continue
        dst = backup_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
    return backup_dir


def sync_source_files(
    repo_root: Path,
    locomo_home: Path,
    mode: str,
    *,
    dry_run: bool = False,
) -> dict:
    """Synchronize core OS files into LOCOMO_HOME without touching live tenant data or secrets."""
    if repo_root.resolve() == locomo_home.resolve():
        log("Source repository berada langsung di LOCOMO_HOME; sinkronisasi file dilewati.")
        return {"same_path": True, "files_copied": 0, "backup_dir": None}

    backup_dir = None
    if mode == "UPDATE":
        backup_dir = backup_existing_state(locomo_home, dry_run=dry_run)
        log(f"Backup pre-update disiapkan di: {backup_dir}")

    if dry_run:
        return {"same_path": False, "files_copied": 0, "backup_dir": str(backup_dir) if backup_dir else None}

    locomo_home.mkdir(parents=True, exist_ok=True)
    copied = 0

    # 1. Mirror drivers/api (prune obsolete source files so refactored code stays clean)
    copied += _copy_tree_filtered(
        repo_root / "drivers" / "api",
        locomo_home / "drivers" / "api",
        exclude_dirs=API_EXCLUDE_DIRS,
        exclude_files=API_EXCLUDE_FILES,
        prune_removed=True,
    )

    # 2. Core directories
    for rel_dir in CORE_SYNC_DIRS:
        copied += _copy_tree_filtered(
            repo_root / rel_dir,
            locomo_home / rel_dir,
            exclude_dirs=API_EXCLUDE_DIRS,
        )

    # 3. Core documentation subdirectories (never touch docs/<user_project>/!)
    for sub in CORE_DOC_SUBDIRS:
        copied += _copy_tree_filtered(repo_root / "docs" / sub, locomo_home / "docs" / sub)

    # 4. Core root & driver files
    for rel_file in CORE_ROOT_FILES + CORE_DRIVER_FILES + ("docs/ARCHITECTURE.md", "docs/MIGRATION.md"):
        src = repo_root / rel_file
        if src.exists():
            dst = locomo_home / rel_file
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1

    # 5. Starter files (copied on NEW_INSTALL or ONLY if missing on UPDATE)
    starter_files = (
        "id.json",
        "cortex/cortex-core.json",
        "cortex/decisions.jsonl",
        "cortex/conflicts.jsonl",
        "cortex/memory-index.json",
        "cortex/policies.json",
        "cortex/strategies.json",
        "docs/project-context.json",
        "docs/domain-knowledge.json",
        "docs/feature-map.json",
        "docs/developer-guide.json",
        "docs/tech-stack.json",
    )
    for rel_file in starter_files:
        src = repo_root / rel_file
        dst = locomo_home / rel_file
        if src.exists() and (mode == "NEW_INSTALL" or not dst.exists()):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1

    # Ensure standard runtime dirs exist cleanly
    for runtime_dir in ("docs", "cortex", "backups", "secrets", "scratch"):
        (locomo_home / runtime_dir).mkdir(parents=True, exist_ok=True)

    return {
        "same_path": False,
        "files_copied": copied,
        "backup_dir": str(backup_dir) if backup_dir else None,
    }


def parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse key=value pairs from an .env file, preserving simple values."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def inspect_existing_pg_env() -> dict[str, str]:
    """Inspect existing Postgres container env so UPDATE never loses DB credentials."""
    for cname in ("locomo-pgvector-db", "locomo-db", "db"):
        res = run_cmd(
            ["docker", "inspect", "--format", "{{json .Config.Env}}", cname],
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            continue
        try:
            env_list = json.loads(res.stdout.strip())
            parsed = {}
            for item in env_list or []:
                if "=" in item:
                    k, v = item.split("=", 1)
                    if k in {"POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"}:
                        parsed[k] = v
            if parsed.get("POSTGRES_PASSWORD"):
                return parsed
        except Exception:
            continue
    return {}


def prepare_env_file(
    locomo_home: Path,
    mode: str,
    *,
    dry_run: bool = False,
    check_docker: bool = True,
) -> dict[str, str]:
    """Create or normalize drivers/.env without overwriting user secrets."""
    env_path = locomo_home / "drivers" / ".env"
    existing = parse_env_file(env_path)

    adopted_from_container = False
    if not existing.get("POSTGRES_PASSWORD"):
        if mode == "UPDATE" and check_docker:
            container_env = inspect_existing_pg_env()
            if container_env.get("POSTGRES_PASSWORD"):
                existing.update(container_env)
                adopted_from_container = True
            elif "locomo_pg_data" in list_docker_volumes():
                # v11 compose hardcoded locomo/locomo_pass/locomo_memory
                existing.setdefault("POSTGRES_USER", "locomo")
                existing["POSTGRES_PASSWORD"] = "locomo_pass"
                existing.setdefault("POSTGRES_DB", "locomo_memory")
                adopted_from_container = True

    pg_user = existing.get("POSTGRES_USER") or "locomo"
    pg_pass = existing.get("POSTGRES_PASSWORD") or secrets.token_hex(20)
    pg_db = existing.get("POSTGRES_DB") or "locomo_memory"

    merged = {
        "POSTGRES_USER": pg_user,
        "POSTGRES_PASSWORD": pg_pass,
        "POSTGRES_DB": pg_db,
        "DATABASE_URL": f"postgresql://{pg_user}:{pg_pass}@pgvector-db:5432/{pg_db}",
        "OLLAMA_URL": existing.get("OLLAMA_URL") or "http://ollama-local:11434",
        "GEMINI_API_KEY": existing.get("GEMINI_API_KEY", ""),
        "GEMINI_MODEL": existing.get("GEMINI_MODEL") or "gemini-1.5-flash",
        "COGNITIVE_API_KEY": existing.get("COGNITIVE_API_KEY") or f"lcm_live_{secrets.token_urlsafe(32)}",
        "EMBEDDING_MODEL": "qwen3-embedding:0.6b",
        "EMBEDDING_DIM": "1024",
        "EMBEDDING_COLUMN": "embedding_v2",
        "LOCOMO_HOME_HOST": str(locomo_home),
    }
    # Keep any extra user-defined env keys intact
    for k, v in existing.items():
        if k not in merged:
            merged[k] = v

    if not dry_run:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# Managed by Locomo Agent OS setup_os.py (do not commit to git)",
            *(f"{k}={v}" for k, v in merged.items()),
            "",
        ]
        env_path.write_text("\n".join(lines), encoding="utf-8")
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
        if adopted_from_container:
            log("Kredensial PostgreSQL lama berhasil diadopsi ke drivers/.env.")
        elif not existing.get("POSTGRES_PASSWORD"):
            log("drivers/.env baru dibuat dengan password PostgreSQL acak yang aman.")

    return merged


def sync_containers(locomo_home: Path, *, dry_run: bool = False) -> dict:
    """Ensure external volumes exist, remove legacy/conflicting containers, and align compose stack."""
    compose_file = locomo_home / "drivers" / "docker-compose.yml"
    existing_volumes = list_docker_volumes()
    missing_volumes = [v for v in REQUIRED_VOLUMES if v not in existing_volumes]

    containers = list_docker_containers()
    to_remove = []
    for c in containers:
        if c["name"] in LEGACY_CONTAINERS:
            to_remove.append(c["name"])
        elif c["name"] in MANAGED_CONTAINERS and c["compose_project"] != COMPOSE_PROJECT:
            to_remove.append(c["name"])

    if dry_run:
        return {
            "missing_volumes_to_create": missing_volumes,
            "containers_to_remove": to_remove,
            "compose_file": str(compose_file),
        }

    for vol in missing_volumes:
        log(f"Membuat Docker volume persisten: {vol}")
        run_cmd(["docker", "volume", "create", vol], check=True)

    for cname in to_remove:
        log(f"Menghentikan & menghapus container lama/konflik (volume tetap aman): {cname}")
        run_cmd(["docker", "rm", "-f", cname], check=False)

    # Boot data tier first so DB migrations succeed before gateway startup
    log("Menjalankan pgvector-db & ollama-local...")
    run_cmd(
        [
            "docker",
            "compose",
            "-p",
            COMPOSE_PROJECT,
            "-f",
            str(compose_file),
            "up",
            "-d",
            "pgvector-db",
            "ollama-local",
        ],
        cwd=compose_file.parent,
        check=True,
        capture=False,
    )

    return {
        "missing_volumes_to_create": missing_volumes,
        "containers_to_remove": to_remove,
        "compose_file": str(compose_file),
    }


def wait_for_postgres(pg_user: str, pg_db: str, timeout_s: int = 90) -> None:
    """Wait until pgvector-db accepts real TCP queries (avoids Docker initdb socket race)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        res = run_cmd(
            [
                "docker",
                "exec",
                "locomo-pgvector-db",
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                pg_user,
                "-d",
                pg_db,
                "-tAc",
                "SELECT 1;",
            ],
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip() == "1":
            return
        time.sleep(2)
    raise RuntimeError("Timeout menunggu PostgreSQL (locomo-pgvector-db) siap.")


def run_idempotent_migrations(locomo_home: Path, env_map: dict[str, str]) -> list[str]:
    """Run ordered idempotent SQL & Python migrations against locomo-pgvector-db."""
    pg_user = env_map["POSTGRES_USER"]
    pg_db = env_map["POSTGRES_DB"]
    wait_for_postgres(pg_user, pg_db)

    # Ensure migration tracking table exists
    tracking_sql = """
    CREATE TABLE IF NOT EXISTS os_schema_migrations (
        migration_id VARCHAR(120) PRIMARY KEY,
        checksum     VARCHAR(64) NOT NULL,
        applied_at   TIMESTAMPTZ DEFAULT NOW()
    );
    """
    run_cmd(
        [
            "docker",
            "exec",
            "-i",
            "locomo-pgvector-db",
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            pg_user,
            "-d",
            pg_db,
        ],
        input_text=tracking_sql,
        check=True,
    )

    applied: list[str] = []
    for rel_sql in MIGRATION_SQL_FILES:
        sql_path = locomo_home / rel_sql
        if not sql_path.exists():
            warn(f"File migrasi tidak ditemukan, dilewati: {rel_sql}")
            continue
        sql_text = sql_path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(sql_text.encode("utf-8")).hexdigest()

        check_res = run_cmd(
            [
                "docker",
                "exec",
                "locomo-pgvector-db",
                "psql",
                "-tAc",
                f"SELECT checksum FROM os_schema_migrations WHERE migration_id = '{rel_sql}';",
                "-U",
                pg_user,
                "-d",
                pg_db,
            ],
            check=False,
        )
        if check_res.returncode == 0 and check_res.stdout.strip() == checksum:
            continue

        log(f"Menerapkan migrasi SQL: {rel_sql}")
        run_cmd(
            [
                "docker",
                "exec",
                "-i",
                "locomo-pgvector-db",
                "psql",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                pg_user,
                "-d",
                pg_db,
            ],
            input_text=sql_text,
            check=True,
        )
        record_sql = (
            "INSERT INTO os_schema_migrations (migration_id, checksum) "
            f"VALUES ('{rel_sql}', '{checksum}') "
            "ON CONFLICT (migration_id) DO UPDATE SET checksum = EXCLUDED.checksum, applied_at = NOW();"
        )
        run_cmd(
            [
                "docker",
                "exec",
                "-i",
                "locomo-pgvector-db",
                "psql",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                pg_user,
                "-d",
                pg_db,
            ],
            input_text=record_sql,
            check=True,
        )
        applied.append(rel_sql)

    return applied


GATEWAY_IMAGE_NAME = f"{COMPOSE_PROJECT}-gateway"


def compute_gateway_build_hash(locomo_home: Path) -> str:
    """Compute SHA-256 over Dockerfile and requirements.txt to detect when image rebuild is needed."""
    h = hashlib.sha256()
    for rel in ("drivers/api/Dockerfile", "drivers/api/requirements.txt"):
        fpath = locomo_home / rel
        h.update(rel.encode("utf-8"))
        if fpath.exists():
            h.update(fpath.read_bytes())
    return h.hexdigest()


def should_rebuild_gateway(
    locomo_home: Path,
    *,
    image_exists: bool,
    force_build: bool = False,
) -> tuple[bool, str]:
    """Return (needs_build, current_hash) so unchanged Docker images are never rebuilt unnecessarily."""
    current_hash = compute_gateway_build_hash(locomo_home)
    if force_build or not image_exists:
        return True, current_hash
    hash_file = locomo_home / "drivers" / ".build_hash"
    if not hash_file.exists():
        return True, current_hash
    saved_hash = hash_file.read_text(encoding="utf-8", errors="ignore").strip()
    return saved_hash != current_hash, current_hash


def start_gateway_and_python_migrations(locomo_home: Path, *, force_build: bool = False) -> None:
    """Start compose stack (rebuilding gateway image ONLY if Dockerfile/requirements changed) and run migrate.py."""
    compose_file = locomo_home / "drivers" / "docker-compose.yml"
    img_res = run_cmd(["docker", "image", "inspect", GATEWAY_IMAGE_NAME], check=False)
    image_exists = img_res.returncode == 0
    needs_build, current_hash = should_rebuild_gateway(
        locomo_home, image_exists=image_exists, force_build=force_build
    )

    up_cmd = [
        "docker",
        "compose",
        "-p",
        COMPOSE_PROJECT,
        "-f",
        str(compose_file),
        "up",
        "-d",
        "--remove-orphans",
    ]
    if needs_build:
        log("Dockerfile/requirements.txt berubah (atau image belum ada); membangun ulang image gateway...")
        up_cmd.insert(-1, "--build")
    else:
        log("Image gateway sudah mutakhir (Dockerfile & requirements.txt tidak berubah); rebuild dilewati.")

    run_cmd(up_cmd, cwd=compose_file.parent, check=True, capture=False)

    hash_file = locomo_home / "drivers" / ".build_hash"
    hash_file.write_text(current_hash + "\n", encoding="utf-8")

    run_cmd(
        ["docker", "exec", "locomo-gateway", "python3", "/app/migrate.py"],
        check=True,
    )


def normalize_cortex_payload(raw: dict) -> tuple[dict, bool]:
    """Upgrade cortex.json schema non-destructively to OS v12.5 while preserving user state."""
    changed = False
    state = dict(raw) if isinstance(raw, dict) else {}

    if str(state.get("version", "")) != OS_VERSION:
        state["version"] = OS_VERSION
        changed = True

    phase = str(state.get("current_phase", "TRIAGE")).upper()
    if phase not in VALID_PHASES:
        phase = "TRIAGE"
    if state.get("current_phase") != phase:
        state["current_phase"] = phase
        changed = True

    if "status" not in state or not state["status"]:
        state["status"] = "IDLE"
        changed = True
    if "active_tasks" not in state or not isinstance(state["active_tasks"], list):
        state["active_tasks"] = []
        changed = True
    if "tech_stack" not in state or not isinstance(state["tech_stack"], dict):
        state["tech_stack"] = {}
        changed = True
    if "last_updated" not in state or not state["last_updated"]:
        state["last_updated"] = datetime.now(timezone.utc).isoformat()
        changed = True

    return state, changed


def discover_project_cortex_files(locomo_home: Path) -> list[tuple[str, Path]]:
    """Find all user project cortex.json files under <LOCOMO_HOME>/docs/<project_code>/."""
    docs_dir = locomo_home / "docs"
    if not docs_dir.exists():
        return []
    found: list[tuple[str, Path]] = []
    for cortex_file in sorted(docs_dir.glob("*/cortex.json")):
        project_code = cortex_file.parent.name
        if project_code in SYSTEM_DOCS_DIRS:
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", project_code):
            continue
        found.append((project_code, cortex_file))
    return found


def upsert_cortex_states(locomo_home: Path, *, dry_run: bool = False, sync_db: bool = True) -> dict:
    """Normalize local cortex.json files and upsert os_projects + cortex_state in PostgreSQL."""
    projects = discover_project_cortex_files(locomo_home)
    normalized_records: list[dict] = []
    container_fallback_projects: list[str] = []

    for project_code, cortex_file in projects:
        try:
            raw = json.loads(cortex_file.read_text(encoding="utf-8"))
        except PermissionError:
            # Files written by root inside gateway container may have 0600 permissions on host
            container_fallback_projects.append(project_code)
            continue
        except Exception as exc:
            warn(f"Gagal membaca {cortex_file}: {exc}")
            continue
        normalized, changed = normalize_cortex_payload(raw)
        if changed and not dry_run:
            try:
                tmp_path = cortex_file.with_suffix(".json.tmp")
                tmp_path.write_text(json.dumps(normalized, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                os.replace(tmp_path, cortex_file)
            except PermissionError:
                # Directory is readable by host user but owned by container root
                container_fallback_projects.append(project_code)
                continue
        normalized_records.append(
            {
                "project_code": project_code,
                "changed_file": changed,
                "state": normalized,
            }
        )

    db_upserted = 0
    if sync_db and (normalized_records or container_fallback_projects) and not dry_run:
        upsert_script = """
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
import psycopg2
from psycopg2.extras import Json

payload = json.loads(sys.stdin.read())
records = payload["records"]
fallback_codes = payload["fallback_codes"]
os_version = payload["os_version"]
valid_phases = {"TRIAGE", "THINK", "SYNC", "ACT", "REFLECT"}

for pcode in fallback_codes:
    cpath = Path("/root/.locomo.agent/docs") / pcode / "cortex.json"
    if not cpath.exists():
        continue
    try:
        st = json.loads(cpath.read_text(encoding="utf-8"))
    except Exception:
        continue
    changed = False
    if str(st.get("version", "")) != os_version:
        st["version"] = os_version
        changed = True
    phase = str(st.get("current_phase", "TRIAGE")).upper()
    if phase not in valid_phases:
        phase = "TRIAGE"
    if st.get("current_phase") != phase:
        st["current_phase"] = phase
        changed = True
    if not st.get("status"):
        st["status"] = "IDLE"
        changed = True
    if not isinstance(st.get("active_tasks"), list):
        st["active_tasks"] = []
        changed = True
    if not isinstance(st.get("tech_stack"), dict):
        st["tech_stack"] = {}
        changed = True
    if not st.get("last_updated"):
        st["last_updated"] = datetime.now(timezone.utc).isoformat()
        changed = True
    if changed:
        tmp = cpath.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
        os.replace(tmp, cpath)
    records.append({"project_code": pcode, "changed_file": changed, "state": st})

conn = psycopg2.connect(os.environ["DATABASE_URL"])
cur = conn.cursor()
count = 0
try:
    for item in records:
        pcode = item["project_code"]
        st = item["state"]
        cur.execute(\"\"\"
            INSERT INTO os_projects (project_code, project_name, version, bootstrap_status)
            VALUES (%s, %s, %s, 'COMPLETED')
            ON CONFLICT (project_code) DO UPDATE SET
                version = EXCLUDED.version,
                updated_at = NOW();
        \"\"\", (pcode, pcode, str(st.get("version", os_version))))
        cur.execute(\"\"\"
            INSERT INTO cortex_state (
                project_code, version, current_phase, status,
                active_tasks, tech_stack, last_agent, last_agent_at, last_updated
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                COALESCE(%s::timestamptz, NOW()),
                COALESCE(%s::timestamptz, NOW())
            )
            ON CONFLICT (project_code) DO UPDATE SET
                version       = EXCLUDED.version,
                current_phase = EXCLUDED.current_phase,
                status        = EXCLUDED.status,
                active_tasks  = EXCLUDED.active_tasks,
                tech_stack    = COALESCE(EXCLUDED.tech_stack, cortex_state.tech_stack),
                last_agent    = COALESCE(EXCLUDED.last_agent, cortex_state.last_agent),
                last_agent_at = COALESCE(EXCLUDED.last_agent_at, cortex_state.last_agent_at),
                last_updated  = EXCLUDED.last_updated;
        \"\"\", (
            pcode,
            str(st.get("version", os_version)),
            str(st.get("current_phase", "TRIAGE")).upper(),
            str(st.get("status", "IDLE")).upper(),
            Json(st.get("active_tasks") or []),
            Json(st.get("tech_stack") or {}),
            st.get("last_agent"),
            st.get("last_agent_at"),
            st.get("last_updated"),
        ))
        count += 1
    conn.commit()
finally:
    cur.close()
    conn.close()
print(count)
"""
        res = run_cmd(
            ["docker", "exec", "-i", "locomo-gateway", "python3", "-c", upsert_script],
            input_text=json.dumps({
                "records": normalized_records,
                "fallback_codes": container_fallback_projects,
                "os_version": OS_VERSION,
            }),
            check=True,
        )
        try:
            db_upserted = int(res.stdout.strip().splitlines()[-1])
        except Exception:
            db_upserted = len(normalized_records)

    return {
        "discovered": len(projects),
        "normalized_files": sum(1 for r in normalized_records if r["changed_file"]),
        "container_fallback": container_fallback_projects,
        "db_upserted": db_upserted,
        "projects": [p[0] for p in projects],
    }


def ensure_ollama_embedding_model() -> None:
    """Ensure AD-015 canonical embedding model qwen3-embedding:0.6b is present in Ollama."""
    res = run_cmd(["docker", "exec", "locomo-ollama-local", "ollama", "list"], check=False)
    if res.returncode == 0 and "qwen3-embedding:0.6b" in res.stdout:
        log("Model embedding qwen3-embedding:0.6b sudah tersedia di locomo-ollama-local.")
        return
    log("Menarik model embedding lokal qwen3-embedding:0.6b (AD-015)...")
    run_cmd(
        ["docker", "exec", "locomo-ollama-local", "ollama", "pull", "qwen3-embedding:0.6b"],
        check=True,
        capture=False,
    )


def register_cli_path(locomo_home: Path, os_family: str, *, dry_run: bool = False) -> None:
    """Make `locomo` CLI executable and ensure <LOCOMO_HOME>/cli is on user PATH."""
    cli_dir = locomo_home / "cli"
    if dry_run:
        return

    if os_family == "windows":
        ps_cmd = (
            f'$cli = "{cli_dir}"; '
            '$cur = [Environment]::GetEnvironmentVariable("Path", "User"); '
            'if (-not $cur) { $cur = "" }; '
            'if (($cur -split ";") -notcontains $cli) { '
            '[Environment]::SetEnvironmentVariable("Path", ($cur.TrimEnd(";") + ";" + $cli).TrimStart(";"), "User") }'
        )
        run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], check=False)
        return

    for fname in ("locomo", "locomo.py"):
        fpath = cli_dir / fname
        if fpath.exists():
            try:
                os.chmod(fpath, 0o755)
            except OSError:
                pass

    export_line = f'export PATH="{cli_dir}:$PATH"'
    updated_rc = False
    for rc_name in (".bashrc", ".zshrc", ".profile"):
        rc_path = Path.home() / rc_name
        if rc_path.exists():
            content = rc_path.read_text(encoding="utf-8", errors="ignore")
            if str(cli_dir) not in content and "$HOME/.locomo.agent/cli" not in content:
                with open(rc_path, "a", encoding="utf-8") as f:
                    f.write(f"\n# Locomo Agent OS CLI\n{export_line}\n")
                log(f"PATH CLI ditambahkan ke {rc_path}")
            updated_rc = True
    if not updated_rc:
        rc_path = Path.home() / ".profile"
        rc_path.write_text(f"# Locomo Agent OS CLI\n{export_line}\n", encoding="utf-8")
        log(f"PATH CLI dibuat di {rc_path}")


def verify_gateway_health(timeout_s: int = 45) -> dict:
    """Verify gateway HTTP /health and /system/overview endpoints."""
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=3) as resp:
                if resp.status == 200:
                    health_data = json.loads(resp.read().decode("utf-8"))
                    return {"health": health_data}
        except Exception as exc:
            last_err = str(exc)
            time.sleep(2)
    raise RuntimeError(f"Gateway http://127.0.0.1:8000/health belum merespons: {last_err}")


def write_version_marker(repo_root: Path, locomo_home: Path, mode: str) -> None:
    """Record installed OS version and source git commit into LOCOMO_HOME/.os_version."""
    commit = "unknown"
    res = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, check=False)
    if res.returncode == 0 and res.stdout.strip():
        commit = res.stdout.strip()
    marker = {
        "os_version": OS_VERSION,
        "gateway_version": GATEWAY_VERSION,
        "last_mode": mode,
        "source_commit": commit,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    (locomo_home / ".os_version").write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Locomo Agent OS Cross-Platform Installer, Updater & Container Synchronizer"
    )
    parser.add_argument("--home", default=None, help="Override LOCOMO_HOME path")
    parser.add_argument(
        "--mode",
        choices=("auto", "new", "update"),
        default="auto",
        help="Install mode (default: auto-detect from home/docker state)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Inspect and print plan without making changes")
    parser.add_argument("--force", action="store_true", help="Allow --mode new even if existing markers exist")
    parser.add_argument("--force-build", action="store_true", help="Force Docker image rebuild even if Dockerfile/requirements unchanged")
    parser.add_argument("--skip-ollama-pull", action="store_true", help="Skip pulling qwen3-embedding:0.6b")
    parser.add_argument("--skip-docker", action="store_true", help="Only sync files/cortex without Docker steps")
    parser.add_argument("--skip-windows-mirror", action="store_true", help="Skip syncing Windows Mirror Bridge when running from WSL2")
    parser.add_argument("--archive-win-docs", action="store_true", help="Non-destructively archive legacy files under Windows mirror docs/ to eliminate split-brain")
    parser.add_argument("--force-standalone-windows", action="store_true", help="Install full standalone stack on Windows even when WSL2 is detected")
    return parser.parse_args(argv)


def _resolve_wsl_home_from_windows(wsl_distro: str) -> Path:
    """Resolve the actual WSL2 user's ~/.locomo.agent path (handles mismatched Windows vs WSL usernames)."""
    res = run_cmd(["wsl", "-d", wsl_distro, "--", "bash", "-lc", 'echo "$HOME"'], check=False)
    if res.returncode == 0 and res.stdout.strip():
        wsl_home_str = res.stdout.strip().splitlines()[-1].strip()
        if wsl_home_str.startswith("/"):
            return Path(wsl_home_str) / ".locomo.agent"
    return Path("/home") / Path.home().name / ".locomo.agent"


def install_host_watcher_service(
    repo_root: Path,
    locomo_home: Path,
    *,
    gateway_url: str = "http://127.0.0.1:8000",
    interval_seconds: int = 30,
    active_days: int = 7,
    dry_run: bool = False,
) -> dict:
    """Install/enable persistent systemd --user daemon for locomo_host_watcher.py.

    Zero plaintext secrets in the unit file or argv; the watcher reads
    COGNITIVE_API_KEY / LOCOMO_PRINCIPAL_TOKEN from env or ~/.locomo.agent/drivers/.env (0600).
    Gracefully skips on non-Linux or environments without systemd --user.
    """
    watcher_src = repo_root / "scripts" / "locomo_host_watcher.py"
    watcher_dst = locomo_home / "scripts" / "locomo_host_watcher.py"
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_path = unit_dir / "locomo-host-watcher.service"

    if not sys.platform.startswith("linux"):
        return {"status": "skipped", "reason": "non_linux_platform", "unit_path": str(unit_path)}

    if not watcher_src.exists() and not watcher_dst.exists():
        return {"status": "skipped", "reason": "watcher_script_missing", "unit_path": str(unit_path)}

    target_script = watcher_src if watcher_src.exists() else watcher_dst
    py_bin = sys.executable or "/usr/bin/python3"
    log_path = locomo_home / "host_watcher.log"

    unit_content = (
        "[Unit]\n"
        "Description=Locomo Agent OS Host-Side Hybrid Graphify Watcher\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"Environment=LOCOMO_ENV_FILE={locomo_home / 'drivers' / '.env'}\n"
        f"ExecStart={py_bin} -B {target_script} --gateway {gateway_url} --interval {interval_seconds} --active-days {active_days}\n"
        "Restart=always\n"
        "RestartSec=5\n"
        f"StandardOutput=append:{log_path}\n"
        f"StandardError=append:{log_path}\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )

    if dry_run:
        return {"status": "dry_run", "unit_path": str(unit_path), "script": str(target_script)}

    try:
        # Check systemd --user availability before touching unit files
        probe = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if probe.returncode != 0:
            return {"status": "skipped", "reason": "systemd_user_unavailable", "unit_path": str(unit_path)}
    except Exception as exc:
        return {"status": "skipped", "reason": f"systemd_probe_error:{exc}", "unit_path": str(unit_path)}

    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_path.write_text(unit_content, encoding="utf-8")
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=15)
    subprocess.run(["systemctl", "--user", "enable", "--now", "locomo-host-watcher.service"], check=True, timeout=15)
    return {"status": "enabled", "unit_path": str(unit_path), "script": str(target_script)}


def write_mcp_client_snippet(locomo_home: Path, *, dry_run: bool = False) -> Path:
    """Write a reusable Streamable HTTP MCP client config snippet for any AI harness."""
    snippet_path = locomo_home / "mcp-client-snippet.json"
    snippet = {
        "mcpServers": {
            "locomo": {
                "type": "http",
                "url": "http://127.0.0.1:8000/mcp?profile=core",
            }
        }
    }
    if not dry_run:
        snippet_path.parent.mkdir(parents=True, exist_ok=True)
        snippet_path.write_text(json.dumps(snippet, indent=2) + "\n", encoding="utf-8")
    return snippet_path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = Path(__file__).resolve().parent.parent
    env_info = detect_os_env(args.home)
    locomo_home: Path = env_info["locomo_home"]

    use_docker = not args.skip_docker
    host_info = detect_hosts(env_info["os_family"], check_docker=use_docker)
    topology = resolve_host_topology(host_info, force_standalone_windows=args.force_standalone_windows)

    log(
        f"Host Terdeteksi: {host_info['hosts_detected']} | "
        f"Topologi: {topology['topology']} | "
        f"SSoT: {topology['ssot_host']} | "
        f"Peran di sini: {topology['role_here']}"
    )
    log(f"LOCOMO_HOME: {locomo_home}")

    # When invoked on Windows host and WSL2 is present, enforce Windows as Mirror Bridge only
    if topology["role_here"] == "mirror_bridge":
        wsl_distro = host_info.get("wsl_distro") or "Ubuntu"
        wsl_locomo_home = _resolve_wsl_home_from_windows(wsl_distro)
        mirror_plan = sync_windows_mirror_bridge(
            repo_root,
            wsl_locomo_home,
            locomo_home,
            wsl_distro=wsl_distro,
            dry_run=args.dry_run,
            archive_win_docs=args.archive_win_docs,
        )
        if mirror_plan["archived_docs_to"]:
            log(f"Windows mirror docs/ diarsipkan ke: {mirror_plan['archived_docs_to']} ({mirror_plan['archived_items']})")
        if mirror_plan["split_brain_docs_detected"]:
            warn(
                f"Terdeteksi file/folder nyasar di Windows mirror docs/ (potensi split-brain dengan WSL2 SSoT): "
                f"{mirror_plan['split_brain_docs_detected']}"
            )
        if args.dry_run:
            print(json.dumps({
                "dry_run": True,
                "hosts": host_info,
                "topology": topology,
                "mirror_plan": mirror_plan,
            }, indent=2, default=str))
        else:
            register_cli_path(locomo_home, env_info["os_family"], dry_run=False)
            log("Windows Mirror Bridge selesai disinkronkan ke WSL2 SSoT (stack Docker tetap di WSL2).")
        return 0

    if use_docker:
        check_docker_ready()

    detection = detect_install_mode(
        locomo_home,
        requested_mode=args.mode,
        force=args.force,
        check_docker=use_docker,
    )
    mode = detection["mode"]
    log(
        f"Mode Terdeteksi: {mode} "
        f"(prev_version={detection['previous_version'] or 'none'}, "
        f"home_markers={len(detection['home_markers'])}, "
        f"containers={detection['matched_containers']}, "
        f"volumes={detection['matched_volumes']})"
    )

    should_sync_mirror = topology["sync_windows_mirror"] and not args.skip_windows_mirror
    win_mirror_path = Path(host_info["windows_mirror_home"]) if should_sync_mirror and host_info.get("windows_mirror_home") else None

    if args.dry_run:
        sync_res = sync_source_files(repo_root, locomo_home, mode, dry_run=True)
        env_map = prepare_env_file(locomo_home, mode, dry_run=True, check_docker=use_docker)
        container_plan = sync_containers(locomo_home, dry_run=True) if use_docker else {}
        cortex_plan = upsert_cortex_states(locomo_home, dry_run=True, sync_db=False)
        mirror_plan = (
            sync_windows_mirror_bridge(
                repo_root,
                locomo_home,
                win_mirror_path,
                wsl_distro=host_info.get("wsl_distro") or "Ubuntu",
                dry_run=True,
                archive_win_docs=args.archive_win_docs,
            )
            if win_mirror_path
            else None
        )
        summary = {
            "dry_run": True,
            "os": env_info["os_family"],
            "hosts": host_info,
            "topology": topology,
            "locomo_home": str(locomo_home),
            "mode": mode,
            "detection": detection,
            "sync_plan": sync_res,
            "db_user": env_map["POSTGRES_USER"],
            "db_name": env_map["POSTGRES_DB"],
            "container_plan": container_plan,
            "cortex_plan": cortex_plan,
            "windows_mirror_plan": mirror_plan,
        }
        print(json.dumps(summary, indent=2, default=str))
        return 0

    sync_res = sync_source_files(repo_root, locomo_home, mode, dry_run=False)
    env_map = prepare_env_file(locomo_home, mode, dry_run=False, check_docker=use_docker)

    if use_docker:
        sync_containers(locomo_home, dry_run=False)
        applied_sql = run_idempotent_migrations(locomo_home, env_map)
        log(f"Migrasi SQL diterapkan: {len(applied_sql)} file baru/diperbarui.")
        start_gateway_and_python_migrations(locomo_home, force_build=args.force_build)
        cortex_res = upsert_cortex_states(locomo_home, dry_run=False, sync_db=True)
        log(
            f"Cortex Upsert selesai: discovered={cortex_res['discovered']}, "
            f"normalized={cortex_res['normalized_files']}, db_upserted={cortex_res['db_upserted']}"
        )
        if not args.skip_ollama_pull:
            ensure_ollama_embedding_model()
        health = verify_gateway_health()
        log(f"Gateway Health OK: {json.dumps(health['health'])}")
    else:
        cortex_res = upsert_cortex_states(locomo_home, dry_run=False, sync_db=False)

    if win_mirror_path:
        mirror_res = sync_windows_mirror_bridge(
            repo_root,
            locomo_home,
            win_mirror_path,
            wsl_distro=host_info.get("wsl_distro") or "Ubuntu",
            dry_run=False,
            archive_win_docs=args.archive_win_docs,
        )
        log(f"Windows Mirror Bridge disinkronkan: {mirror_res['windows_mirror_home']}")
        if mirror_res["archived_docs_to"]:
            log(f"Windows mirror docs/ diarsipkan ke: {mirror_res['archived_docs_to']} ({mirror_res['archived_items']})")
        if mirror_res["split_brain_docs_detected"]:
            warn(
                f"Split-brain terdeteksi di Windows mirror docs/ (tidak dihapus otomatis): "
                f"{mirror_res['split_brain_docs_detected']}"
            )

    register_cli_path(locomo_home, env_info["os_family"], dry_run=False)
    mcp_snippet = write_mcp_client_snippet(locomo_home, dry_run=False)
    log(f"MCP client snippet ditulis: {mcp_snippet}")
    watcher_res = install_host_watcher_service(repo_root, locomo_home, dry_run=False)
    log(f"Host Graphify Watcher service: {watcher_res['status']} ({watcher_res.get('unit_path')})")
    write_version_marker(repo_root, locomo_home, mode)
    log(f"{mode} Locomo Agent OS v{GATEWAY_VERSION} SELESAI. Copied={sync_res['files_copied']} files.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[locomo-setup][ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
