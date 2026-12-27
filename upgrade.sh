#!/usr/bin/env bash
# Locomo Agent OS v12.5 -- Upgrader Wrapper (delegates to scripts/setup_os.py)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/scripts/setup_os.py" --mode update "$@"
