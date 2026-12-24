#!/bin/bash
# Locomo Agent OS - v11 Master Updater
# Type: UPDATE (Incremental patches and fixes)

echo "=== Locomo Agent OS v11 - Updater ==="

TARGET_DIR="$HOME/.locomo.agent"
if [ ! -d "$TARGET_DIR" ]; then
    echo "Error: .locomo.agent not found. Use install.sh first."
    exit 1
fi

echo "[*] Syncing patches to $TARGET_DIR..."
# Update scripts, API, skills, but DO NOT touch /docs, /cortex, or /brain where live memory lives
rsync -av --exclude='docs/' --exclude='cortex/' --exclude='brain/' --exclude='scratch/' --exclude='.git/' --exclude='__pycache__/' "$(dirname "$0")/" "$TARGET_DIR/"

echo "[*] Restarting Cognitive Gateway..."
cd "$TARGET_DIR/drivers"
docker compose -p locomo-agent-gateway restart semantic-api

echo "=== Update Complete! ==="
