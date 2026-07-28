<#
.SYNOPSIS
    Ooumph BMS — End-to-End Bid Automation Pipeline (Stages 1-13)

.DESCRIPTION
    Runs the full 13-stage bid automation pipeline. All input files are
    passed as path parameters — nothing is hardcoded. You decide where on
    disk your tender, company profile, transcript, and corrigendum live.

    During the run, the pipeline will interactively ask for the meeting
    transcript (Stage 3) and corrigendum (Stage 5) if you did not pass
    them upfront.

.PARAMETER TenderPdf
    Path to the tender RFP/RFQ PDF. Required for a new tender.

.PARAMETER CompanyProfile
    Path to the company profile .txt file. Optional.

.PARAMETER Transcript
    Path to the pre-bid meeting transcript (.txt). Optional — the pipeline
    will ask for it at Stage 3 if missing.

.PARAMETER Corrigendum
    Path to the corrigendum / amendment file (.txt or .pdf). Optional —
    the pipeline will ask at Stage 5; press Enter to skip Stage 5.

.PARAMETER TenderId
    Existing tender ID — use this to resume a previously started tender.

.PARAMETER ResumeFrom
    Stage number (1-13) to resume from. Default: 1.

.PARAMETER SkipHitl
    Auto-approve all human-in-the-loop gates (testing only).

.EXAMPLE
    # Minimal invocation — pass only the tender PDF.
    .\start_pipeline.ps1 -TenderPdf "C:\tenders\rfp.pdf"

.EXAMPLE
    # Full invocation — all inputs upfront.
    .\start_pipeline.ps1 `
      -TenderPdf      "C:\tenders\rfp.pdf" `
      -CompanyProfile "C:\mydata\profile.txt" `
      -Transcript     "C:\meetings\pre_bid.txt" `
      -Corrigendum    "C:\tenders\corrig.txt"

.EXAMPLE
    # Resume an earlier tender from Stage 6.
    .\start_pipeline.ps1 -TenderId abc12345 -ResumeFrom 6
#>

param(
    [string]$TenderPdf       = "",
    [string]$CompanyProfile  = "",
    [string]$Transcript      = "",
    [string]$Corrigendum     = "",
    [string]$TenderId        = "",
    [int]   $ResumeFrom      = 1,
    [switch]$SkipHitl
)

# ── Build arg list for the Python CLI ───────────────────────────────────────
$Args = @()

if ($TenderPdf)      { $Args += @("--tender-pdf",      $TenderPdf) }
if ($CompanyProfile) { $Args += @("--company-profile", $CompanyProfile) }
if ($Transcript)     { $Args += @("--transcript",      $Transcript) }
if ($Corrigendum)    { $Args += @("--corrigendum",     $Corrigendum) }
if ($TenderId)       { $Args += @("--tender-id",       $TenderId) }
if ($ResumeFrom -gt 1) { $Args += @("--resume-from",   $ResumeFrom) }
if ($SkipHitl)       { $Args += "--skip-hitl" }

# ── Sanity checks ───────────────────────────────────────────────────────────
# If the tester passed nothing at all (no tender PDF, no tender id), that's
# OK — the Python layer will prompt for the tender PDF interactively.
# We only fail-fast on paths that WERE passed but don't exist.

if ($TenderPdf -and -not (Test-Path $TenderPdf)) {
    Write-Host "ERROR: Tender PDF not found: $TenderPdf" -ForegroundColor Red
    exit 1
}

if ($CompanyProfile -and -not (Test-Path $CompanyProfile)) {
    Write-Host "WARNING: Company profile not found: $CompanyProfile — pipeline will continue without it." -ForegroundColor Yellow
}

# ── Activate venv if available ──────────────────────────────────────────────
if (Test-Path "bid_env\Scripts\Activate.ps1") {
    & "bid_env\Scripts\Activate.ps1"
} elseif (Test-Path "venv\Scripts\Activate.ps1") {
    & "venv\Scripts\Activate.ps1"
}

Write-Host "`n==============================================================" -ForegroundColor Cyan
Write-Host " STARTING INTEGRATED BID PIPELINE (Stages 1-13)" -ForegroundColor Cyan
Write-Host "==============================================================`n" -ForegroundColor Cyan

python run_pipeline.py @Args
exit $LASTEXITCODE
