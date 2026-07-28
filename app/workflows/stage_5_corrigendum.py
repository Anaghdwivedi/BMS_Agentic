"""
Stage 5 — Corrigendum Processing
================================
Location: app/workflows/stage_5_corrigendum.py

Orchestrates Phase 5: Corrigendum PDF ingest → LLM Diff → HITL Approval → DB Update.

HITL: Interactive CLI review of all detected changes. Finalization
      happens inline on approval — no separate callback needed.
"""
from app.agents.corrigendum_agent import CorrigendumAgent
from app.core.database import db
from app.core.constants import STAGE_1, STAGE_5, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger import get_logger
from app.rag.vector_store import VectorStore
import json

logger = get_logger(__name__)


def stage_5_corrigendum(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 5.

    Args:
        data (dict):
            tender_id (str): existing tender ID
            corrigendum_pdf_path (str): path to amendment file
        skip_hitl (bool): auto-approve HITL (testing only)

    Returns:
        dict: Stage status and output summary.
    """
    tender_id = data.get("tender_id")
    pdf_path  = data.get("corrigendum_pdf_path")

    if not tender_id or not pdf_path:
        return {
            "status":  STATUS_FAILED,
            "message": "Missing tender_id or corrigendum_pdf_path in input data."
        }

    logger.info(f"[S5] Starting Stage 5 for Tender {tender_id}")

    try:
        # 1. Fetch original summary from DB
        original_summary = db.fetch_stage1_summary(tender_id)
        if not original_summary:
            logger.error(f"[S5] No Stage 1 output found for {tender_id}. Run Stage 1/4 first.")
            return {
                "status":  STATUS_FAILED,
                "message": f"Original summary for {tender_id} not found."
            }

        # 2. Run the CorrigendumAgent
        agent  = CorrigendumAgent()
        result = agent.process(tender_id, pdf_path, original_summary)

        # ── 3. Guardrail: Validate Corrigendum Output ──────────────────────
        from app.guardrails.corrigendum_validator import validate_corrigendum_output
        validation = validate_corrigendum_output(result.get("changes", []), original_summary)

        if not validation["valid"]:
            logger.error(f"[S5] Guardrail FAILED: {validation['errors']}")
            return {
                "stage_number":  5,
                "stage":         STAGE_5,
                "agent":         agent.name,
                "status":        STATUS_FAILED,
                "message":       f"Guardrail validation failed: {', '.join(validation['errors'])}",
            }

        if result["status"] == STATUS_FAILED:
            return {
                "status":  STATUS_FAILED,
                "message": f"Corrigendum agent failed: {result['message']}"
            }

        # 3. Store Results as "Pending HITL" in DB (upsert so re-runs don't crash)
        changes_json         = json.dumps(result["changes"])
        updated_summary_json = json.dumps(result["updated_summary"])
        db.execute(
            """INSERT OR REPLACE INTO stage5_outputs
               (tender_id, changes_json, updated_summary_json)
               VALUES (?, ?, ?)""",
            [tender_id, changes_json, updated_summary_json]
        )
        db.save_json_output(tender_id, "stage_5_corrigendum", result)
        logger.info(f"[S5] Stage 5 output persisted to DB & JSON for {tender_id}")

        # Set approval flag to pending
        db.execute(
            "INSERT OR REPLACE INTO corrigendum_approvals (tender_id, is_approved) VALUES (?, 0)",
            [tender_id]
        )

        # 4. Real HITL — Interactive CLI review
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "CORRIGENDUM_REVIEW",
            tender_id   = tender_id,
            data        = result,
            skip_hitl   = skip_hitl,
        )

        if not decision["approved"]:
            db.execute(
                "UPDATE corrigendum_approvals SET is_approved = -1 WHERE tender_id = ?",
                [tender_id]
            )
            logger.warning(f"[S5] Corrigendum REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  5,
                "stage":         STAGE_5,
                "agent":         agent.name,
                "status":        STATUS_FAILED,
                "changes_detected": len(result["changes"]),
                "hitl_required": True,
                "message":       f"Corrigendum rejected: {decision['note']}",
            }

        # 5. Approved — finalize inline (no separate callback needed)
        return _finalize_stage_5(
            tender_id       = tender_id,
            updated_summary = result["updated_summary"],
            reviewer_id     = decision["reviewer_id"],
            agent_name      = agent.name,
            changes_count   = len(result["changes"]),
        )

    except Exception as e:
        logger.error(f"[S5] Exception in stage_5_corrigendum: {e}")
        return {
            "status":  STATUS_FAILED,
            "message": f"Internal Stage 5 error: {e}"
        }


def _finalize_stage_5(
    tender_id:       str,
    updated_summary: dict,
    reviewer_id:     str,
    agent_name:      str,
    changes_count:   int,
) -> dict:
    """
    Internal finalization called after HITL approval.
    Updates ChromaDB and marks the stage as COMPLETED.
    """
    # 1. Update ChromaDB with patched summary
    vs = VectorStore()
    summary_text = (
        f"TITLE: {updated_summary.get('title')}\n"
        f"SCOPE: {updated_summary.get('scope_of_work')}\n"
        f"ELIGIBILITY: {', '.join(updated_summary.get('eligibility_criteria', []))}\n"
        f"TIMELINE: {updated_summary.get('timeline')}\n"
        f"BUDGET: {updated_summary.get('budget')}"
    )
    try:
        vs.delete_tender(tender_id)
        vs.store_chunks(
            tender_id,
            [summary_text],
            [{"type": "patched_summary", "version": "v2"}]
        )
        logger.info(f"[S5] ChromaDB collection '{tender_id}' updated with patched summary.")
    except Exception as e:
        logger.warning(f"[S5] ChromaDB patch failed (non-fatal): {e}")

    # 2. Persist HITL approval to DB
    db.execute(
        "UPDATE corrigendum_approvals SET is_approved = 1, reviewer_id = ? WHERE tender_id = ?",
        [reviewer_id, tender_id]
    )
    db.execute(
        "UPDATE stage5_outputs SET hitl_approved_at = CURRENT_TIMESTAMP, hitl_approved_by = ? WHERE tender_id = ?",
        [reviewer_id, tender_id]
    )

    logger.info(f"[S5] Phase 5 officially COMPLETED for {tender_id}. Signaling Stage 6.")

    return {
        "stage_number":    5,
        "stage":           STAGE_5,
        "agent":           agent_name,
        "status":          STATUS_COMPLETED,
        "changes_detected": changes_count,
        "updated_summary": updated_summary,
        "hitl_required":   True,
        "hitl_approved":   True,
        "message":         f"Stage 5 approved by {reviewer_id}. Pipeline signals Phase 6 Planning.",
    }


# ── Legacy compatibility: keep finalize_stage_5 callable from tests ───────────
def finalize_stage_5(tender_id: str, is_approved: bool, reviewer_id: str = "human_user") -> dict:
    """
    Backward-compatible HITL callback (used by test scripts).
    In the live pipeline, finalization happens inline via _finalize_stage_5().
    """
    if not is_approved:
        db.execute("UPDATE corrigendum_approvals SET is_approved = -1 WHERE tender_id = ?", [tender_id])
        return {"status": "REJECTED", "message": "Corrigendum rejected by reviewer."}

    row = db.fetch("SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?", tender_id)
    if not row:
        return {"status": "ERROR", "message": "Updated summary not found in DB."}

    updated_summary = json.loads(row["updated_summary_json"])
    return _finalize_stage_5(
        tender_id       = tender_id,
        updated_summary = updated_summary,
        reviewer_id     = reviewer_id,
        agent_name      = "CorrigendumAgent",
        changes_count   = 0,
    )
