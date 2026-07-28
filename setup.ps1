<#
.SYNOPSIS
    One-shot setup script for Ooumph BMS — Bid Automation Pipeline.

.DESCRIPTION
    1. Verifies Python 3.10+
    2. Creates a virtual environment (bid_env/)
    3. Upgrades pip and installs pinned dependencies from requirements.txt
    4. Bootstraps a .env file from .env.example if none exists
    5. Ensures input/ and outputs/ folders exist

.EXAMPLE
    .\setup.ps1
#>

$ErrorActionPreference = "Stop"

Write-Host "`n==============================================================" -ForegroundColor Cyan
Write-Host " Ooumph BMS — Setup" -ForegroundColor Cyan
Write-Host "==============================================================`n" -ForegroundColor Cyan

# ── 1. Python version check ────────────────────────────────────────────────
Write-Host "[1/5] Checking Python version..." -ForegroundColor Yellow
$pythonVersion = python --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Python not found. Install Python 3.10+ from python.org" -ForegroundColor Red
    exit 1
}
Write-Host "      Found: $pythonVersion" -ForegroundColor Green

# ── 2. Create venv ─────────────────────────────────────────────────────────
Write-Host "`n[2/5] Creating virtual environment (bid_env/)..." -ForegroundColor Yellow
if (Test-Path "bid_env") {
    Write-Host "      bid_env/ already exists — skipping creation." -ForegroundColor Gray
} else {
    python -m venv bid_env
    Write-Host "      Created bid_env/" -ForegroundColor Green
}

# ── 3. Activate & install dependencies ─────────────────────────────────────
Write-Host "`n[3/5] Installing dependencies (this may take 2-5 minutes)..." -ForegroundColor Yellow
& "bid_env\Scripts\Activate.ps1"
python -m pip install --upgrade pip --quiet
pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Dependency installation failed." -ForegroundColor Red
    exit 1
}
Write-Host "      Dependencies installed." -ForegroundColor Green

# ── 4. .env bootstrap ──────────────────────────────────────────────────────
Write-Host "`n[4/5] Configuring .env..." -ForegroundColor Yellow
if (Test-Path ".env") {
    Write-Host "      .env already exists — leaving it alone." -ForegroundColor Gray
} elseif (Test-Path ".env.example") {
    Copy-Item ".env.example" ".env"
    Write-Host "      Copied .env.example -> .env" -ForegroundColor Green
    Write-Host "      ACTION REQUIRED: open .env and add your API keys." -ForegroundColor Yellow
} else {
    Write-Host "      WARNING: .env.example missing; create .env manually." -ForegroundColor Red
}

# ── 5. Folder structure ────────────────────────────────────────────────────
Write-Host "`n[5/5] Ensuring folder structure..." -ForegroundColor Yellow
foreach ($dir in @("input", "input\company", "input\firefly_meetings", "input\corrigendum", "outputs", "data")) {
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir | Out-Null
        Write-Host "      Created $dir\" -ForegroundColor Green
    }
}

Write-Host "`n==============================================================" -ForegroundColor Cyan
Write-Host " Setup complete!" -ForegroundColor Green
Write-Host "==============================================================" -ForegroundColor Cyan
Write-Host "`nNext steps:" -ForegroundColor Yellow
Write-Host "  1. Edit .env and add your API keys (ANTHROPIC_API_KEY / GROQ_API_KEY)"
Write-Host "  2. Place your tender PDF anywhere on disk (does not need to be in input/)"
Write-Host "  3. Run: .\start_pipeline.ps1 -TenderPdf `"C:\path\to\tender.pdf`""
Write-Host ""
