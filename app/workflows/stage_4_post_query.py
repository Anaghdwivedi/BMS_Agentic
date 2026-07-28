"""
Stage 4 — Post-Meeting Query Refinement
=========================================
Location: app/workflows/stage_4_post_query.py

HITL: Interactive CLI approval before dispatching follow-up email.
"""
import json
from app.agents.post_query_agent import PostQueryAgent
from app.core.constants import (
    STAGE_4, STATUS_COMPLETED, STATUS_FAILED, HITL_EMAIL_APPROVAL
)
from app.core.logger import get_logger
from app.core.database import db

logger = get_logger(__name__)


def stage_4_post_query(data: dict, skip_hitl: bool = False) -> dict:
    """
    Stage 4 — ACTIVE (Phase 4)

    Input:
        data["stage_3"]    → Stage 3 meeting output
        data["stage_2"]    → Stage 2 original queries
        data["stage_1"]    → Stage 1 tender data
        data["tender_ref"] → Tender reference number
        skip_hitl          → Auto-approve HITL (testing only)

    Output:
        refined follow-up queries + email draft
    """
    logger.info("=" * 55)
    logger.info(f"[S4] Starting: {STAGE_4}")
    logger.info("=" * 55)

    try:
        agent  = PostQueryAgent()
        result = agent.process(data)

        if result["status"] == STATUS_FAILED:
            logger.error(f"[S4] Failed: {result['message']}")
            return {
                "stage_number":  4,
                "stage":         STAGE_4,
                "agent":         "PostQueryAgent",
                "status":        STATUS_FAILED,
                "output":        None,
                "hitl_required": False,
                "hitl_type":     "",
                "message":       result["message"],
            }

        qcount = result.get("query_count", 0)
        logger.info(
            f"[S4] ✅ Done | "
            f"Unresolved={result.get('unresolved_count',0)} | "
            f"New={result.get('new_count',0)} | "
            f"Refined={qcount}"
        )

        # ── Persistence ──────────────────────────────────────────────────────
        tender_id = data.get("tender_id")
        db.execute(
            "INSERT OR REPLACE INTO stage4_outputs (tender_id, output_json) VALUES (?, ?)",
            [tender_id, json.dumps(result)]
        )
        db.save_json_output(tender_id, "stage_4_refinement", result)
        logger.info(f"[S4] Stage 4 output persisted to DB & JSON for {tender_id}")

        # ── Real HITL — interactive CLI approval ─────────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        
        # Merge CLI overrides into prompt data context for defaults
        prompt_data = result.copy()
        prompt_data["from_email"] = data.get("from_email")
        prompt_data["to_email"] = data.get("to_email")
        
        decision = prompt_approval(
            task_type   = "POST_QUERY_APPROVAL",
            tender_id   = tender_id,
            data        = prompt_data,
            skip_hitl   = skip_hitl,
        )

        if not decision["approved"]:
            logger.warning(f"[S4] Refined queries REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  4,
                "stage":         STAGE_4,
                "agent":         agent.name,
                "status":        STATUS_FAILED,
                "output":        result,
                "hitl_required": True,
                "message":       f"Refined queries rejected: {decision['note']}",
            }

        # Approved — dispatch follow-up email
        logger.info(f"[S4] Queries APPROVED by {decision['reviewer_id']}. Dispatching follow-up email...")
        
        # Use final values confirmed in the terminal prompt
        final_to_email = decision.get("recipient_email")
        final_from_email = decision.get("sender_email")
        
        _dispatch_followup_email(
            tender_id       = tender_id,
            result          = result,
            recipient_email = final_to_email,
            sender_email    = final_from_email
        )

        return {
            "stage_number":  4,
            "stage":         STAGE_4,
            "agent":         agent.name,
            "status":        STATUS_COMPLETED,
            "output":        result,
            "hitl_required": True,
            "hitl_approved": True,
            "hitl_type":     HITL_EMAIL_APPROVAL,
            "message":       result["message"],
        }

    except Exception as e:
        logger.error(f"[S4] Exception: {e}")
        return {
            "stage_number":  4,
            "stage":         STAGE_4,
            "agent":         "PostQueryAgent",
            "status":        STATUS_FAILED,
            "output":        None,
            "hitl_required": False,
            "hitl_type":     "",
            "message":       f"Stage 4 failed: {e}",
        }


def _dispatch_followup_email(tender_id: str, result: dict, recipient_email: str = None, sender_email: str = None):
    """Fire follow-up email or dry-run log."""
    try:
        from app.services.email_service import EmailService
        from app.core.config import settings
        svc = EmailService()
        
        # Use provided recipient, else fallback to settings
        to_email = recipient_email or settings.DEFAULT_TO_EMAIL
        
        all_q = result.get("refined_queries", []) + result.get("new_queries", [])
        
        # Send via service (handles terminal + file storage + actual mail)
        success = svc.send_tender_queries(
            to_email   = to_email,
            queries    = all_q,
            tender_id  = tender_id,
            from_email = sender_email,
            email_type = "followup",
        )
        
        if success:
            logger.info(f"[S4] Follow-up email orchestration complete for {tender_id}.")
    except Exception as e:
        logger.warning(f"[S4] Follow-up email dispatch failed (non-fatal): {e}")
