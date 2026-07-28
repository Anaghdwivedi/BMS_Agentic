#!/usr/bin/env python
"""
run_stage.py — Per-Stage CLI Runner
=====================================
Run any single stage of the bid automation pipeline independently.
Useful for re-running a stage, testing, or debugging specific phases.

Usage:
    python run_stage.py --stage 1 --tender-pdf "data/tender.pdf"
    python run_stage.py --stage 2 --tender-id TENDER_001
    python run_stage.py --stage 3 --tender-id TENDER_001 --transcript "data/meeting.txt"
    python run_stage.py --stage 4 --tender-id TENDER_001
    python run_stage.py --stage 5 --tender-id TENDER_001 --corrigendum "data/amend.pdf"
    python run_stage.py --stage 6 --tender-id TENDER_001
    python run_stage.py --stage 5 --tender-id TENDER_001 --corrigendum "data/amend.pdf" --skip-hitl
"""
import sys
import os
import json
import argparse

# ── Make sure project root is in path ────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.cli.display import C, show_banner, show_success, show_error, show_warning, show_info


_STAGE_NAMES = {
    1: "tender_understanding",
    2: "initial_pre_bid_query_generation",
    3: "pre_bid_meeting",
    4: "post_meeting_query_refinement",
    5: "corrigendum_tracking",
    6: "bid_preparation_planning",
    7: "bid_document_drafting_and_submission",
    8: "eligibility_validation",
    9:  "technical_evaluation_qcbs",
    10: "financial_evaluation_qcbs",
    11: "decision_engine",
    12: "reflection_and_guardrails",
    13: "final_output_and_reporting",
}


def parse_args():
    parser = argparse.ArgumentParser(
        prog="run_stage",
        description="⚙️   Bid Automation — Run a Single Stage",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--stage",           metavar="N", type=int, required=True,
                        choices=range(1, 14),
                        help="Stage number to run (1–13)")
    parser.add_argument("--tender-pdf",      metavar="PATH", help="Path to tender PDF (Stage 1)")
    parser.add_argument("--company-profile", metavar="PATH", help="Path to company PDF (Stage 1)")
    parser.add_argument("--tender-id",       metavar="ID",   help="Existing tender ID")
    parser.add_argument("--corrigendum",     metavar="PATH", help="Corrigendum PDF path (Stage 5)")
    parser.add_argument("--transcript",      metavar="PATH", help="Meeting transcript file (Stage 3)")
    parser.add_argument("--skip-hitl",       action="store_true",
                        help="Auto-approve all HITL gates")
    parser.add_argument("--from-email",      type=str, default=None,
                        help="Override default sender email (verified only)")
    parser.add_argument("--to-email",        type=str, default=None,
                        help="Override default recipient email")
    return parser.parse_args()


def build_data(args) -> dict:
    data = {}

    if args.tender_pdf:
        if not os.path.isfile(args.tender_pdf):
            show_error(f"Tender PDF not found: {args.tender_pdf}")
            sys.exit(1)
        data["file_path"] = args.tender_pdf

    if args.company_profile:
        data["company_profile_path"] = args.company_profile

    if args.tender_id:
        data["tender_id"] = args.tender_id

    if args.corrigendum:
        if not os.path.isfile(args.corrigendum):
            show_error(f"Corrigendum PDF not found: {args.corrigendum}")
            sys.exit(1)
        data["corrigendum_pdf_path"] = args.corrigendum

    if args.transcript:
        if not os.path.isfile(args.transcript):
            show_error(f"Transcript file not found: {args.transcript}")
            sys.exit(1)
        with open(args.transcript, "r", encoding="utf-8") as f:
            data["transcript"] = f.read()

    # Email Overrides
    if args.from_email:
        data["from_email"] = args.from_email
    if args.to_email:
        data["to_email"] = args.to_email

    return data


def run_stage(stage_num: int, data: dict, skip_hitl: bool) -> dict:
    """Dispatch to the correct stage function."""
    from app.core.database import db

    # For stages 2–6, load previous stage results from DB if tender_id is known
    tender_id = data.get("tender_id")
    if stage_num >= 2 and tender_id:
        if "tender_extracted" not in data:
            summary = db.fetch_stage1_summary(tender_id)
            if summary:
                data["tender_extracted"] = summary
                show_info(f"Loaded Stage 1 summary for {tender_id} from DB.")

        # Load Stage 2 (Queries) for Stage 3+
        if stage_num >= 3 and "stage_2" not in data:
            s2_output = db.fetch_stage2_summary(tender_id)
            if s2_output:
                data["stage_2"] = s2_output
                show_info(f"Loaded Stage 2 queries for {tender_id} from DB.")

        # Load Stage 3 (Meeting) for Stage 4+
        if stage_num >= 4 and "stage_3" not in data:
            s3_output = db.fetch_stage3_summary(tender_id)
            if s3_output:
                data["stage_3"] = s3_output
                show_info(f"Loaded Stage 3 meeting insights for {tender_id} from DB.")

    if stage_num == 1:
        from app.workflows.stage_1_tender import stage_1_tender
        return stage_1_tender(data)

    elif stage_num == 2:
        if not data.get("tender_extracted"):
            show_error("Stage 2 requires Stage 1 summary. Provide --tender-id with existing DB record.")
            sys.exit(1)
        from app.workflows.stage_2_query import stage_2_query
        return stage_2_query(data, skip_hitl=skip_hitl)

    elif stage_num == 3:
        # If no transcript was passed via --transcript, offer the same
        # F/P/S prompt that the full pipeline uses (Fireflies selection
        # or paste a local path).
        if not data.get("transcript") and not skip_hitl:
            from app.workflows.stage_3_meeting import _prompt_for_meeting_input
            data = _prompt_for_meeting_input(data)

        if not data.get("transcript") and not data.get("meeting_id"):
            show_error("Stage 3 needs a transcript (pass --transcript or pick a Fireflies meeting).")
            sys.exit(1)

        from app.workflows.stage_3_meeting import stage_3_meeting
        return stage_3_meeting(data, skip_hitl=skip_hitl)

    elif stage_num == 4:
        from app.workflows.stage_4_post_query import stage_4_post_query
        return stage_4_post_query(data, skip_hitl=skip_hitl)

    elif stage_num == 5:
        # If no corrigendum was passed, offer the P/G/S menu (Paste path,
        # Generate from meeting insights, or Skip).
        if not data.get("corrigendum_pdf_path") and not skip_hitl:
            from app.workflows.main_workflow import _prompt_for_corrigendum_path
            data["corrigendum_pdf_path"] = _prompt_for_corrigendum_path(
                tender_id     = tender_id or "unknown",
                stage3_result = {"output": data.get("stage_3", {})},
                stage1_result = {"output": {"extracted": data.get("tender_extracted", {})}},
            )

        if not data.get("corrigendum_pdf_path"):
            show_error("Stage 5 needs a corrigendum (pass --corrigendum or pick [G]enerate).")
            sys.exit(1)

        from app.workflows.stage_5_corrigendum import stage_5_corrigendum
        return stage_5_corrigendum(data, skip_hitl=skip_hitl)

    elif stage_num == 6:
        if not tender_id:
            show_error("Stage 6 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_6_planning import stage_6_planning
        return stage_6_planning(data, skip_hitl=skip_hitl)

    elif stage_num == 7:
        if not tender_id:
            show_error("Stage 7 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_7_submission import stage_7_submission
        return stage_7_submission(data, skip_hitl=skip_hitl)

    elif stage_num == 8:
        if not tender_id:
            show_error("Stage 8 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_8_validation import stage_8_validation
        return stage_8_validation(data, skip_hitl=skip_hitl)

    elif stage_num == 9:
        if not tender_id:
            show_error("Stage 9 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_9_scoring import stage_9_scoring
        return stage_9_scoring(data, skip_hitl=skip_hitl)

    elif stage_num == 10:
        if not tender_id:
            show_error("Stage 10 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_10_financial import stage_10_financial
        return stage_10_financial(data, skip_hitl=skip_hitl)

    elif stage_num == 11:
        if not tender_id:
            show_error("Stage 11 requires --tender-id.")
            sys.exit(1)
        eval_method = data.get("eval_method", "QCBS")
        from app.workflows.stage_11_decision import stage_11_decision
        return stage_11_decision(
            {"tender_id": tender_id, "eval_method": eval_method},
            skip_hitl=skip_hitl
        )

    elif stage_num == 12:
        if not tender_id:
            show_error("Stage 12 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_12_reflection import stage_12_reflection
        return stage_12_reflection(
            {"tender_id": tender_id},
            skip_hitl=skip_hitl
        )

    elif stage_num == 13:
        if not tender_id:
            show_error("Stage 13 requires --tender-id.")
            sys.exit(1)
        from app.workflows.stage_13_report import stage_13_report
        return stage_13_report(
            {"tender_id": tender_id},
            skip_hitl=skip_hitl
        )

    else:
        show_error(f"Stage {stage_num} not yet implemented.")
        sys.exit(1)


def main():
    C.enable()
    args = parse_args()

    stage_name = _STAGE_NAMES.get(args.stage, f"stage_{args.stage}")
    tender_id  = args.tender_id or "NEW"

    print(f"\n{C.BOLD}{C.CYAN}{'─' * 62}{C.RESET}")
    print(f"{C.BOLD}{C.CYAN}  ⚙️   SINGLE STAGE RUNNER — Stage {args.stage}: {stage_name.upper().replace('_', ' ')}{C.RESET}")
    print(f"{C.BOLD}{C.CYAN}{'─' * 62}{C.RESET}\n")

    if args.skip_hitl:
        show_warning("⚠️   --skip-hitl active. HITL gate will be auto-approved.")

    data = build_data(args)

    show_banner(args.stage, stage_name, tender_id)

    result = run_stage(args.stage, data, skip_hitl=args.skip_hitl)

    # ── Print Result ──────────────────────────────────────────────────────────
    print(f"\n{C.BOLD}{'─' * 62}{C.RESET}")
    print(f"{C.BOLD}  Stage {args.stage} — Result{C.RESET}")
    print(f"{'─' * 62}")

    status  = result.get("status", "UNKNOWN")
    message = result.get("message", "No message")

    if status in ("COMPLETED", "WAITING_FOR_HITL"):
        show_success(f"Status: {status}")
    else:
        show_error(f"Status: {status}")

    print(f"  Message: {message}")

    # Show key metrics based on stage
    if args.stage == 2:
        output = result.get("output", {})
        print(f"  Queries:  {len(output.get('queries_generated', []))}")
        print(f"  Gaps:     {len(output.get('gaps_identified', []))}")

    elif args.stage == 5:
        print(f"  Changes:  {result.get('changes_detected', 'N/A')}")

    elif args.stage == 6:
        print(f"  Checklist Items: {result.get('checklist_count', 'N/A')}")
        print(f"  Milestones:      {result.get('milestones_count', 'N/A')}")
        print(f"  Risk Areas:      {result.get('risks_count', 'N/A')}")

    elif args.stage == 7:
        receipt = result.get("receipt", {})
        print(f"  Compliance Score : {result.get('compliance_score', 'N/A')}%")
        print(f"  ACK ID           : {result.get('ack_id', 'N/A')}")
        print(f"  Package Hash     : {receipt.get('package_hash','N/A')[:32]}...")
        outputs = result.get("outputs", {})
        if outputs:
            for k, v in outputs.items():
                print(f"  Output ({k:7}): {v}")

    elif args.stage == 8:
        print(f"  Eligibility Status : {result.get('eligibility_status', 'N/A')}")
        print(f"  Eligibility Score  : {result.get('eligibility_score', 'N/A')}%")
        print(f"  Recommendation     : {result.get('recommendation', 'N/A')}")
        print(f"  Failed Checks      : {result.get('failed_count', 'N/A')}")
        print(f"  Discrepancies      : {result.get('discrepancy_count', 'N/A')}")
        output_file = result.get("output", {}).get("report", "")
        if output_file:
            print(f"  Report             : {output_file}")

    elif args.stage == 9:
        print(f"  Quality Score      : {result.get('quality_score', 'N/A')}/100")
        print(f"  QCBS Contribution  : {result.get('qcbs_quality_contribution', 'N/A')}/70")
        print(f"  Grade              : {result.get('grade', 'N/A')}")
        output_file = result.get("output", {}).get("scorecard", "")
        if output_file:
            print(f"  Scorecard          : {output_file}")

    elif args.stage == 10:
        print(f"  Financial Score    : {result.get('financial_score', 'N/A')}/100")
        print(f"  QCBS (×0.30)       : {result.get('qcbs_financial_contribution', 'N/A')}/30")
        print(f"  QCBS Preview       : {result.get('qcbs_combined_preview', 'N/A')}/100")
        print(f"  Budget Used        : {result.get('budget_utilization_pct', 'N/A')}%")
        print(f"  Savings            : Rs. {result.get('savings_cr', 0):.2f} Crores")
        output_file = result.get("output", {}).get("scorecard", "")
        if output_file:
            print(f"  Scorecard          : {output_file}")

    elif args.stage == 11:
        print(f"  Final QCBS Score   : {result.get('final_qcbs_score', 'N/A')}/100")
        print(f"  Award Decision     : {result.get('award_decision', 'N/A')}")
        print(f"  Confidence         : {result.get('decision_confidence', 'N/A')}")
        print(f"  Quality Contrib    : {result.get('quality_contribution', 'N/A')}/70")
        print(f"  Financial Contrib  : {result.get('financial_contribution', 'N/A')}/30")
        output_file = result.get("output", {}).get("report", "")
        if output_file:
            print(f"  Report             : {output_file}")

    elif args.stage == 12:
        print(f"  Total Rules        : {result.get('passed_count', 0) + result.get('failed_count', 0)}")
        print(f"  Passed             : {result.get('passed_count', 'N/A')}")
        print(f"  Failed             : {result.get('failed_count', 'N/A')}")
        print(f"  Critical Failures  : {result.get('critical_count', 'N/A')}")
        print(f"  Warnings           : {result.get('warning_count', 'N/A')}")
        print(f"  Pipeline Clean     : {'\u2705 YES' if result.get('is_clean') else '\u274c NO'}")
        validated = result.get("validated_scores", {})
        if validated:
            print(f"  Validated QCBS     : {validated.get('final_qcbs_score', 'N/A')}/100")
            print(f"  Validated Decision : {validated.get('award_decision', 'N/A')}")
        output_file = result.get("output", {}).get("report", "")
        if output_file:
            print(f"  Report             : {output_file}")

    elif args.stage == 13:
        summary = result.get("summary", {})
        print(f"  Final QCBS Score   : {summary.get('final_qcbs_score', 'N/A')}/100")
        print(f"  Award Decision     : {summary.get('award_decision', 'N/A')}")
        print(f"  Eligibility Status : {summary.get('eligibility_status', 'N/A')}")
        print(f"  Pipeline Clean     : {'\u2705 YES' if summary.get('is_clean') else '\u274c NO'}")
        print(f"  Report Path        : {result.get('report_path', 'N/A')}")

    tender_id_out = result.get("output", {}) if isinstance(result.get("output"), dict) else {}
    t_id = data.get("tender_id") or tender_id_out.get("tender_id", "")
    if t_id:
        show_info(f"JSON output: outputs/{t_id}/stage_{args.stage}_*.json")

    print()
    sys.exit(0 if status in ("COMPLETED",) else 1)


if __name__ == "__main__":
    main()
