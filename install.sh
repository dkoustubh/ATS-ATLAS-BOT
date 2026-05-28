#!/bin/bash
###############################################################################
#  ATS ATLAS BOT — One-Click Installer (macOS / Linux)
#  Double-click this file (or run: bash install.sh) to set up everything.
###############################################################################
set -e

# ── Resolve project root (directory where this script lives) ─────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
echo ""
echo "╔══════════════════════════════════════════════════════════════════╗"
echo "║           🚀  ATS ATLAS BOT — INSTALLER  🚀                   ║"
echo "╠══════════════════════════════════════════════════════════════════╣"
echo "║  Project Root : $SCRIPT_DIR"
echo "╚══════════════════════════════════════════════════════════════════╝"
echo ""

PASS=0
FAIL=0
WARN=0

pass()  { PASS=$((PASS + 1)); echo "  ✅  $1"; }
fail()  { FAIL=$((FAIL + 1)); echo "  ❌  $1"; }
warn()  { WARN=$((WARN + 1)); echo "  ⚠️   $1"; }

# ═══════════════════════════════════════════════════════════════════════
# 1. CHECK PYTHON 3
# ═══════════════════════════════════════════════════════════════════════
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [1/7]  Checking Python 3 ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

PYTHON_CMD=""
if command -v python3 &>/dev/null; then
    PYTHON_CMD="python3"
elif command -v python &>/dev/null; then
    PY_VER=$(python --version 2>&1)
    if echo "$PY_VER" | grep -q "Python 3"; then
        PYTHON_CMD="python"
    fi
fi

if [ -z "$PYTHON_CMD" ]; then
    fail "Python 3 is NOT installed."
    echo "       ➡  Install Python 3.10+ from https://www.python.org/downloads/"
    echo "       ➡  On macOS:  brew install python3"
    echo "       ➡  On Ubuntu: sudo apt install python3 python3-venv python3-pip"
    echo ""
    echo "  Installer cannot continue without Python 3. Exiting."
    exit 1
fi

PY_VER=$($PYTHON_CMD --version 2>&1)
pass "Python found: $PY_VER ($PYTHON_CMD)"

# ═══════════════════════════════════════════════════════════════════════
# 2. CREATE / ACTIVATE VIRTUAL ENVIRONMENT
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [2/7]  Setting up Virtual Environment ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

if command -v uv &>/dev/null; then
    echo "  uv package manager found. Using uv sync ..."
    uv sync
    pass "Virtual environment created at ./.venv (via uv)"
else
    echo "  Installing uv (Astral) package manager ..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    echo "  Installing project dependencies via uv sync ..."
    uv sync
    pass "Virtual environment created at ./.venv (via uv)"
fi

# ═══════════════════════════════════════════════════════════════════════
# 3. INSTALL PYTHON DEPENDENCIES (handled by uv sync above)
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [3/7]  Python Dependencies ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

pass "All Python packages installed via uv sync (pyproject.toml)"

# ═══════════════════════════════════════════════════════════════════════
# 4. CHECK .env FILE
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [4/7]  Checking Configuration (.env) ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

if [ -f ".env" ]; then
    pass ".env file found"
    # Validate critical keys
    for KEY in DATABASE_URL TELEGRAM_BOT_TOKEN NAS_USERNAME NAS_PASSWORD; do
        if grep -q "^${KEY}=" .env 2>/dev/null; then
            pass "  $KEY is configured"
        else
            warn "  $KEY is MISSING from .env — please add it!"
        fi
    done
else
    fail ".env file is MISSING!"
    echo "       ➡  Copy .env.example to .env and fill in your credentials."
    echo "       ➡  Required: DATABASE_URL, TELEGRAM_BOT_TOKEN, NAS_USERNAME, NAS_PASSWORD"
    cat > .env.example <<'ENVEOF'
# PostgreSQL Connection (remote workstation)
DATABASE_URL=postgresql://ats:1234@192.168.11.165:5432/atlas_rfq

# Telegram Bot configuration
TELEGRAM_BOT_TOKEN=YOUR_BOT_TOKEN_HERE

# Ollama API Configuration (GPU workstation)
OLLAMA_LAN_URL=http://192.168.11.165:11434
OLLAMA_WAN_URL=https://ollama.koustubhdeodhar.in

# Synology NAS Credentials
NAS_USERNAME=atlas
NAS_PASSWORD=YOUR_NAS_PASSWORD
NAS_LAN_URL=https://192.168.11.153:5001
NAS_WAN_URL=https://office.koustubhdeodhar.in
ENVEOF
    echo "       ➡  .env.example has been generated for you."
fi

# ═══════════════════════════════════════════════════════════════════════
# 5. CHECK DATABASE (PostgreSQL) CONNECTIVITY
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [5/7]  Checking PostgreSQL Database Connection ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

DB_URL=$(grep "^DATABASE_URL=" .env 2>/dev/null | cut -d'=' -f2-)
if [ -n "$DB_URL" ]; then
    UV_RUN="uv run"
DB_CHECK=$($UV_RUN python -c "
import asyncio, asyncpg, sys
async def check():
    try:
        conn = await asyncpg.connect('$DB_URL', timeout=5)
        ver = await conn.fetchval('SELECT version()')
        tables = await conn.fetch(\"SELECT tablename FROM pg_tables WHERE schemaname='public'\")
        print(f'OK|{ver[:60]}|{len(tables)} tables')
        await conn.close()
    except Exception as e:
        print(f'FAIL|{e}')
asyncio.run(check())
" 2>&1)

    STATUS=$(echo "$DB_CHECK" | cut -d'|' -f1)
    if [ "$STATUS" = "OK" ]; then
        DB_VER=$(echo "$DB_CHECK" | cut -d'|' -f2)
        DB_TABLES=$(echo "$DB_CHECK" | cut -d'|' -f3)
        pass "Database connected: $DB_VER"
        pass "  Schema status: $DB_TABLES"
    else
        ERR=$(echo "$DB_CHECK" | cut -d'|' -f2)
        fail "Database connection FAILED: $ERR"
        echo "       ➡  Ensure PostgreSQL is running on the workstation"
        echo "       ➡  Check DATABASE_URL in .env"
    fi
else
    warn "DATABASE_URL not found in .env — skipping DB check"
fi

# ═══════════════════════════════════════════════════════════════════════
# 6. CHECK NAS (Synology FileStation) CONNECTIVITY
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [6/7]  Checking NAS (Synology) Connection ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

NAS_SCRIPT=$(mktemp /tmp/atlas_nas_check.XXXXXX.py)
cat > "$NAS_SCRIPT" << 'PYEOF'
import httpx, sys, warnings
warnings.filterwarnings("ignore")
nas_urls = []
with open(".env") as f:
    for line in f:
        for key in ["NAS_LAN_URL", "NAS_WAN_URL"]:
            if line.startswith(key + "="):
                nas_urls.append((key, line.strip().split("=", 1)[1]))
if not nas_urls:
    print("SKIP|No NAS URLs in .env")
    sys.exit(0)
for name, url in nas_urls:
    try:
        check_url = url + "/webapi/query.cgi?api=SYNO.API.Info&version=1&method=query"
        r = httpx.get(check_url, verify=False, timeout=5)
        if r.status_code == 200 and r.json().get("success"):
            print(f"OK|{name} = {url}")
            sys.exit(0)
    except:
        pass
print("FAIL|Could not reach NAS")
PYEOF

NAS_CHECK=$(./venv/bin/python "$NAS_SCRIPT" 2>/dev/null)
rm -f "$NAS_SCRIPT"

NAS_STATUS=$(echo "$NAS_CHECK" | head -1 | cut -d'|' -f1)
NAS_MSG=$(echo "$NAS_CHECK" | head -1 | cut -d'|' -f2)
if [ "$NAS_STATUS" = "OK" ]; then
    pass "NAS reachable: $NAS_MSG"
elif [ "$NAS_STATUS" = "SKIP" ]; then
    warn "NAS check skipped: $NAS_MSG"
else
    warn "NAS unreachable (bot will retry at runtime)"
    echo "       ➡  Ensure Synology NAS is powered on and on the network"
fi

# ═══════════════════════════════════════════════════════════════════════
# 7. CHECK GPU WORKSTATION (Ollama) CONNECTIVITY
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " [7/7]  Checking GPU Workstation (Ollama AI) ..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

GPU_SCRIPT=$(mktemp /tmp/atlas_gpu_check.XXXXXX.py)
cat > "$GPU_SCRIPT" << 'PYEOF'
import httpx, sys
ollama_urls = []
with open(".env") as f:
    for line in f:
        for key in ["OLLAMA_LAN_URL", "OLLAMA_WAN_URL"]:
            if line.startswith(key + "="):
                ollama_urls.append((key, line.strip().split("=", 1)[1]))
if not ollama_urls:
    print("SKIP|No Ollama URLs in .env")
    sys.exit(0)
for name, url in ollama_urls:
    try:
        r = httpx.get(url + "/api/tags", timeout=5)
        if r.status_code == 200:
            models = [m["name"] for m in r.json().get("models", [])]
            model_list = ", ".join(models[:5]) if models else "(none loaded)"
            print(f"OK|{name} = {url}|Models: {model_list}")
            sys.exit(0)
    except:
        pass
print("FAIL|Could not reach Ollama")
PYEOF

GPU_CHECK=$(./venv/bin/python "$GPU_SCRIPT" 2>/dev/null)
rm -f "$GPU_SCRIPT"

GPU_STATUS=$(echo "$GPU_CHECK" | head -1 | cut -d'|' -f1)
if [ "$GPU_STATUS" = "OK" ]; then
    GPU_URL=$(echo "$GPU_CHECK" | head -1 | cut -d'|' -f2)
    GPU_MODELS=$(echo "$GPU_CHECK" | head -1 | cut -d'|' -f3)
    pass "Ollama AI reachable: $GPU_URL"
    pass "  $GPU_MODELS"
elif [ "$GPU_STATUS" = "SKIP" ]; then
    warn "Ollama check skipped: $(echo "$GPU_CHECK" | head -1 | cut -d'|' -f2)"
else
    warn "Ollama AI unreachable (bot will retry at runtime)"
    echo "       ➡  Ensure the GPU workstation is on and Ollama is running"
fi

# ═══════════════════════════════════════════════════════════════════════
#  SUMMARY
# ═══════════════════════════════════════════════════════════════════════
echo ""
echo "╔══════════════════════════════════════════════════════════════════╗"
echo "║                   INSTALLATION SUMMARY                         ║"
echo "╠══════════════════════════════════════════════════════════════════╣"
echo "║  ✅ Passed : $PASS                                              "
echo "║  ⚠️  Warnings: $WARN                                            "
echo "║  ❌ Failed : $FAIL                                              "
echo "╚══════════════════════════════════════════════════════════════════╝"

if [ "$FAIL" -gt 0 ]; then
    echo ""
    echo "  ⚠️  Some checks FAILED. Fix the issues above before running."
    echo "  Once fixed, run:  bash run.sh"
    echo ""
    exit 1
fi

echo ""
echo "  🎉  All checks passed! Starting ATS ATLAS BOT ..."
echo ""

# ── Create local directories ────────────────────────────────────────────
mkdir -p chat_cache Agents

# ── Launch the server ────────────────────────────────────────────────────
echo "  🤖  Starting Uvicorn server on http://0.0.0.0:8000 ..."
echo "  📱  Open your Telegram bot and type /start to begin!"
echo "  🛑  Press Ctrl+C to stop the server."
echo ""
./venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
