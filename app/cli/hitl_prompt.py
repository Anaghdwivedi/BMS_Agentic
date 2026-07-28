"""
hitl_prompt.py — Human-In-The-Loop Interactive CLI
=====================================================
Location: app/cli/hitl_prompt.py

A single reusable function called by every workflow stage that
requires human approval. Blocks execution and presents a rich
interactive terminal review session.

Usage:
    from app.cli.hitl_prompt import prompt_approval

    decision = prompt_approval(
        task_type   = "CORRIGENDUM_REVIEW",
        tender_id   = "TENDER_001",
        data        = result,          # stage output dict
        reviewer_id = "default_user",
    )
    if decision["approved"]:
        finalize(...)
"""
import json
import sys
from datetime import datetime
from app.cli.display import (
    C, show_hitl_banner, show_table, show_info,
    show_success, show_error, show_warning
)
from app.core.logger import get_logger

logger = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def prompt_approval(
    task_type:   str,
    tender_id:   str,
    data:        dict,
    reviewer_id: str = "cli_user",
    skip_hitl:   bool = False,
) -> dict:
    """
    Interactively blocks the pipeline and presents the HITL review.

    Args:
        task_type   : One of QUERY_APPROVAL | MEETING_REVIEW |
                      POST_QUERY_APPROVAL | CORRIGENDUM_REVIEW | PLAN_REVIEW
        tender_id   : The tender being processed
        data        : The stage output dict (varies by type)
        reviewer_id : Who is reviewing (defaults to cli_user)
        skip_hitl   : Auto-approve (for --skip-hitl flag in testing)

    Returns:
        dict: {
            "approved": bool,
            "reviewer_id": str,
            "note": str,
            "timestamp": str,
        }
    """
    if skip_hitl:
        logger.info(f"[HITL] Auto-approved {task_type} (--skip-hitl flag active)")
        return _result(True, reviewer_id, "Auto-approved via --skip-hitl")

    show_hitl_banner(task_type)

    # Dispatch to the correct display handler
    handler = _HANDLERS.get(task_type, _generic_handler)
    handler(tender_id, data)

    # Main interaction loop
    return _interaction_loop(task_type, tender_id, data, reviewer_id)


# ─────────────────────────────────────────────────────────────────────────────
# INTERACTION LOOP
# ─────────────────────────────────────────────────────────────────────────────

def _interaction_loop(task_type, tender_id, data, reviewer_id) -> dict:
    """Core input loop — keeps asking until valid input."""
    options = "[A]pprove  [R]eject  [V]iew Details  [J]SON Dump  [Q]uit Pipeline"
    while True:
        print(f"\n{C.BOLD}{options}{C.RESET}")
        try:
            choice = input(f"  {C.CYAN}Your decision [{C.BOLD}A/R/V/J/Q{C.RESET}{C.CYAN}]: {C.RESET}").strip().upper()
        except (KeyboardInterrupt, EOFError):
            print()
            show_warning("Pipeline interrupted by user.")
            sys.exit(1)

        if choice in ("A", "APPROVE"):
            note = input(f"  {C.DIM}Optional note (press Enter to skip): {C.RESET}").strip()
            
            from_email = None
            to_email   = None
            
            if task_type in ("QUERY_APPROVAL", "POST_QUERY_APPROVAL"):
                from app.core.config import settings
                
                # Prompt for Sender (From)
                def_from = data.get("from_email") or settings.DEFAULT_FROM_EMAIL
                from_email = input(f"  {C.CYAN}Sender email (Enter for {def_from}): {C.RESET}").strip()
                if not from_email:
                    from_email = def_from
                
                # Prompt for Recipient (To)
                def_to = data.get("to_email") or settings.DEFAULT_TO_EMAIL
                to_email = input(f"  {C.CYAN}Recipient email (Enter for {def_to}): {C.RESET}").strip()
                if not to_email:
                    to_email = def_to
            
            show_success(f"{task_type} APPROVED by {reviewer_id}")
            return _result(
                approved        = True, 
                reviewer_id     = reviewer_id, 
                note            = note or "Approved", 
                recipient_email = to_email,
                sender_email    = from_email
            )

        elif choice in ("R", "REJECT"):
            note = input(f"  {C.RED}Rejection reason (required): {C.RESET}").strip()
            if not note:
                show_warning("Please provide a rejection reason.")
                continue
            show_error(f"{task_type} REJECTED by {reviewer_id}")
            return _result(False, reviewer_id, note)

        elif choice in ("V", "VIEW"):
            _view_details(task_type, data)

        elif choice in ("J", "JSON"):
            _dump_json(data)

        elif choice in ("Q", "QUIT"):
            show_warning("Pipeline aborted by user at HITL gate.")
            sys.exit(0)

        else:
            show_warning(f"Invalid input '{choice}'. Use A / R / V / J / Q.")


def _result(approved: bool, reviewer_id: str, note: str, recipient_email: str = None, sender_email: str = None) -> dict:
    return {
        "approved":        approved,
        "reviewer_id":     reviewer_id,
        "note":            note,
        "recipient_email": recipient_email,
        "sender_email":    sender_email,
        "timestamp":       datetime.now().isoformat(),
    }


def _dump_json(data: dict):
    """Pretty-print the raw stage output."""
    print(f"\n{C.DIM}{'─' * 62}{C.RESET}")
    print(json.dumps(data, indent=2, default=str)[:4000])  # cap at 4k chars
    if len(json.dumps(data, default=str)) > 4000:
        print(f"\n{C.DIM}... (truncated — full data in outputs/ JSON file){C.RESET}")
    print(f"{C.DIM}{'─' * 62}{C.RESET}")


def _view_details(task_type: str, data: dict):
    """Show expanded view depending on task type."""
    handler = _DETAIL_HANDLERS.get(task_type, _generic_detail)
    handler(data)


# ─────────────────────────────────────────────────────────────────────────────
# STAGE-SPECIFIC DISPLAY HANDLERS (summary view)
# ─────────────────────────────────────────────────────────────────────────────

def _query_approval_handler(tender_id: str, data: dict):
    output = data.get("output", data)
    queries = output.get("queries_generated", [])
    gaps    = output.get("gaps_identified", [])
    risk    = output.get("risk_level", "UNKNOWN")

    print(f"  Tender ID   : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Risk Level  : {C.BOLD}{_risk_color(risk)}{risk}{C.RESET}")
    print(f"  Gaps Found  : {len(gaps)}")
    print(f"  Queries     : {len(queries)}\n")

    if queries:
        rows = [
            (i+1, q.get("priority",""), q.get("category",""), q.get("question","")[:70])
            for i, q in enumerate(queries[:10])
        ]
        show_table(["#", "Priority", "Category", "Question (preview)"], rows,
                   title=f"Top {min(10, len(queries))} Queries (of {len(queries)})")
    
    if len(queries) > 10:
        show_info(f"+ {len(queries) - 10} more queries. Press [V] to see all or [J] for full JSON.")


def _query_approval_detail(data: dict):
    output = data.get("output", data)
    queries = output.get("queries_generated", [])
    gaps    = output.get("gaps_identified", [])

    if gaps:
        rows = [(g.get("gap_type",""), g.get("severity",""), g.get("tender_requires","")[:40],
                 g.get("company_has","")[:40]) for g in gaps]
        show_table(["Gap Type", "Severity", "Tender Requires", "Company Has"], rows, title="All Gaps")

    if queries:
        rows = [(i+1, q.get("priority",""), q.get("category",""), q.get("question",""))
                for i, q in enumerate(queries)]
        show_table(["#", "Priority", "Category", "Full Question"], rows, title="All Queries")


def _meeting_review_handler(tender_id: str, data: dict):
    # MeetingAgent returns results inside an 'analysis' key
    analysis = data.get("analysis", {})
    resolved   = analysis.get("resolved_queries",   [])
    unresolved = analysis.get("unresolved_queries", [])
    new_items  = analysis.get("new_queries",        [])
    decisions  = analysis.get("key_decisions",      [])

    print(f"  Tender ID        : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Resolved Queries : {C.GREEN}{len(resolved)}{C.RESET}")
    print(f"  Unresolved       : {C.YELLOW}{len(unresolved)}{C.RESET}")
    print(f"  New Queries      : {C.CYAN}{len(new_items)}{C.RESET}")
    print(f"  Key Decisions    : {C.BOLD}{len(decisions)}{C.RESET}\n")

    if new_items:
        rows = [(q.get("question","")[:80], q.get("priority","n/a")) for q in new_items[:5]]
        show_table(["New Question from Meeting", "Priority"], rows, title="New Insights")


def _meeting_review_detail(data: dict):
    output = data.get("output", data)
    for key in ("resolved_queries", "unresolved_queries", "new_insights"):
        items = output.get(key, [])
        if items:
            rows = [(i+1, str(item)[:100]) for i, item in enumerate(items)]
            show_table(["#", "Item"], rows, title=key.replace("_", " ").title())


def _post_query_handler(tender_id: str, data: dict):
    output = data.get("output", data)
    refined    = output.get("refined_queries", [])
    new_q      = output.get("new_queries",     [])
    email_subj = output.get("email_subject",   "(not set)")

    print(f"  Tender ID       : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Refined Queries : {len(refined)}")
    print(f"  New Queries     : {len(new_q)}")
    print(f"  Email Subject   : {C.CYAN}{email_subj}{C.RESET}\n")

    if refined:
        rows = [(q.get("priority",""), q.get("question","")[:80]) for q in refined[:8]]
        show_table(["Priority", "Question (preview)"], rows, title="Refined Queries")


def _post_query_detail(data: dict):
    output = data.get("output", data)
    body = output.get("email_body", "")
    if body:
        print(f"\n{C.BOLD}Email Draft:{C.RESET}")
        print(f"{C.DIM}{'─' * 60}{C.RESET}")
        print(body[:2000])
        print(f"{C.DIM}{'─' * 60}{C.RESET}")
    _post_query_handler(output.get("tender_id",""), data)


def _corrigendum_review_handler(tender_id: str, data: dict):
    changes = data.get("changes", [])
    n_total    = len(changes)
    n_critical = sum(1 for c in changes if c.get("severity") == "CRITICAL")
    n_minor    = sum(1 for c in changes if c.get("severity") == "MINOR")
    n_modified = sum(1 for c in changes if c.get("change_type") == "MODIFIED")
    n_added    = sum(1 for c in changes if c.get("change_type") == "ADDED")
    n_removed  = sum(1 for c in changes if c.get("change_type") == "REMOVED")

    print(f"  Tender ID   : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Total Changes  : {C.BOLD}{n_total}{C.RESET}")
    print(f"  {C.RED}CRITICAL{C.RESET}       : {n_critical}   "
          f"{C.YELLOW}MINOR{C.RESET}: {n_minor}")
    print(f"  Modified: {n_modified}  Added: {n_added}  Removed: {n_removed}\n")

    # Show CRITICAL changes prominently
    critical = [c for c in changes if c.get("severity") == "CRITICAL"][:8]
    if critical:
        rows = [
            (
                f"{C.RED}{c.get('clause','')[:35]}{C.RESET}",
                c.get("change_type",""),
                c.get("summary","")[:55],
            )
            for c in critical
        ]
        show_table(["Clause", "Type", "Summary"], rows,
                   title=f"⚠️  CRITICAL Changes (showing {len(critical)} of {n_critical})")


def _corrigendum_review_detail(data: dict):
    changes = data.get("changes", [])
    rows = [
        (
            c.get("severity",""),
            c.get("change_type",""),
            c.get("clause","")[:30],
            c.get("summary","")[:60],
        )
        for c in changes
    ]
    show_table(["Severity", "Type", "Clause", "Summary"], rows, title="All Changes")


def _plan_review_handler(tender_id: str, data: dict):
    output = data.get("output", data)
    checklist  = output.get("checklist",  [])
    milestones = output.get("milestones", [])
    mandatory  = [c for c in checklist if c.get("mandatory")]

    print(f"  Tender ID          : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Checklist Items    : {len(checklist)}  (Mandatory: {len(mandatory)})")
    print(f"  Milestones         : {len(milestones)}\n")

    if milestones:
        rows = [(m.get("days_before_deadline",""), m.get("milestone","")[:55],
                 m.get("responsible","")) for m in milestones[:8]]
        show_table(["Days Before Deadline", "Milestone", "Owner"], rows, title="Key Milestones")


def _plan_review_detail(data: dict):
    output = data.get("output", data)
    checklist = output.get("checklist", [])
    rows = [(c.get("category",""), "✅" if c.get("mandatory") else "○",
             c.get("document","")[:50], c.get("assigned_to","")) for c in checklist]
    show_table(["Category", "Mandatory", "Document", "Owner"], rows, title="Full Document Checklist")


def _bid_review_handler(tender_id: str, data: dict):
    tq = data.get("tq_package", {})
    pq = data.get("pq_package", {})
    compliance = tq.get("compliance_matrix", [])
    boq        = pq.get("boq", [])
    payment    = pq.get("payment_schedule", [])
    compliant  = sum(1 for c in compliance if c.get("status") == "COMPLIANT")

    print(f"  Tender ID           : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  TQ Compliance Items : {compliant}/{len(compliance)} COMPLIANT")
    print(f"  Methodology Phases  : {len(tq.get('methodology', []))}")
    print(f"  Team Members        : {len(tq.get('team_composition', []))}")
    print(f"  BOQ Line Items      : {len(boq)}")
    print(f"  Total Bid Value     : {C.BOLD}{C.GREEN}{pq.get('total_bid_value','N/A')}{C.RESET}")
    print(f"  Bid Validity        : {pq.get('bid_validity_days', 180)} days\n")

    if payment:
        rows = [(p.get("milestone","")[:40], f"{p.get('percentage',0)}%",
                 p.get("trigger","")[:35]) for p in payment]
        show_table(["Milestone", "Payment %", "Trigger"], rows, title="Payment Schedule")


def _bid_review_detail(data: dict):
    tq = data.get("tq_package", {})
    pq = data.get("pq_package", {})
    compliance = tq.get("compliance_matrix", [])
    boq        = pq.get("boq", [])

    if compliance:
        rows = [(c.get("requirement","")[:45], c.get("our_response","")[:40],
                 c.get("status","")) for c in compliance]
        show_table(["Requirement", "Our Response", "Status"], rows, title="TQ Compliance Matrix")

    if boq:
        rows = [(b.get("sl_no",""), b.get("item_description","")[:40],
                 b.get("category",""), b.get("quantity",""),
                 b.get("unit",""), b.get("total_price_inr","N/A")) for b in boq]
        show_table(["#", "Item", "Category", "Qty", "Unit", "Total (INR)"], rows, title="BOQ")



def _generic_handler(tender_id: str, data: dict):
    print(f"  Tender: {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Data keys: {list(data.keys())}\n")


def _eligibility_approval_handler(tender_id: str, data: dict):
    report = data.get("report", data.get("output", data))
    status = report.get("overall_status", "UNKNOWN")
    score  = report.get("eligibility_score", 0)
    rec    = report.get("recommendation", "UNKNOWN")
    passed = report.get("passed_criteria", [])
    failed = report.get("failed_criteria", [])
    discrepancies = report.get("discrepancies", [])
    missing       = report.get("missing_documents", [])

    # Color-code the score
    if score >= 80:
        score_color = C.GREEN
    elif score >= 60:
        score_color = C.YELLOW
    else:
        score_color = C.RED

    status_color = C.GREEN if status == "ELIGIBLE" else (C.YELLOW if "CONDITIONAL" in status else C.RED)

    print(f"  Tender ID          : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Eligibility Status : {C.BOLD}{status_color}{status}{C.RESET}")
    print(f"  Eligibility Score  : {C.BOLD}{score_color}{score}%{C.RESET}")
    print(f"  Recommendation     : {C.BOLD}{rec}{C.RESET}")
    print(f"  Passed Criteria    : {C.GREEN}{len(passed)}{C.RESET}")
    print(f"  Failed Criteria    : {C.RED}{len(failed)}{C.RESET}")
    print(f"  Discrepancies      : {C.YELLOW}{len(discrepancies)}{C.RESET}")
    print(f"  Missing Documents  : {len(missing)}\n")

    # Show failed criteria in RED
    if failed:
        rows = [
            (f"{C.RED}{f.get('criterion','')[:45]}{C.RESET}",
             f.get("severity",""),
             f.get("note","")[:40])
            for f in failed[:6]
        ]
        show_table(["Failed Criterion", "Severity", "Note"], rows,
                   title=f"❌  Failed Eligibility Checks ({len(failed)} total)")

    # Show critical discrepancies
    critical_disc = [d for d in discrepancies if d.get("severity") == "CRITICAL"]
    if critical_disc:
        rows = [(d.get("field","")[:25], d.get("tender_requires","")[:30],
                 d.get("bid_states","")[:30], d.get("flag","")) for d in critical_disc[:5]]
        show_table(["Field", "Tender Requires", "Bid States", "Flag"], rows,
                   title=f"⚠️   CRITICAL Discrepancies")

    # LLM assessment
    assessment = report.get("llm_assessment", "")
    if assessment:
        print(f"\n  {C.DIM}LLM Assessment: {assessment[:200]}{C.RESET}\n")


def _eligibility_approval_detail(data: dict):
    report = data.get("report", data.get("output", data))
    passed = report.get("passed_criteria", [])
    failed = report.get("failed_criteria", [])
    discrepancies = report.get("discrepancies", [])
    missing       = report.get("missing_documents", [])

    if passed:
        rows = [(p.get("criterion","")[:50], p.get("value","")[:40], p.get("severity",""))
                for p in passed]
        show_table(["Criterion", "Value Found", "Severity"], rows, title="✅  Passed Criteria")

    if failed:
        rows = [(f.get("criterion","")[:50], f.get("value","")[:40], f.get("severity",""),
                 f.get("note","")[:40]) for f in failed]
        show_table(["Criterion", "Value", "Severity", "Note"], rows, title="❌  Failed Criteria")

    if discrepancies:
        rows = [(d.get("field","")[:25], d.get("tender_requires","")[:30],
                 d.get("bid_states","")[:30], d.get("severity",""),
                 d.get("flag","")) for d in discrepancies]
        show_table(["Field", "Required", "Bid States", "Severity", "Flag"], rows,
                   title="Discrepancies")

    if missing:
        rows = [(i+1, doc) for i, doc in enumerate(missing)]
        show_table(["#", "Missing Document"], rows, title="Missing Documents")


def _generic_detail(data: dict):
    _dump_json(data)


def _risk_color(risk: str) -> str:
    return {
        "HIGH":   C.RED,
        "MEDIUM": C.YELLOW,
        "LOW":    C.GREEN,
    }.get(risk.upper(), C.RESET)


def _score_validation_handler(tender_id: str, data: dict):
    sc = data.get("scorecard", data.get("output", data))
    quality_score  = sc.get("quality_score", 0)
    qcbs_contrib   = sc.get("qcbs_quality_contribution", 0)
    grade          = sc.get("grade", "?")
    dims           = sc.get("dimension_scores", [])
    strengths      = sc.get("strengths", [])
    weaknesses     = sc.get("weaknesses", [])

    # Color-code grade
    grade_color = {"A": C.GREEN, "B": C.CYAN, "C": C.YELLOW, "D": C.RED}.get(grade, C.RESET)
    score_color = C.GREEN if quality_score >= 70 else (C.YELLOW if quality_score >= 55 else C.RED)

    print(f"  Tender ID          : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Quality Score      : {C.BOLD}{score_color}{quality_score}/100{C.RESET}")
    print(f"  QCBS Contribution  : {C.BOLD}{qcbs_contrib}/70{C.RESET} (×0.70 weight)")
    print(f"  Grade              : {C.BOLD}{grade_color}{grade}{C.RESET}")
    print(f"  Assessment         : {sc.get('overall_assessment','N/A')[:120]}\n")

    if dims:
        rows = [
            (d.get("name","")[:38], d.get("awarded_score",0),
             d.get("max_score",0), f"{d.get('percentage',0):.1f}%",
             d.get("justification","")[:45])
            for d in dims
        ]
        show_table(
            ["Dimension", "Score", "Max", "%", "Justification (preview)"],
            rows, title="QCBS Scorecard — 5 Dimensions"
        )

    if strengths:
        print(f"\n  {C.GREEN}Strengths:{C.RESET}")
        for s in strengths[:3]:
            print(f"    ✅ {s}")
    if weaknesses:
        print(f"\n  {C.YELLOW}Weaknesses:{C.RESET}")
        for w in weaknesses[:3]:
            print(f"    ⚠️  {w}")
    print()


def _score_validation_detail(data: dict):
    sc = data.get("scorecard", data.get("output", data))
    dims = sc.get("dimension_scores", [])
    if dims:
        rows = [
            (d.get("name","")[:35], d.get("awarded_score",0), d.get("max_score",0),
             d.get("justification","")[:50],
             ", ".join(d.get("gaps", []))[:40] or "None")
            for d in dims
        ]
        show_table(
            ["Dimension", "Score", "Max", "Justification", "Gaps"],
            rows, title="Full QCBS Scorecard"
        )


def _financial_review_handler(tender_id: str, data: dict):
    sc   = data.get("scorecard", data.get("output", data))
    pm   = sc.get("price_matrix", {})
    fin  = sc.get("financial_score", 0)
    qfin = sc.get("qcbs_financial_contribution", 0)
    prev = sc.get("qcbs_preview", {})
    combined = prev.get("combined_score", 0)

    fin_color  = C.GREEN if fin >= 90 else (C.YELLOW if fin >= 70 else C.RED)
    comb_color = C.GREEN if combined >= 70 else (C.YELLOW if combined >= 55 else C.RED)

    print(f"  Tender ID            : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Total Bid Value      : Rs. {sc.get('total_bid_cr', 'N/A')} Crores")
    print(f"  Budget Ceiling       : Rs. 25.0 Crores")
    print(f"  Budget Utilized      : {sc.get('budget_utilization_pct', 0):.1f}%")
    print(f"  Savings              : {C.GREEN}Rs. {sc.get('savings_cr', 0):.2f} Crores{C.RESET}")
    print(f"  Financial Score      : {C.BOLD}{fin_color}{fin}/100{C.RESET} (×0.30 = {qfin}/30)")
    print(f"  Quality Score (S9)   : {prev.get('quality_contribution', 0)}/70")
    print(f"  QCBS Preview         : {C.BOLD}{comb_color}{combined}/100{C.RESET}\n")

    cats = pm.get("categories", [])
    if cats:
        rows = [
            (c["category"], f"Rs. {c['bid_amount_cr']:.2f} Cr",
             f"{c['pct_of_total_bid']:.1f}%",
             c["verdict"], c.get("note", "")[:35])
            for c in cats
        ]
        show_table(["Category", "Bid Amount", "% Total", "Verdict", "Note"], rows,
                   title="Price Matrix — Category Breakdown")

    assess = pm.get("llm_assessment", "")
    if assess:
        print(f"  {C.DIM}Assessment: {assess[:180]}{C.RESET}\n")


def _financial_review_detail(data: dict):
    sc  = data.get("scorecard", data.get("output", data))
    pm  = sc.get("price_matrix", {})
    cats = pm.get("categories", [])

    if cats:
        rows = [
            (c["category"], f"Rs. {c['bid_amount_cr']:.2f} Cr",
             f"{c['pct_of_total_bid']:.1f}%", f"{c['pct_of_budget']:.1f}%",
             c.get("reasonableness_score", 0), c["verdict"], c.get("note", "")[:40])
            for c in cats
        ]
        show_table(
            ["Category", "Amount", "% Bid", "% Budget", "Score", "Verdict", "Note"],
            rows, title="Detailed Price Matrix"
        )

    risks = pm.get("financial_risks", [])
    if risks:
        print(f"\n  {C.YELLOW}Financial Risks:{C.RESET}")
        for r in risks: print(f"    ⚠️  {r}")
    strengths = pm.get("financial_strengths", [])
    if strengths:
        print(f"\n  {C.GREEN}Financial Strengths:{C.RESET}")
        for s in strengths: print(f"    ✅ {s}")
    print()


def _final_decision_handler(tender_id: str, data: dict):
    report = data.get("report", data.get("output", data))
    final   = report.get("final_qcbs_score", 0)
    method  = report.get("evaluation_method", "QCBS")
    dec     = report.get("award_decision", "UNKNOWN")
    conf    = report.get("decision_confidence", "N/A")
    qc      = report.get("quality_contribution", 0)
    fc      = report.get("financial_contribution", 0)
    qs      = report.get("quality_score", 0)
    fs      = report.get("financial_score", 0)
    conds   = report.get("conditions", [])
    risks   = report.get("risk_flags", [])
    steps   = report.get("next_steps", [])

    dec_color = {
        "AWARD": C.GREEN, "CONDITIONAL_AWARD": C.YELLOW,
        "SHORTLIST": C.CYAN, "REJECT": C.RED,
    }.get(dec, C.RESET)
    score_color = C.GREEN if final >= 70 else (C.YELLOW if final >= 55 else C.RED)

    print(f"\n  {'='*55}")
    print(f"  FINAL {method} SCORE : {C.BOLD}{score_color}{final}/100{C.RESET}")
    print(f"  AWARD DECISION      : {C.BOLD}{dec_color}{dec}{C.RESET}")
    print(f"  CONFIDENCE          : {conf}")
    print(f"  {'='*55}")
    print(f"  Tender ID           : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Quality  {qs}/100 ×0.70 : {qc}/70")
    print(f"  Financial {fs}/100 ×0.30: {fc}/30")
    print(f"  {'─'*40}")
    print(f"  Final Score         : {C.BOLD}{score_color}{final}/100{C.RESET}\n")

    narrative = report.get("award_narrative", "")
    if narrative:
        print(f"  {C.BOLD}Award Narrative:{C.RESET}")
        print(f"  {C.DIM}{narrative[:400]}{C.RESET}\n")

    if conds:
        print(f"  {C.YELLOW}Conditions:{C.RESET}")
        for c in conds: print(f"    ⚠️  {c}")
        print()
    if risks:
        print(f"  {C.RED}Risk Flags:{C.RESET}")
        for r in risks[:3]: print(f"    🚩 {r}")
        print()
    if steps:
        print(f"  {C.CYAN}Next Steps:{C.RESET}")
        for i, s in enumerate(steps[:4], 1): print(f"    {i}. {s}")
        print()


def _final_decision_detail(data: dict):
    report = data.get("report", data.get("output", data))
    conds  = report.get("conditions", [])
    risks  = report.get("risk_flags", [])
    steps  = report.get("next_steps", [])
    narrative = report.get("award_narrative", "")

    if narrative:
        print(f"\n{C.BOLD}Full Award Narrative:{C.RESET}")
        print(f"{C.DIM}{'─'*60}{C.RESET}")
        print(narrative)
        print(f"{C.DIM}{'─'*60}{C.RESET}")
    if conds:
        rows = [(i+1, c) for i, c in enumerate(conds)]
        show_table(["#", "Condition"], rows, title="Attached Conditions")
    if risks:
        rows = [(i+1, r) for i, r in enumerate(risks)]
        show_table(["#", "Risk Flag"], rows, title="Risk Flags")
    if steps:
        rows = [(i+1, s) for i, s in enumerate(steps)]
        show_table(["#", "Next Step"], rows, title="Next Steps")


def _reflection_review_handler(tender_id: str, data: dict):
    report = data.get("report", data.get("output", data))
    total   = report.get("total_rules", 0)
    passed  = report.get("passed", 0)
    failed  = report.get("failed", 0)
    crits   = report.get("critical_failures", [])
    warns   = report.get("warning_flags", [])
    is_clean = report.get("is_clean", False)
    scores  = report.get("validated_scores", {})

    clean_color = C.GREEN if is_clean else C.RED
    clean_label = "✅ CLEAN" if is_clean else "❌ ISSUES DETECTED"

    print(f"\n  {'='*55}")
    print(f"  REFLECTION STATUS : {C.BOLD}{clean_color}{clean_label}{C.RESET}")
    print(f"  {'='*55}")
    print(f"  Tender ID         : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Total Rules       : {total}")
    print(f"  Passed            : {C.GREEN}{passed}{C.RESET}")
    print(f"  Failed            : {C.RED if failed else C.GREEN}{failed}{C.RESET}")
    print(f"  Critical Failures : {C.RED}{len(crits)}{C.RESET}")
    print(f"  Warnings          : {C.YELLOW}{len(warns)}{C.RESET}\n")

    # Show critical failures prominently
    if crits:
        rows = [
            (f"{C.RED}{c['rule_id']}{C.RESET}",
             c["name"][:35],
             c["expected"][:20],
             c["actual"][:20],
             c["message"][:40])
            for c in crits[:10]
        ]
        show_table(
            ["Rule", "Check", "Expected", "Actual", "Message"],
            rows,
            title=f"❌  CRITICAL Failures ({len(crits)} total)"
        )

    # Show warnings
    if warns:
        rows = [
            (f"{C.YELLOW}{w['rule_id']}{C.RESET}",
             w["name"][:35],
             w["message"][:55])
            for w in warns[:8]
        ]
        show_table(
            ["Rule", "Check", "Message"],
            rows,
            title=f"⚠️   Warnings ({len(warns)} total)"
        )

    # Show validated scores
    if scores:
        qs = scores.get("quality_score", 0)
        fs = scores.get("financial_score", 0)
        qc = scores.get("quality_contribution", 0)
        fc = scores.get("financial_contribution", 0)
        final = scores.get("final_qcbs_score", 0)
        dec   = scores.get("award_decision", "?")
        grade = scores.get("grade", "?")

        dec_color = {
            "AWARD": C.GREEN, "CONDITIONAL_AWARD": C.YELLOW,
            "SHORTLIST": C.CYAN, "REJECT": C.RED,
        }.get(dec, C.RESET)

        print(f"\n  {C.BOLD}Validated Scores (recomputed):{C.RESET}")
        print(f"  {'─'*40}")
        print(f"  Quality  {qs}/100 ×0.70 = {qc}/70  [Grade: {grade}]")
        print(f"  Financial {fs}/100 ×0.30 = {fc}/30")
        print(f"  {'─'*40}")
        print(f"  Final QCBS        : {C.BOLD}{final}/100{C.RESET}")
        print(f"  Award Decision    : {C.BOLD}{dec_color}{dec}{C.RESET}")
        print()


def _reflection_review_detail(data: dict):
    report = data.get("report", data.get("output", data))
    all_results = report.get("all_results", [])

    if all_results:
        rows = [
            (r["rule_id"],
             "✅" if r["passed"] else ("❌" if r["severity"] == "CRITICAL" else "⚠️"),
             r["name"][:30],
             r["severity"],
             r["expected"][:20],
             r["actual"][:20])
            for r in all_results
        ]
        show_table(
            ["Rule", "Status", "Check", "Severity", "Expected", "Actual"],
            rows,
            title=f"All Rules ({len(all_results)} total)"
        )


def _final_report_handler(tender_id: str, data: dict):
    summary = data.get("report_summary", data)
    final_score = summary.get("final_qcbs_score", 0)
    decision = summary.get("award_decision", "UNKNOWN")
    html_path = data.get("html_report_path", "N/A")
    pdf_path = data.get("pdf_report_path", "N/A")
    is_clean = summary.get("is_clean", False)
    
    clean_color = C.GREEN if is_clean else C.YELLOW
    clean_label = "CLEAN" if is_clean else "ISSUES DETECTED"
    
    dec_color = {
        "AWARD": C.GREEN, "CONDITIONAL_AWARD": C.YELLOW,
        "SHORTLIST": C.CYAN, "REJECT": C.RED,
    }.get(decision, C.RESET)

    print(f"\n  {'='*55}")
    print(f"  🏁 FINAL EVALUATION REPORT FOR {C.BOLD}{tender_id}{C.RESET}")
    print(f"  {'='*55}")
    print(f"  Final QCBS Score : {C.BOLD}{final_score}/100{C.RESET}")
    print(f"  Award Decision   : {C.BOLD}{dec_color}{decision}{C.RESET}")
    print(f"  Safety Checklist : {C.BOLD}{clean_color}{clean_label}{C.RESET}")
    print(f"  HTML Report      : {C.CYAN}{html_path}{C.RESET}")
    if pdf_path != "N/A":
        print(f"  PDF Report       : {C.GREEN}{pdf_path}{C.RESET}")
    print(f"  {'─'*55}")
    print(f"  {C.YELLOW}Please review the generated report files before approval.{C.RESET}\n")



def _score_validation_handler(tender_id, data):
    scorecard = data.get("scorecard", data.get("output", data))
    quality   = scorecard.get("quality_score", 0)
    max_q     = scorecard.get("quality_score_max", 100)
    contrib   = scorecard.get("qcbs_quality_contribution", 0)
    grade     = scorecard.get("grade", "N/A")
    dims      = scorecard.get("dimension_scores", [])

    print(f"\n  {'='*55}")
    print(f"  🏢 TECHNICAL EVALUATION COMPLETE - QCBS SCORING")
    print(f"  {'='*55}")
    print(f"  Tender ID   : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Quality     : {C.BOLD}{C.GREEN if quality >= 70 else C.YELLOW}{quality}/{max_q}{C.RESET} pts")
    print(f"  QCBS Contrib: {C.BOLD}{contrib}/70{C.RESET} (70% weight)")
    print(f"  Grade       : {C.BOLD}{grade}{C.RESET}")
    print(f"  {'─'*55}")

    if dims:
        print(f"  {C.BOLD}Dimension Scores:{C.RESET}")
        for d in dims:
            name    = d.get("name", d.get("id", "Unknown"))
            awarded = d.get("awarded_score", 0)
            mx      = d.get("max_score", 0)
            pct     = d.get("percentage", 0)
            print(f"  - {name:<35}: {C.BOLD}{awarded}/{mx}{C.RESET} ({pct}%)")
    
    print(f"\n  {C.YELLOW}Please review the technical scorecard and justifications below.{C.RESET}\n")


def _score_validation_detail(data):
    scorecard = data.get("scorecard", data.get("output", data))
    dims      = scorecard.get("dimension_scores", [])
    strengths = scorecard.get("strengths", [])
    weaknesses = scorecard.get("weaknesses", [])
    assessment = scorecard.get("overall_assessment", "")

    if assessment:
        print(f"\n{C.BOLD}Overall Technical Assessment:{C.RESET}")
        print(f"{C.DIM}{'─'*60}{C.RESET}")
        print(assessment)
        print(f"{C.DIM}{'─'*60}{C.RESET}")

    if dims:
        rows = []
        for d in dims:
            rows.append((
                d.get("name", d.get("id")),
                f"{d.get('awarded_score')}/{d.get('max_score')}",
                d.get("justification", "")[:80] + "..."
            ))
        show_table(["Dimension", "Score", "Justification"], rows, title="Detailed Dimension Scoring")

    if strengths:
        print(f"\n  {C.GREEN}{C.BOLD}Strengths:{C.RESET}")
        for s in strengths: print(f"  ✅ {s}")
    
    if weaknesses:
        print(f"\n  {C.RED}{C.BOLD}Weaknesses:{C.RESET}")
        for w in weaknesses: print(f"  ⚠️  {w}")
    print()


def _final_report_detail(data: dict):
    summary = data.get("report_summary", data)
    print(f"\n  {C.BOLD}Report Summary Details:{C.RESET}")
    for k, v in summary.items():
        if k != "full_html":
            print(f"  - {k:<20}: {v}")


# ─────────────────────────────────────────────────────────────────────────────
# HANDLER REGISTRY
# ─────────────────────────────────────────────────────────────────────────────


def _tender_validation_handler(tender_id, data):
    summary = data.get("extracted", data)
    print(f"\n  {'='*55}")
    print(f"  🏢 TENDER INGESTION COMPLETE - VALIDATE SUMMARY")
    print(f"  {'='*55}")
    print(f"  Tender ID   : {C.BOLD}{tender_id}{C.RESET}")
    print(f"  Title       : {C.BOLD}{summary.get('title', 'N/A')}{C.RESET}")
    print(f"  Budget      : {summary.get('budget_value', 'N/A')}")
    print(f"  Method      : {summary.get('evaluation_method', 'QCBS')}")
    print(f"  Deadline    : {summary.get('submission_deadline', 'N/A')}")
    print(f"  {'─'*55}")
    print(f"  {C.YELLOW}Please confirm the extracted metadata is accurate before proceeding.{C.RESET}\n")


def _tender_validation_detail(data):
    summary = data.get("extracted", data)
    print(f"\n  {C.BOLD}Full Extracted Metadata:{C.RESET}")
    for k, v in summary.items():
        print(f"  - {k:<20}: {v}")


_HANDLERS = {
    "QUERY_APPROVAL":          _query_approval_handler,
    "MEETING_REVIEW":          _meeting_review_handler,
    "POST_QUERY_APPROVAL":     _post_query_handler,
    "CORRIGENDUM_REVIEW":      _corrigendum_review_handler,
    "PLAN_REVIEW":             _plan_review_handler,
    "BID_REVIEW":              _bid_review_handler,
    "ELIGIBILITY_APPROVAL":    _eligibility_approval_handler,
    "SCORE_VALIDATION":        _score_validation_handler,
    "FINANCIAL_REVIEW":        _financial_review_handler,
    "FINAL_DECISION_APPROVAL": _final_decision_handler,
    "REFLECTION_REVIEW":       _reflection_review_handler,
    "FINAL_REPORT_APPROVAL":   _final_report_handler,
    "VALIDATE_SUMMARY":        _tender_validation_handler,
}

_DETAIL_HANDLERS = {
    "QUERY_APPROVAL":          _query_approval_detail,
    "MEETING_REVIEW":          _meeting_review_detail,
    "POST_QUERY_APPROVAL":     _post_query_detail,
    "CORRIGENDUM_REVIEW":      _corrigendum_review_detail,
    "PLAN_REVIEW":             _plan_review_detail,
    "BID_REVIEW":              _bid_review_detail,
    "ELIGIBILITY_APPROVAL":    _eligibility_approval_detail,
    "SCORE_VALIDATION":        _score_validation_detail,
    "FINANCIAL_REVIEW":        _financial_review_detail,
    "FINAL_DECISION_APPROVAL": _final_decision_detail,
    "REFLECTION_REVIEW":       _reflection_review_detail,
    "FINAL_REPORT_APPROVAL":   _final_report_detail,
    "VALIDATE_SUMMARY":        _tender_validation_detail,
}
