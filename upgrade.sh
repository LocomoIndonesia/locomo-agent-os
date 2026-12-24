#!/bin/bash
# Locomo Agent OS - v11 Master Upgrader
# Type: UPGRADE (New features, schema changes, full capability expansion)

echo "=== Locomo Agent OS v11 - Upgrader ==="

TARGET_DIR="$HOME/.locomo.agent"
if [ ! -d "$TARGET_DIR" ]; then
    echo "Error: .locomo.agent not found. Use install.sh first."
    exit 1
fi

echo "[*] Syncing major features to $TARGET_DIR..."
# Upgrade pulls everything except live runtime data
rsync -av --exclude='docs/' --exclude='cortex/' --exclude='brain/' --exclude='scratch/' --exclude='.git/' --exclude='__pycache__/' "$(dirname "$0")/" "$TARGET_DIR/"

echo "[*] Upgrading Cognitive Gateway Stack..."
cd "$TARGET_DIR/drivers"
docker compose -p locomo-agent-gateway pull
docker compose -p locomo-agent-gateway up -d --build

echo "[*] Applying major schema migrations (e.g., pgvector adjustments)..."
sleep 5
docker compose -p locomo-agent-gateway exec -T db psql -U locomo -d locomo -f /docker-entrypoint-initdb.d/init-db.sql
# Run any custom migration scripts if needed
if [ -f "migrate_embedding_v11.py" ]; then
    echo "[*] Running Vector v11 Embedding Migration..."
    docker compose -p locomo-agent-gateway exec -T semantic-api python3 migrate_embedding_v11.py
fi

echo "=== Upgrade Complete! ==="
