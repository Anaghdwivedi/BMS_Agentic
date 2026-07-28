"""
Stage 2 — Query Generation
==========================
Location: app/workflows/stage_2_query.py

Calls QueryAgent to perform gap analysis between Tender and Company Profile,
then generates targeted clarification queries for the pre-bid meeting.

HITL: Interactive CLI approval before dispatching email.
"""
import json
from app.agents.query_agent import QueryAgent
from app.core.constants import (
    STAGE_2,
    STATUS_COMPLETED,
    STATUS_FAILED,
    AGENT_QUERY,
    HITL_EMAIL_APPROVAL
)
from app.core.logger import get_logger
from app.core.database import db

logger = get_logger(__name__)


def stage_2_query(data: dict, skip_hitl: bool = False) -> dict:
    """
    Stage 2 — Active (Phase 2)
    Performs gap analysis and generates queries.

    Input:
        data["tender_extracted"] (dict): JSON from Stage 1
        data["tender_id"]        (str): collection id
        skip_hitl                (bool): auto-approve (testing only)

    Output:
        QueryAgentOutput structured data + HITL handling.
    """
    logger.info("=" * 55)
    logger.info(f"[S2] Starting: {STAGE_2}")
    logger.info("=" * 55)

    try:
        # 1. Initialize Agent
        agent = QueryAgent()

        # 2. Process
        result = agent.process(data)

        if result["status"] == STATUS_FAILED:
            logger.error(f"[S2] QueryAgent failed: {result['message']}")
            return {
                "stage_number":  2,
                "stage":         STAGE_2,
                "agent":         AGENT_QUERY,
                "status":        STATUS_FAILED,
                "output":        None,
                "hitl_required": False,
                "message":       result["message"],
            }

        # 3. Persist to DB
        tender_id = data.get("tender_id")
        db.execute(
            "INSERT OR REPLACE INTO stage2_outputs (tender_id, output_json) VALUES (?, ?)",
            [tender_id, json.dumps(result["output"])]
        )
        db.save_json_output(tender_id, "stage_2_query_gen", result["output"])
        logger.info(f"[S2] Output persisted to DB & JSON for {tender_id}")

        # 4. Real HITL — interactive CLI approval
        from app.cli.hitl_prompt import prompt_approval
        
        # Merge CLI overrides into prompt data context for defaults
        prompt_data = result["output"].copy()
        prompt_data["from_email"] = data.get("from_email")
        prompt_data["to_email"] = data.get("to_email")
        
        decision = prompt_approval(
            task_type   = "QUERY_APPROVAL",
            tender_id   = tender_id,
            data        = prompt_data,
            skip_hitl   = skip_hitl,
        )

        if not decision["approved"]:
            logger.warning(f"[S2] Queries REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  2,
                "stage":         STAGE_2,
                "agent":         AGENT_QUERY,
                "status":        STATUS_FAILED,
                "output":        result["output"],
                "hitl_required": True,
                "message":       f"Queries rejected: {decision['note']}",
            }

        # 5. Approved — attempt email dispatch
        logger.info(f"[S2] Queries APPROVED by {decision['reviewer_id']}. Dispatching email...")
        
        # Use final values confirmed in the terminal prompt
        final_to_email = decision.get("recipient_email")
        final_from_email = decision.get("sender_email")
        
        _dispatch_email(
            tender_id       = tender_id,
            output          = result["output"],
            recipient_email = final_to_email,
            sender_email    = final_from_email
        )

        return {
            "stage_number":  2,
            "stage":         STAGE_2,
            "agent":         AGENT_QUERY,
            "status":        STATUS_COMPLETED,
            "output":        result["output"],
            "hitl_required": True,
            "hitl_approved": True,
            "hitl_type":     HITL_EMAIL_APPROVAL,
            "message":       result["message"],
        }

    except Exception as e:
        logger.error(f"[S2] Exception: {e}")
        return {
            "stage_number":  2,
            "stage":         STAGE_2,
            "agent":         "QueryAgent",
            "status":        STATUS_FAILED,
            "message":       f"Stage 2 failed: {e}",
        }


def _dispatch_email(tender_id: str, output: dict, recipient_email: str = None, sender_email: str = None):
    """Fire email or dry-run log if no API key configured."""
    try:
        from app.services.email_service import EmailService
        from app.core.config import settings
        svc = EmailService()
        
        # Use provided recipient, else fallback to settings
        to_email = recipient_email or settings.DEFAULT_TO_EMAIL
        
        queries = output.get("queries_generated", [])
        
        # Send via service (which handles terminal display and saving to file regardless of API key)
        success = svc.send_tender_queries(
            to_email  = to_email,
            queries   = queries,
            tender_id = tender_id,
            from_email = sender_email
        )
        
        if success:
            logger.info(f"[S2] Email orchestration complete for {tender_id}.")
    except Exception as e:
        logger.warning(f"[S2] Email dispatch failed (non-fatal): {e}")
