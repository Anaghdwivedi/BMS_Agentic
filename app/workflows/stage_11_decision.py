"""
Stage 11 — Decision Engine (QCBS / L1 Final Score)
====================================================
Location: app/workflows/stage_11_decision.py

Orchestrates Phase 11:
  1. Load Stage 9 quality + Stage 10 financial from DB
  2. Load Stage 8 eligibility status
  3. Run DecisionAgent → final QCBS score + award decision
  4. CRITICAL HITL Gate (FINAL_DECISION_APPROVAL)
  5. Persist full decision report to DB + JSON

Output: outputs/{tender_id}/stage_11_decision_report.json
"""
import json
from app.agents.decision_agent import DecisionAgent
from app.core.database         import db
from app.core.constants        import (
    STAGE_11, STATUS_COMPLETED, STATUS_FAILED,
    EVAL_METHOD_QCBS,
)
from app.core.logger           import get_logger

logger = get_logger(__name__)


def stage_11_decision(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 11 — Decision Engine.

    Args:
        data (dict):
            tender_id (str): tender ID (Stages 9+10 must be completed)
            eval_method (str): 'QCBS' or 'L1' (default: QCBS)
        skip_hitl (bool): auto-approve (testing only)

    Returns:
        dict: Stage status, final score, award decision, full report.
    """
    tender_id   = data.get("tender_id")
    eval_method = data.get("eval_method", EVAL_METHOD_QCBS)

    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id."}

    logger.info(f"[S11] Starting Stage 11 for {tender_id} [Method: {eval_method}]")

    try:
        # ── 1. Load tender summary ─────────────────────────────────────────────
        row5 = db.fetch(
            "SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?",
            tender_id
        )
        tender_summary = (
            json.loads(row5["updated_summary_json"]) if row5
            else db.fetch_stage1_summary(tender_id) or {}
        )

        # ── 2. Load Stage 8 eligibility (respect HITL override) ──────────────
        row8 = db.fetch(
            "SELECT eligibility_status, eligibility_score, hitl_approved_by "
            "FROM stage8_outputs WHERE tender_id = ?",
            tender_id
        )
        # If approved by human, we treat as ELIGIBLE for the sake of the scoring engine
        if row8 and row8["hitl_approved_by"]:
            eligibility_status = "ELIGIBLE"
            logger.info(f"[S11] Eligibility status 'NOT_ELIGIBLE' overridden to 'ELIGIBLE' due to HITL approval.")
        else:
            eligibility_status = row8["eligibility_status"] if row8 else "ELIGIBLE"
        
        eligibility_score  = float(row8["eligibility_score"]) if row8 else 100.0

        # ── 3. Load Stage 9 quality score ─────────────────────────────────────
        row9 = db.fetch(
            "SELECT quality_score, qcbs_quality_contribution FROM stage9_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row9:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 9 (technical scoring) not found for {tender_id}.",
            }
        quality_score        = float(row9["quality_score"])
        quality_contribution = float(row9["qcbs_quality_contribution"])
        logger.info(f"[S11] Stage 9 | Quality: {quality_score}/100 | Contrib: {quality_contribution}/70")

        # ── 4. Load Stage 10 financial score ───────────────────────────────────
        row10 = db.fetch(
            "SELECT financial_score, qcbs_financial_contribution, score_json "
            "FROM stage10_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row10:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 10 (financial evaluation) not found for {tender_id}.",
            }
        financial_score        = float(row10["financial_score"])
        financial_contribution = float(row10["qcbs_financial_contribution"])
        s10_json               = json.loads(row10["score_json"])
        price_matrix           = s10_json.get("price_matrix", {})
        logger.info(
            f"[S11] Stage 10 | Financial: {financial_score}/100 | "
            f"Contrib: {financial_contribution}/30"
        )

        # ── 5. Run DecisionAgent ───────────────────────────────────────────────
        agent  = DecisionAgent()
        result = agent.process(
            tender_id              = tender_id,
            tender_summary         = tender_summary,
            quality_score          = quality_score,
            quality_contribution   = quality_contribution,
            financial_score        = financial_score,
            financial_contribution = financial_contribution,
            eligibility_status     = eligibility_status,
            eligibility_score      = eligibility_score,
            price_matrix           = price_matrix,
            eval_method            = eval_method,
        )

        if result["status"] == STATUS_FAILED:
            return {
                "stage_number": 11, "stage": STAGE_11, "agent": agent.name,
                "status":       STATUS_FAILED,
                "message":      f"DecisionAgent failed: {result['message']}",
            }

        report          = result["report"]
        final_score     = result["final_qcbs_score"]
        award_decision  = result["award_decision"]
        confidence      = result["decision_confidence"]

        # ── 6. Save intermediate report ────────────────────────────────────────
        db.save_json_output(tender_id, "stage_11_decision_report", report)
        logger.info(
            f"[S11] Report saved | Final: {final_score}/100 | "
            f"Decision: {award_decision} | Confidence: {confidence}"
        )

        # ── 7. CRITICAL HITL — Final Decision Approval ─────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "FINAL_DECISION_APPROVAL",
            tender_id   = tender_id,
            data        = {"report": report, "output": report},
            skip_hitl   = skip_hitl,
        )

        report["hitl_decision"] = "APPROVED" if decision["approved"] else "REJECTED"
        report["hitl_reviewer"] = decision["reviewer_id"]
        report["hitl_note"]     = decision.get("note", "")

        if not decision["approved"]:
            logger.warning(
                f"[S11] Decision REJECTED by {decision['reviewer_id']}: {decision['note']}"
            )
            db.save_json_output(tender_id, "stage_11_decision_report", report)
            return {
                "stage_number":   11, "stage": STAGE_11, "agent": agent.name,
                "status":         STATUS_FAILED,
                "final_qcbs_score": final_score,
                "award_decision": award_decision,
                "report":         report,
                "hitl_required":  True,
                "message":        f"Decision rejected by {decision['reviewer_id']}: {decision['note']}",
            }

        # ── 8. Persist final approved report ──────────────────────────────────
        db.save_json_output(tender_id, "stage_11_decision_report", report)
        db.execute(
            """INSERT OR REPLACE INTO stage11_outputs
               (tender_id, report_json, final_qcbs_score, evaluation_method,
                award_decision, decision_confidence, hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)""",
            [
                tender_id,
                json.dumps(report),
                final_score,
                eval_method,
                award_decision,
                confidence,
                decision["reviewer_id"],
            ]
        )
        logger.info(
            f"[S11] Phase 11 COMPLETED for {tender_id} | "
            f"{eval_method} Final: {final_score}/100 | Decision: {award_decision}"
        )

        return {
            "stage_number":     11,
            "stage":            STAGE_11,
            "agent":            agent.name,
            "status":           STATUS_COMPLETED,
            "final_qcbs_score": final_score,
            "evaluation_method": eval_method,
            "award_decision":   award_decision,
            "decision_confidence": confidence,
            "quality_contribution":   quality_contribution,
            "financial_contribution": financial_contribution,
            "report":           report,
            "conditions_count": len(report.get("conditions", [])),
            "next_steps_count": len(report.get("next_steps", [])),
            "hitl_required":    True,
            "hitl_approved":    True,
            "message": (
                f"Decision engine complete. "
                f"Final {eval_method}: {final_score}/100. "
                f"Decision: {award_decision}. "
                f"Confidence: {confidence}."
            ),
            "output": {
                "report": f"outputs/{tender_id}/stage_11_decision_report.json",
            }
        }

    except Exception as e:
        logger.error(f"[S11] Exception: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 11 error: {e}"}
