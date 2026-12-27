#!/usr/bin/env bash
# Locomo Agent OS v12.5 -- Cross-Platform Installer & Updater Launcher (Linux / WSL / macOS)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
    echo "[locomo-setup][ERROR] python3 tidak ditemukan. Pasang Python 3.8+ terlebih dahulu." >&2
    exit 1
fi

exec python3 "$SCRIPT_DIR/scripts/setup_os.py" "$@"
