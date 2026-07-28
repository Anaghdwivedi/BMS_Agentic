#!/usr/bin/env python
"""
run_pipeline.py — Master Pipeline CLI
=========================================
Runs the full bid automation pipeline from Stage 1 to Stage 13.

Usage:
    # Minimal invocation — the pipeline will prompt for transcript/corrigendum
    # at the relevant stages if you don't pass them upfront.
    python run_pipeline.py --tender-pdf /path/to/tender.pdf

    # Full invocation with all inputs
    python run_pipeline.py \
        --tender-pdf      /path/to/tender.pdf \
        --company-profile /path/to/company.txt \
        --transcript      /path/to/meeting.txt \
        --corrigendum     /path/to/corrigendum.txt

    # Resume a paused tender from a specific stage
    python run_pipeline.py --tender-id TENDER_001 --resume-from 3

    # Auto-approve all HITL gates (testing only)
    python run_pipeline.py --tender-pdf /path/to/tender.pdf --skip-hitl

Options:
    --tender-pdf PATH       Path to the tender PDF (Stage 1)
    --company-profile PATH  Path to company profile text file (optional)
    --tender-id ID          Existing tender ID (resume from DB)
    --resume-from N         Start pipeline from stage N (1-13, default: 1)
    --corrigendum PATH      Path to corrigendum / amendment file (optional)
    --transcript PATH       Path to pre-bid meeting transcript (optional)
    --skip-hitl             Auto-approve all Human-in-the-Loop gates
"""
import sys
import os
import argparse

# ── Make sure project root is in path ────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.cli.display import C, show_success, show_error, show_warning, show_info


def parse_args():
    parser = argparse.ArgumentParser(
        prog="run_pipeline",
        description="Bid Automation Pipeline — Stages 1-13",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--tender-pdf",       metavar="PATH", help="Path to main tender PDF (Stage 1)")
    parser.add_argument("--company-profile",  metavar="PATH", help="Path to company capability PDF")
    parser.add_argument("--tender-id",        metavar="ID",   help="Existing tender ID (resume mode)")
    parser.add_argument("--resume-from",      metavar="N", type=int, default=1,
                        help="Start from stage N (1-13, default: 1)")
    parser.add_argument("--corrigendum",      metavar="PATH", help="Path to corrigendum amendment PDF (Stage 5)")
    parser.add_argument("--transcript",       metavar="PATH", help="Path to meeting transcript text file (Stage 3)")
    parser.add_argument("--skip-hitl",        action="store_true",
                        help="Auto-approve all HITL gates (testing only)")
    parser.add_argument("--from-email",       type=str, default=None,
                        help="Override default sender email (verified only)")
    parser.add_argument("--to-email",         type=str, default=None,
                        help="Override default recipient email")
    return parser.parse_args()


def load_transcript(path: str) -> str:
    """Read transcript text from file."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        show_error(f"Failed to read transcript: {e}")
        sys.exit(1)


def _prompt_path(label: str, required: bool = False, must_exist: bool = True) -> str:
    """
    Interactively ask the user for a file path.

    Args:
        label:      Friendly name of the file shown in the prompt.
        required:   If True, loop until the user provides a valid path.
        must_exist: If True, verify the file exists before returning.

    Returns:
        The (validated) path, or empty string if user skipped.
    """
    while True:
        suffix = "" if required else " (press Enter to skip)"
        raw = input(f"  {label} path{suffix}: ").strip().strip('"').strip("'")

        if not raw:
            if required:
                print(f"  {label} is required — please provide a path.")
                continue
            return ""

        if must_exist and not os.path.exists(raw):
            print(f"  File not found: {raw}")
            if required:
                continue
            retry = input("  Try again? [y/N]: ").strip().lower()
            if retry != "y":
                return ""
            continue

        return raw


def collect_inputs_interactively(args) -> dict:
    """
    Build the pipeline data dict. For anything missing from the CLI, prompt
    the tester interactively. Paths provided via CLI are used as-is.

    Collected here (available at pipeline start):
      - tender PDF (required for new tender)
      - company profile .txt (optional)
      - email overrides (optional — skipped from the interactive flow;
        use CLI flags if you need to override defaults)

    Collected later by their own stages (because they aren't available yet):
      - meeting transcript → Stage 3 prompt
      - corrigendum file / auto-gen choice → Stage 5 prompt
    """
    data = {}

    # Resume mode — tender id only
    if args.tender_id:
        data["tender_id"] = args.tender_id
        data["start_at"]  = args.resume_from
        if args.tender_pdf and os.path.exists(args.tender_pdf):
            data["file_path"] = args.tender_pdf
        return _attach_optional(data, args)

    # ── Tender PDF (required when starting fresh) ───────────────────────────
    tender_pdf = args.tender_pdf
    if not tender_pdf:
        print("\n" + "=" * 62)
        print("  STEP 1 / 2: TENDER PDF (required)")
        print("=" * 62)
        print("  Paste the full path to the tender RFP/RFQ PDF on your disk.")
        print("-" * 62)
        tender_pdf = _prompt_path("Tender PDF", required=True, must_exist=True)
    elif not os.path.exists(tender_pdf):
        show_error(f"Tender PDF not found: {tender_pdf}")
        sys.exit(1)

    data["file_path"] = tender_pdf

    # ── Company profile (optional) ──────────────────────────────────────────
    company_path = args.company_profile
    if not company_path:
        print("\n" + "=" * 62)
        print("  STEP 2 / 2: COMPANY PROFILE (optional, .txt)")
        print("=" * 62)
        print("  Path to your plain-text company profile file.")
        print("  Used at Stages 2, 4, and 7. Skip if you don't have one yet.")
        print("-" * 62)
        company_path = _prompt_path("Company profile", required=False, must_exist=True)
    elif not os.path.exists(company_path):
        show_warning(f"Company profile not found: {company_path} — continuing without it.")
        company_path = ""

    if company_path:
        data["company_profile_path"] = company_path

    return _attach_optional(data, args)


def _attach_optional(data: dict, args) -> dict:
    """Attach CLI-only optional fields (transcript/corrigendum already
    prompted at Stage 3/5 when missing). Kept here for users who DO pass
    them upfront via flags."""
    if args.corrigendum:
        if not os.path.exists(args.corrigendum):
            show_error(f"Corrigendum file not found: {args.corrigendum}")
            sys.exit(1)
        data["corrigendum_pdf_path"] = args.corrigendum

    if args.transcript:
        data["transcript"] = load_transcript(args.transcript)

    if args.from_email:
        data["from_email"] = args.from_email
    if args.to_email:
        data["to_email"] = args.to_email

    data["start_at"] = args.resume_from
    return data


def main():
    C.enable()
    args = parse_args()

    # Validate required config before doing anything
    from app.core.config import validate_config
    validate_config()

    # Set a correlation ID for this pipeline run so all logs are traceable
    from app.core.logger import set_run_id
    import uuid
    run_id = (args.tender_id or uuid.uuid4().hex[:8]).upper()
    set_run_id(run_id)

    print(f"\n{C.BOLD}{C.BLUE}{'═' * 62}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}  BID AUTOMATION PIPELINE  {'(SKIP-HITL MODE)' if args.skip_hitl else '(Interactive HITL Mode)'}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}{'═' * 62}{C.RESET}\n")

    if args.skip_hitl:
        show_warning("--skip-hitl is active. All HITL gates will be auto-approved.")

    # Validate --resume-from range
    if not (1 <= args.resume_from <= 13):
        show_error(f"--resume-from must be between 1 and 13 (got {args.resume_from})")
        sys.exit(1)

    if args.resume_from > 1 and not args.tender_id:
        show_error("--resume-from requires --tender-id to identify the existing tender.")
        sys.exit(1)

    # Build pipeline data dict (prompts for anything the user didn't pass)
    data = collect_inputs_interactively(args)

    show_info(f"Starting from Stage {args.resume_from}")
    if args.tender_id:
        show_info(f"Resuming tender: {args.tender_id}")

    # Import and run
    from app.workflows.main_workflow import run_main_workflow
    result = run_main_workflow(data, skip_hitl=args.skip_hitl)

    if result["status"] == "COMPLETED":
        tender_id = result.get("tender_id", "UNKNOWN")
        show_success(f"Pipeline complete! All outputs saved to: outputs/{tender_id}/")
        sys.exit(0)
    else:
        show_error(f"Pipeline ended: {result.get('message', 'Unknown error')}")
        sys.exit(1)


if __name__ == "__main__":
    main()
