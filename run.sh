#!/bin/bash
###############################################################################
#  ATS ATLAS BOT — Quick Run (macOS / Linux)
#  Double-click or run: bash run.sh
###############################################################################

# Resolve project root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo "╔══════════════════════════════════════════════════════════════════╗"
echo "║              🤖  ATS ATLAS BOT — STARTING  🤖                 ║"
echo "╚══════════════════════════════════════════════════════════════════╝"
echo ""

# Quick sanity checks
if [ ! -d "venv" ]; then
    echo "  ❌  Virtual environment not found!"
    echo "     ➡  Run install.sh first:  bash install.sh"
    exit 1
fi

if [ ! -f ".env" ]; then
    echo "  ❌  .env configuration file not found!"
    echo "     ➡  Run install.sh first:  bash install.sh"
    exit 1
fi

# Ensure local directories exist
mkdir -p chat_cache Agents

echo "  📍  Project  : $SCRIPT_DIR"
echo "  🌐  Server   : http://0.0.0.0:8000"
echo "  📱  Telegram  : Open your bot and type /start"
echo "  🛑  Stop      : Press Ctrl+C"
echo ""

# Launch
exec ./venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
