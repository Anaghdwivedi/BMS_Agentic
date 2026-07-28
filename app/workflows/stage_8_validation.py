"""
Stage 8 — Bid Opening & Eligibility Validation
================================================
Location: app/workflows/stage_8_validation.py

Orchestrates Phase 8:
  1. Load Stage 7 TQ + PQ packages from DB
  2. Run ValidationAgent (Rule Engine + LLM discrepancy check)
  3. MANDATORY HITL Gate (ELIGIBILITY_APPROVAL)
  4. Persist eligibility report to DB + JSON

Output file:
  outputs/{tender_id}/stage_8_eligibility_report.json
"""
import json
from app.agents.validation_agent import ValidationAgent
from app.core.database           import db
from app.core.constants          import STAGE_8, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger             import get_logger

logger = get_logger(__name__)


def stage_8_validation(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 8 — Eligibility Validation.

    Args:
        data (dict):
            tender_id (str): existing tender ID (Stage 7 must be completed)
        skip_hitl (bool): auto-approve HITL (testing only)

    Returns:
        dict: Stage status and eligibility report.
    """
    tender_id = data.get("tender_id")

    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id in input data."}

    logger.info(f"[S8] Starting Stage 8 for Tender {tender_id}")

    try:
        # ── 1. Load final approved tender summary (Stage 5 or Stage 1) ────────
        row5 = db.fetch(
            "SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?",
            tender_id
        )
        tender_summary = (
            json.loads(row5["updated_summary_json"]) if row5
            else db.fetch_stage1_summary(tender_id)
        )
        if not tender_summary:
            return {"status": STATUS_FAILED, "message": f"No tender summary found for {tender_id}."}

        # ── 2. Load Stage 6 plan (for mandatory document checklist) ───────────
        row6 = db.fetch(
            "SELECT plan_json FROM stage6_outputs WHERE tender_id = ?",
            tender_id
        )
        plan = json.loads(row6["plan_json"]) if row6 else {"checklist": [], "milestones": []}

        # ── 3. Load Stage 7 TQ + PQ packages ─────────────────────────────────
        row7 = db.fetch(
            "SELECT tq_json, pq_json FROM stage7_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row7:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 7 output not found for {tender_id}. Run Stage 7 first.",
            }
        tq_package = json.loads(row7["tq_json"])
        pq_package = json.loads(row7["pq_json"])
        logger.info(f"[S8] Loaded TQ ({len(tq_package)} sections) + PQ ({len(pq_package)} sections).")

        # ── 4. Run ValidationAgent ────────────────────────────────────────────
        agent  = ValidationAgent()
        result = agent.process(tender_id, tender_summary, plan, tq_package, pq_package)

        if result["status"] == STATUS_FAILED:
            return {
                "stage_number": 8, "stage": STAGE_8, "agent": agent.name,
                "status":       STATUS_FAILED,
                "message":      f"ValidationAgent failed: {result['message']}",
            }

        report = result["report"]

        # ── 5. Save intermediate report to JSON ───────────────────────────────
        db.save_json_output(tender_id, "stage_8_eligibility_report", report)
        logger.info(f"[S8] Eligibility report saved → outputs/{tender_id}/stage_8_eligibility_report.json")

        # ── 6. MANDATORY HITL — Eligibility approval gate ─────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "ELIGIBILITY_APPROVAL",
            tender_id   = tender_id,
            data        = {"report": report, "output": report},
            skip_hitl   = skip_hitl,
        )

        # Stamp HITL decision onto the report
        report["hitl_decision"] = "APPROVED" if decision["approved"] else "REJECTED"
        report["hitl_reviewer"] = decision["reviewer_id"]
        report["hitl_note"]     = decision.get("note", "")

        if not decision["approved"]:
            logger.warning(f"[S8] Eligibility REJECTED by {decision['reviewer_id']} — {decision['note']}")
            # Re-save with HITL decision stamped
            db.save_json_output(tender_id, "stage_8_eligibility_report", report)
            return {
                "stage_number":       8,
                "stage":              STAGE_8,
                "agent":              agent.name,
                "status":             STATUS_FAILED,
                "eligibility_status": report["overall_status"],
                "eligibility_score":  report["eligibility_score"],
                "report":             report,
                "hitl_required":      True,
                "message":            f"Eligibility rejected by {decision['reviewer_id']}: {decision['note']}",
            }

        # ── 7. Persist final approved report to DB ────────────────────────────
        db.save_json_output(tender_id, "stage_8_eligibility_report", report)
        db.execute(
            """INSERT OR REPLACE INTO stage8_outputs
               (tender_id, report_json, eligibility_status, eligibility_score,
                hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?)""",
            [
                tender_id,
                json.dumps(report),
                report["overall_status"],
                report["eligibility_score"],
                decision["reviewer_id"],
            ]
        )
        logger.info(
            f"[S8] Phase 8 COMPLETED for {tender_id} | "
            f"Status: {report['overall_status']} | Score: {report['eligibility_score']}%"
        )

        return {
            "stage_number":       8,
            "stage":              STAGE_8,
            "agent":              agent.name,
            "status":             STATUS_COMPLETED,
            "report":             report,
            "eligibility_status": report["overall_status"],
            "eligibility_score":  report["eligibility_score"],
            "recommendation":     report["recommendation"],
            "failed_count":       len(report["failed_criteria"]),
            "discrepancy_count":  len(report["discrepancies"]),
            "missing_doc_count":  len(report["missing_documents"]),
            "hitl_required":      True,
            "hitl_approved":      True,
            "message":            (
                f"Eligibility approved by {decision['reviewer_id']}. "
                f"Status: {report['overall_status']}. "
                f"Score: {report['eligibility_score']}%. "
                f"Recommendation: {report['recommendation']}."
            ),
            "output": {
                "report": f"outputs/{tender_id}/stage_8_eligibility_report.json",
            }
        }

    except Exception as e:
        logger.error(f"[S8] Exception in stage_8_validation: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 8 error: {e}"}
