#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
#  Ooumph BMS — Setup Script (Linux / macOS / WSL / Git Bash)
#
#  Creates venv, installs pinned deps, bootstraps .env, ensures folders.
#
#  Usage: ./setup.sh
# ─────────────────────────────────────────────────────────────────────────────
set -e

echo ""
echo "=============================================================="
echo " Ooumph BMS — Setup"
echo "=============================================================="
echo ""

# ── 1. Python version check ────────────────────────────────────────────────
echo "[1/5] Checking Python version..."
if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 not found. Install Python 3.10+ first."
    exit 1
fi
PYVER=$(python3 --version)
echo "      Found: $PYVER"

# ── 2. Create venv ─────────────────────────────────────────────────────────
echo ""
echo "[2/5] Creating virtual environment (bid_env/)..."
if [ -d "bid_env" ]; then
    echo "      bid_env/ already exists — skipping creation."
else
    python3 -m venv bid_env
    echo "      Created bid_env/"
fi

# ── 3. Install dependencies ────────────────────────────────────────────────
echo ""
echo "[3/5] Installing dependencies (this may take 2-5 minutes)..."
# shellcheck disable=SC1091
source bid_env/bin/activate
python -m pip install --upgrade pip --quiet
pip install -r requirements.txt
echo "      Dependencies installed."

# ── 4. .env bootstrap ──────────────────────────────────────────────────────
echo ""
echo "[4/5] Configuring .env..."
if [ -f ".env" ]; then
    echo "      .env already exists — leaving it alone."
elif [ -f ".env.example" ]; then
    cp .env.example .env
    echo "      Copied .env.example -> .env"
    echo "      ACTION REQUIRED: open .env and add your API keys."
else
    echo "      WARNING: .env.example missing; create .env manually."
fi

# ── 5. Folder structure ────────────────────────────────────────────────────
echo ""
echo "[5/5] Ensuring folder structure..."
for dir in input input/company input/firefly_meetings input/corrigendum outputs data; do
    if [ ! -d "$dir" ]; then
        mkdir -p "$dir"
        echo "      Created $dir/"
    fi
done

echo ""
echo "=============================================================="
echo " Setup complete!"
echo "=============================================================="
echo ""
echo "Next steps:"
echo "  1. Edit .env and add your API keys (ANTHROPIC_API_KEY / GROQ_API_KEY)"
echo "  2. Place your tender PDF anywhere on disk"
echo "  3. Run: python run_pipeline.py --tender-pdf /path/to/tender.pdf"
echo ""
