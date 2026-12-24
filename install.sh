#!/bin/bash
# Locomo Agent OS - v11 Master Installer
# Type: INSTALL (Fresh Installation)

echo "=== Locomo Agent OS v11 - Installation ==="

# 1. Target Directory Setup
TARGET_DIR="$HOME/.locomo.agent"
if [ -d "$TARGET_DIR" ]; then
    echo "Warning: .locomo.agent directory already exists. Use update.sh instead."
    exit 1
fi

echo "[*] Copying core OS files to $TARGET_DIR..."
cp -r "$(dirname "$0")" "$TARGET_DIR"

# 2. Setup CLI alias in bashrc/zshrc
CLI_PATH="$TARGET_DIR/cli"
echo "[*] Setting up CLI tool 'locomo'..."
chmod +x "$CLI_PATH/locomo.py"
chmod +x "$CLI_PATH/locomo"

if ! grep -q 'export PATH="$HOME/.locomo.agent/cli:$PATH"' ~/.bashrc; then
    echo 'export PATH="$HOME/.locomo.agent/cli:$PATH"' >> ~/.bashrc
    echo "[*] CLI added to ~/.bashrc"
fi

# 3. Docker Environment & Gateway
echo "[*] Booting Cognitive Gateway (locomo-agent-gateway)..."
cd "$TARGET_DIR/drivers"
docker compose -p locomo-agent-gateway down 2>/dev/null
docker compose -p locomo-agent-gateway up -d --build

# 4. Await DB & Apply Schema
echo "[*] Waiting for PostgreSQL Vector Database..."
sleep 5
docker compose -p locomo-agent-gateway exec -T db psql -U locomo -d locomo -f /docker-entrypoint-initdb.d/init-db.sql

echo "=== Installation Complete! ==="
echo "Please reload your shell or run: source ~/.bashrc"
echo "You can now use 'locomo' command globally."
