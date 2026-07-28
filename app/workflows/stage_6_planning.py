"""
Stage 6 — Bid Preparation Planning
=====================================
Location: app/workflows/stage_6_planning.py

Orchestrates Phase 6: Reads approved tender summary → PlannerAgent →
Document Checklist + Milestones → HITL Review → Persist to DB + JSON.
"""
import json
from app.agents.planner_agent import PlannerAgent
from app.core.database import db
from app.core.constants import STAGE_6, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger import get_logger

logger = get_logger(__name__)


def stage_6_planning(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 6 — Bid Preparation Planning.

    Args:
        data (dict):
            tender_id (str): existing tender ID (Stage 5 must be approved)
        skip_hitl (bool): auto-approve HITL (testing only)

    Returns:
        dict: Stage status and bid preparation plan.
    """
    tender_id = data.get("tender_id")

    if not tender_id:
        return {
            "status":  STATUS_FAILED,
            "message": "Missing tender_id in input data.",
        }

    logger.info(f"[S6] Starting Stage 6 for Tender {tender_id}")

    try:
        # 1. Fetch the approved (post-corrigendum) summary from DB
        row = db.fetch(
            "SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?",
            tender_id
        )
        if row:
            approved_summary = json.loads(row["updated_summary_json"])
            logger.info(f"[S6] Using corrigendum-updated summary for {tender_id}")
        else:
            # Fallback: use Stage 1 summary if no corrigendum was processed
            approved_summary = db.fetch_stage1_summary(tender_id)
            if not approved_summary:
                return {
                    "status":  STATUS_FAILED,
                    "message": f"No summary found for {tender_id}. Run Stage 1 first.",
                }
            logger.info(f"[S6] No Stage 5 data found — using Stage 1 summary for {tender_id}")

        # 2. Run the PlannerAgent
        agent  = PlannerAgent()
        result = agent.process(tender_id, approved_summary)

        if result["status"] == STATUS_FAILED:
            return {
                "stage_number":  6,
                "stage":         STAGE_6,
                "agent":         agent.name,
                "status":        STATUS_FAILED,
                "message":       f"PlannerAgent failed: {result['message']}",
            }

        plan = result["output"]

        # 3. Persist to DB & JSON
        db.execute(
            "INSERT OR REPLACE INTO stage6_outputs (tender_id, plan_json) VALUES (?, ?)",
            [tender_id, json.dumps(plan)]
        )
        db.save_json_output(tender_id, "stage_6_planning", plan)
        logger.info(f"[S6] Stage 6 output persisted to DB & JSON for {tender_id}")

        # 4. Real HITL — Interactive CLI plan review
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "PLAN_REVIEW",
            tender_id   = tender_id,
            data        = {"output": plan},
            skip_hitl   = skip_hitl,
        )

        if not decision["approved"]:
            logger.warning(f"[S6] Plan REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  6,
                "stage":         STAGE_6,
                "agent":         agent.name,
                "status":        STATUS_FAILED,
                "output":        plan,
                "hitl_required": True,
                "message":       f"Bid plan rejected: {decision['note']}",
            }

        # 5. Finalize approval in DB
        db.execute(
            """UPDATE stage6_outputs
               SET hitl_approved_at = CURRENT_TIMESTAMP, hitl_approved_by = ?
               WHERE tender_id = ?""",
            [decision["reviewer_id"], tender_id]
        )

        logger.info(f"[S6] Phase 6 officially COMPLETED for {tender_id}.")

        return {
            "stage_number":    6,
            "stage":           STAGE_6,
            "agent":           agent.name,
            "status":          STATUS_COMPLETED,
            "output":          plan,
            "checklist_count": len(plan.get("checklist", [])),
            "milestones_count": len(plan.get("milestones", [])),
            "risks_count":     len(plan.get("risk_areas", [])),
            "hitl_required":   True,
            "hitl_approved":   True,
            "message":         f"Stage 6 approved by {decision['reviewer_id']}. Bid preparation plan is ready.",
        }

    except Exception as e:
        logger.error(f"[S6] Exception in stage_6_planning: {e}")
        return {
            "status":  STATUS_FAILED,
            "message": f"Internal Stage 6 error: {e}",
        }
