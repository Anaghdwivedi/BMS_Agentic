"""
Ooumph BMS — Main Pipeline Entry Point
=======================================
Location: app/main.py

The primary CLI for running the end-to-end 13-stage bid automation pipeline.
Supports starting from scratch or resuming from a specific stage.

Usage:
    python app/main.py --tender-pdf <path> --company-profile <path>
    python app/main.py --tender-id <id> --start-at <stage_num>
"""
import argparse
import sys
import os

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.workflows.main_workflow import run_main_workflow
from app.core.logger import get_logger
from app.cli.display import show_error, show_success

logger = get_logger(__name__)


def parse_args():
    parser = argparse.ArgumentParser(
        prog="ooumph-bms",
        description="🚀 Ooumph BMS — End-to-End Bid Automation Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    # Input Files
    parser.add_argument("--tender-pdf",      metavar="PATH", help="Path to the Tender RFP/RFQ PDF")
    parser.add_argument("--company-profile", metavar="PATH", help="Path to Company Profile PDF")
    parser.add_argument("--transcript",      metavar="PATH", help="Path to Pre-bid meeting transcript (optional)")
    parser.add_argument("--corrigendum",     metavar="PATH", help="Path to Corrigendum/Amendment PDF (optional)")

    # Resumption & Control
    parser.add_argument("--tender-id",       metavar="ID",   help="Resume an existing tender by ID")
    parser.add_argument("--start-at",        metavar="N",    type=int, default=1, choices=range(1, 14),
                        help="Stage to start/resume from (1-13)")
    parser.add_argument("--skip-hitl",       action="store_true", help="Auto-approve all human-in-the-loop gates")

    return parser.parse_args()


def main():
    args = parse_args()

    # Validation
    if args.start_at == 1 and not args.tender_pdf:
        show_error("Stage 1 requires --tender-pdf. --company-profile is optional.")
        sys.exit(1)

    if args.start_at > 1 and not args.tender_id:
        show_error(f"Resuming from Stage {args.start_at} requires --tender-id.")
        sys.exit(1)

    # Prepare execution data
    data = {
        "tender_id":            args.tender_id,
        "file_path":            args.tender_pdf,
        "company_profile_path": args.company_profile,
        "transcript":           args.transcript,
        "corrigendum_pdf_path": args.corrigendum,
        "start_at":             args.start_at,
    }

    try:
        result = run_main_workflow(data, skip_hitl=args.skip_hitl)

        if result["status"] == "COMPLETED":
            show_success(f"Pipeline executed successfully. {result.get('message', '')}")
        else:
            show_error(f"Pipeline failed: {result.get('message', 'Unknown error')}")
            sys.exit(1)

    except KeyboardInterrupt:
        print("\n")
        logger.warning("Pipeline interrupted by user.")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Fatal crash: {e}")
        show_error(f"An unexpected error occurred: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
