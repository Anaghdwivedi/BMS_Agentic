"""
Stage 1 — Tender Understanding
================================
Location: app/workflows/stage_1_tender.py

Calls DocumentAgent → returns structured tender data.
HITL: Human must validate extracted summary before pipeline continues.
"""
import json
from app.agents.document_agent import DocumentAgent
from app.core.database import db
from app.core.constants import (
    STAGE_1,
    STATUS_COMPLETED,
    STATUS_FAILED,
    HITL_VALIDATE_SUMMARY,
    AGENT_DOCUMENT
)
from app.core.logger import get_logger

logger = get_logger(__name__)


def stage_1_tender(data: dict) -> dict:
    """
    Stage 1 — ACTIVE (Phase 1)

    Input:
        data["tender"]    (str): raw tender text
        data["file_path"] (str): path to PDF file

    Output:
        Structured tender JSON → passed forward to Stage 2
    """
    logger.info("=" * 55)
    logger.info(f"[S1] Starting: {STAGE_1}")
    logger.info("=" * 55)

    try:
        agent  = DocumentAgent()
        result = agent.process(data)

        # ── 1. Guardrail: Validate Extraction ──────────────────────────────
        from app.guardrails.validators import validate_tender_extraction
        validation = validate_tender_extraction(result.get("extracted", {}))
        
        if not validation["valid"]:
            logger.error(f"[S1] Guardrail FAILED: {validation['errors']}")
            return {
                "stage_number":  1,
                "stage":         STAGE_1,
                "agent":         AGENT_DOCUMENT,
                "status":        STATUS_FAILED,
                "output":        result,
                "hitl_required": False,
                "message":       f"Guardrail validation failed: {', '.join(validation['errors'])}",
            }
        
        if validation["warnings"]:
            for warn in validation["warnings"]:
                logger.warning(f"[S1] Guardrail Warning: {warn}")

        # If agent returned FAILED
        if result["status"] == STATUS_FAILED:
            logger.error(f"[S1] DocumentAgent failed: {result['message']}")
            return {
                "stage_number":  1,
                "stage":         STAGE_1,
                "agent":         AGENT_DOCUMENT,
                "status":        STATUS_FAILED,
                "output":        None,
                "hitl_required": False,
                "hitl_type":     "",
                "message":       result["message"],
            }

        logger.info(f"[S1] ✅ Complete | HITL: {HITL_VALIDATE_SUMMARY}")

        # ── Persistence ──────────────────────────────────────────────────────
        tender_id = result.get("tender_id")
        db.execute(
            "INSERT OR REPLACE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
            [tender_id, json.dumps(result["extracted"])]
        )
        db.save_json_output(tender_id, "stage_1_extraction", result["extracted"])
        logger.info(f"[S1] Stage 1 output persisted to DB & JSON for {tender_id}")

        # ── Real HITL — Interactive CLI Approval ─────────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = HITL_VALIDATE_SUMMARY,
            tender_id   = tender_id,
            data        = result,  # contains 'extracted' summary
            skip_hitl   = data.get("skip_hitl", False),
        )

        if not decision["approved"]:
            logger.warning(f"[S1] Ingestion REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  1,
                "stage":         STAGE_1,
                "agent":         AGENT_DOCUMENT,
                "status":        STATUS_FAILED,
                "output":        result,
                "hitl_required": True,
                "message":       f"Tender summary rejected by {decision['reviewer_id']}: {decision['note']}",
            }

        logger.info(f"[S1] ✅ Ingestion APPROVED by {decision['reviewer_id']}")

        return {
            "stage_number":  1,
            "stage":         STAGE_1,
            "agent":         agent.name,
            "status":        STATUS_COMPLETED,
            "output":        result,
            "hitl_required": True,
            "hitl_approved": True,
            "hitl_type":     HITL_VALIDATE_SUMMARY,
            "message":       "Stage 1 complete and approved.",
        }

    except Exception as e:
        logger.error(f"[S1] Exception: {e}")
        return {
            "stage_number":  1,
            "stage":         STAGE_1,
            "agent":         "DocumentAgent",
            "status":        STATUS_FAILED,
            "output":        None,
            "hitl_required": False,
            "hitl_type":     "",
            "message":       f"Stage 1 failed with exception: {e}",
        }