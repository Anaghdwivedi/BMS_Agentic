# Ooumph BMS — Bid Management Automation System

End-to-end AI pipeline that ingests a tender document and drives it through **13 stages** of analysis, clarification, planning, bid preparation, and evaluation — with human-in-the-loop (HITL) approval gates at every critical decision.

> **New to the project?** Read [TESTING.md](TESTING.md) — it's a step-by-step guide for running and testing the pipeline end-to-end or stage-by-stage.

---

## Quick start

### Option A — Native Python (recommended)

**Prerequisites:** Python 3.10 – 3.12.

```powershell
# 1. Unzip or clone the project, then cd into it
cd ooumphbms

# 2. One-shot setup (creates venv, installs deps, bootstraps .env)
.\setup.ps1            # Windows PowerShell
./setup.sh             # Linux / macOS / Git Bash

# 3. Open .env and paste your API keys
#    Minimum: ANTHROPIC_API_KEY  (and/or GROQ_API_KEY as fallback)
notepad .env

# 4. Run — just run it. The pipeline asks for every path it needs.
.\start_pipeline.ps1
```

That's it. The pipeline launches, then walks you through:

```
==============================================================
  STEP 1 / 2: TENDER PDF (required)
==============================================================
  Tender PDF path: D:\tenders\rfp.pdf          ← you paste

==============================================================
  STEP 2 / 2: COMPANY PROFILE (optional, .txt)
==============================================================
  Company profile path (press Enter to skip): C:\mydata\profile.txt

...Stage 1 runs, HITL gate, Stage 2 runs...

==============================================================
  STAGE 3: MEETING TRANSCRIPT REQUIRED
==============================================================
  [F] Fetch from Fireflies.ai  (pick from a numbered list of your meetings)
  [P] Paste a local transcript file path (.txt)
  [S] Skip (press Enter)
  Your choice [F/P/S]:  F   ← lists meetings, you pick by number

==============================================================
  STAGE 5: CORRIGENDUM (optional)
==============================================================
  [P] Paste a file path to an existing corrigendum
  [G] Generate a corrigendum automatically from meeting insights
  [S] Skip Stage 5 (press Enter)
  Your choice [P/G/S]:  G                      ← pipeline writes the file
```

**Paths can be absolute** (`D:\...`, `/home/...`), **relative** (`.\input\...`), with or without quotes, with spaces. Each one is validated with `os.path.exists()` before the pipeline continues.

### Other ways to invoke

```powershell
# Pass tender upfront, prompt for the rest
.\start_pipeline.ps1 -TenderPdf "C:\tenders\rfp.pdf"

# Pass everything upfront — no prompts at all (headless)
.\start_pipeline.ps1 `
  -TenderPdf      "C:\tenders\rfp.pdf" `
  -CompanyProfile "C:\mydata\profile.txt" `
  -Transcript     "C:\meetings\pre_bid.txt"

# Auto-approve every HITL gate (smoke test / CI)
.\start_pipeline.ps1 -TenderPdf "C:\tenders\rfp.pdf" -SkipHitl

# Resume a paused tender from a specific stage
.\start_pipeline.ps1 -TenderId abc12345 -ResumeFrom 6
```

Nothing is hardcoded — the pipeline only ever reads paths you provide.

### Option B — Docker (no Python required)

```bash
docker build -t ooumph-bms .

# Headless — pass tender via flag, mount your tender folder
docker run --rm -it --env-file .env \
  -v "/your/tender/folder:/data/input:ro" \
  -v "$(pwd)/outputs:/app/outputs" \
  ooumph-bms --tender-pdf /data/input/your_tender.pdf
```

---

## Command reference

Every path flag is **optional**. If you skip it, the pipeline prompts for it at the right moment.

| Flag | When prompted if missing | Description |
|---|---|---|
| `--tender-pdf PATH` | At pipeline start | Path to the tender RFP/RFQ PDF |
| `--company-profile PATH` | At pipeline start | Path to company profile (`.txt`, `.pdf`, or `.json`) |
| `--transcript PATH` | At Stage 3 | Path to pre-bid meeting transcript `.txt` |
| `--corrigendum PATH` | At Stage 5 (with P/G/S menu) | Path to corrigendum (`.txt`, `.pdf`, or `.json`) — or auto-generate |
| `--tender-id ID` | — | Resume an existing tender by its ID |
| `--resume-from N` | — | Resume from stage N (1-13) |
| `--skip-hitl` | — | Auto-approve all HITL gates (disables prompts too) |

### PowerShell wrapper

```powershell
.\start_pipeline.ps1 `
  -TenderPdf      "C:\tenders\rfp.pdf" `
  -CompanyProfile "C:\mydata\profile.txt" `
  -Transcript     "C:\meetings\pre_bid.txt" `
  -Corrigendum    "C:\tenders\corrig.txt"
```

### Python CLI (cross-platform)

```bash
python run_pipeline.py --tender-pdf /path/to/rfp.pdf
```

### Run a single stage

Every stage can be run independently via `run_stage.py`. Stage 1 generates the `tender_id`; all later stages take it via `--tender-id` and auto-load upstream outputs from SQLite.

| Stage | Command |
|---|---|
| 1 — Tender ingestion | `python run_stage.py --stage 1 --tender-pdf "C:\tender.pdf"` |
| 2 — Pre-bid queries + email | `python run_stage.py --stage 2 --tender-id <id>` |
| 3 — Meeting analysis | `python run_stage.py --stage 3 --tender-id <id>` *(prompts Fireflies/paste)* |
| 4 — Post-meeting queries + email | `python run_stage.py --stage 4 --tender-id <id>` |
| 5 — Corrigendum | `python run_stage.py --stage 5 --tender-id <id>` *(prompts P/G/S)* |
| 6 — Bid planning | `python run_stage.py --stage 6 --tender-id <id>` |
| 7 — TQ + PQ + submission | `python run_stage.py --stage 7 --tender-id <id> --company-profile "C:\profile.txt"` |
| 8 — Eligibility validation | `python run_stage.py --stage 8 --tender-id <id>` |
| 9 — Technical scoring | `python run_stage.py --stage 9 --tender-id <id>` |
| 10 — Financial evaluation | `python run_stage.py --stage 10 --tender-id <id>` |
| 11 — Decision engine | `python run_stage.py --stage 11 --tender-id <id>` |
| 12 — Reflection | `python run_stage.py --stage 12 --tender-id <id>` |
| 13 — Final report | `python run_stage.py --stage 13 --tender-id <id>` |

Add `--skip-hitl` to any command to auto-approve the HITL gates. Full per-stage walkthrough with outputs and dependencies in [TESTING.md § 6](TESTING.md#6-stage-by-stage-testing).

---

## Document placement map

Who provides what, and where it lives:

| Document | Source | You provide it? | Suggested location | Format |
|---|---|---|---|---|
| Tender PDF | You download / receive it | **Yes — manually** | any path on disk (sample in `input/`) | `.pdf` |
| Company profile | Your company data | **Yes — manually** | any path (sample in `input/company/`) | `.txt` (plain text, `## HEADER` sections) |
| Pre-bid meeting transcript | Fireflies.ai creates it → you export | **Yes — manually** | any path (sample in `input/firefly_meetings/`) | `.txt` |
| Corrigendum | **Auto-generated by the pipeline** from meeting insights (or paste the real govt-issued one) | No (pipeline creates it) | `input/corrigendum/<tender_id>_auto_corrigendum.txt` | `.txt` |
| Meeting ID + embedding vectors | Pipeline handles internally (Stage 3 chunks + embeds transcript in ChromaDB) | No | `chroma_db/` (auto-managed) | Vector DB |
| Stage outputs | Pipeline writes | No | `outputs/<tender_id>/stage_*.json` | JSON |

**Rule:** no paths are hardcoded in source code. You always pass paths via CLI flags at run time.

## Project layout

```
ooumphbms/
├── input/                       # Optional — sample inputs live here
│   ├── company/                 # Company profile (.txt)
│   ├── firefly_meetings/        # Pre-bid meeting transcripts (.txt)
│   └── corrigendum/             # Auto-generated corrigendum lands here (.txt)
├── outputs/                     # Per-tender subfolders (auto-created)
├── data/                        # SQLite DB
├── chroma_db/                   # Vector store (auto-created)
├── app/
│   ├── agents/                  # Specialized agents (document, query, meeting, …)
│   ├── workflows/               # Stage orchestrators (stage_1 … stage_13)
│   ├── services/                # LLM, email, Fireflies, transcription
│   ├── rag/                     # ChromaDB vector store
│   ├── hitl/                    # Human-in-the-loop approval
│   ├── core/                    # Config, DB, logger, constants
│   └── …
├── tests/                       # Integration tests per phase
├── requirements.txt             # Pinned dependencies
├── .env.example                 # Environment template (copy to .env)
├── setup.ps1 / setup.sh         # One-shot installers
├── start_pipeline.ps1           # PowerShell launcher
├── run_pipeline.py              # Cross-platform pipeline CLI
├── run_stage.py                 # Single-stage runner
├── Dockerfile                   # Docker image
└── docker-compose.yml           # Compose config
```

---

## The 13 stages

| # | Stage | Agent | HITL Gate |
|---|---|---|---|
| 1 | Tender ingestion | `document_agent` | Validate summary |
| 2 | Pre-bid query generation | `query_agent` + `gap_analyzer` | Approve queries + email |
| 3 | Pre-bid meeting analysis | `meeting_agent` | Review insights |
| 4 | Post-meeting refinement | `post_query_agent` | Approve follow-up + email |
| 5 | Corrigendum integration | `corrigendum_agent` | (skipped if none) |
| 6 | Bid preparation planning | `planner_agent` | Plan review |
| 7 | TQ + PQ drafting & submission | `bid_preparation_agent` + `submission_agent` | Bid review |
| 8 | Eligibility validation | `validation_agent` | Eligibility approval |
| 9 | Technical (QCBS) scoring | `scoring_agent` | — |
| 10 | Financial evaluation | `finance_agent` | — |
| 11 | Go/no-go decision | `decision_agent` | — |
| 12 | Reflection & guardrails | `reflection_agent` | — |
| 13 | Final report | `report_agent` | — |

---

## Company profile (plain-text format)

The company profile lives in any `.txt` file you point the pipeline at (sample in [input/company/company_master.txt](input/company/company_master.txt)). It is parsed by splitting on `## HEADER` markers — each section becomes a chunk stored in ChromaDB for retrieval.

```text
## COMPANY OVERVIEW
Company Name: Ooumph Limited
Years of Experience: 4
...

## FINANCIALS
Annual Turnover: ...
...
```

Edit it freely to describe your own company.

---

## Configuration (.env)

Copy `.env.example` to `.env` and fill in what you need:

| Variable | Required? | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | Yes (primary) | Claude LLM calls |
| `GROQ_API_KEY` | Recommended | Fallback when Claude fails |
| `OPENAI_API_KEY` | Optional | Additional fallback |
| `FIREFLIES_API_KEY` | Optional | Auto-fetch meeting transcripts |
| `SENDGRID_API_KEY` | Optional | Dispatch clarification emails |
| `LLM_PROVIDER` | Optional | `claude` (default) / `groq` / `openai` |

---

## Troubleshooting

**`pip install` fails on `chromadb`**
`python -m pip install --upgrade pip` first. ChromaDB wheels exist for Python 3.10–3.12.

**`ModuleNotFoundError: app.xxx`**
Run commands from the project root (folder containing `run_pipeline.py`).

**"Credit balance too low" from Anthropic**
Add `GROQ_API_KEY` to `.env`. The pipeline will fall back to Groq's Llama-3.3-70b automatically.

**HITL gate hangs**
Each gate expects keyboard input. If running non-interactive, pass `--skip-hitl`.

See [TESTING.md](TESTING.md) for more help.

---

## License

Proprietary — Ooumph BMS team. Not for external redistribution.
