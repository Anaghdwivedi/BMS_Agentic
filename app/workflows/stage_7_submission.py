"""
Stage 7 — Bid Document Drafting & Submission
==============================================
Location: app/workflows/stage_7_submission.py

Orchestrates Phase 7:
  1. BidPreparationAgent  → Draft TQ + PQ packages from Stage 6 plan
  2. HITL Gate            → Human reviews both bid packages
  3. SubmissionAgent      → Validate package, generate receipt
  4. Persist to DB + JSON (3 output files)

Output files:
  outputs/{tender_id}/stage_7_tq_package.json
  outputs/{tender_id}/stage_7_pq_package.json
  outputs/{tender_id}/stage_7_submission_receipt.json
"""
import os
import json
from app.agents.bid_preparation_agent import BidPreparationAgent
from app.agents.submission_agent      import SubmissionAgent
from app.core.database                import db
from app.core.constants               import STAGE_7, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger                  import get_logger

logger = get_logger(__name__)


def stage_7_submission(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 7 — Bid Document Drafting & Submission.

    Args:
        data (dict):
            tender_id (str): existing tender ID (Stage 6 must be completed)
        skip_hitl (bool): auto-approve HITL (testing only)

    Returns:
        dict: Stage status, bid packages, and submission receipt.
    """
    tender_id = data.get("tender_id")

    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id in input data."}

    logger.info(f"[S7] Starting Stage 7 for Tender {tender_id}")

    try:
        # ── 1. Load final approved summary (post-corrigendum, Stage 5) ────────
        row = db.fetch(
            "SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?",
            tender_id
        )
        if row:
            tender_summary = json.loads(row["updated_summary_json"])
            logger.info(f"[S7] Using corrigendum-updated summary.")
        else:
            tender_summary = db.fetch_stage1_summary(tender_id)
            if not tender_summary:
                return {"status": STATUS_FAILED, "message": f"No tender summary found for {tender_id}."}
            logger.info(f"[S7] Falling back to Stage 1 summary.")

        # ── 2. Load Stage 6 bid preparation plan ──────────────────────────────
        row6 = db.fetch(
            "SELECT plan_json FROM stage6_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row6:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 6 plan not found for {tender_id}. Run Stage 6 first.",
            }
        plan = json.loads(row6["plan_json"])
        logger.info(f"[S7] Stage 6 plan loaded: {len(plan.get('checklist',[]))} checklist items.")

        # ── 3. Load Company Profile (.txt / .pdf / .json — all supported) ───
        company_profile = None
        company_path = data.get("company_profile_path")

        if company_path and os.path.exists(company_path):
            try:
                from app.utils.file_utils import load_document_text
                company_profile = load_document_text(company_path)
                logger.info(f"[S7] Company profile loaded from {company_path} ({len(company_profile)} chars)")
            except Exception as e:
                logger.warning(f"[S7] Failed to load company profile from {company_path}: {e}")
        elif company_path:
            logger.warning(f"[S7] Company profile path does not exist: {company_path}")
        else:
            logger.warning("[S7] No company profile path provided; proceeding without company context.")

        # ── 4. Run BidPreparationAgent → TQ + PQ packages ────────────────────
        bid_agent = BidPreparationAgent()
        bid_result = bid_agent.process(tender_id, tender_summary, plan, company_profile=company_profile)

        if bid_result["status"] == STATUS_FAILED:
            return {
                "stage_number": 7, "stage": STAGE_7,
                "agent":        bid_agent.name,
                "status":       STATUS_FAILED,
                "message":      f"BidPreparationAgent failed: {bid_result['message']}",
            }

        tq_package = bid_result["tq_package"]
        pq_package = bid_result["pq_package"]

        # ── 5. Save intermediate packages to JSON ─────────────────────────────
        db.save_json_output(tender_id, "stage_7_tq_package", tq_package)
        db.save_json_output(tender_id, "stage_7_pq_package", pq_package)
        logger.info(f"[S7] TQ + PQ packages saved to outputs/{tender_id}/")

        # ── 6. HITL — Human reviews both bid packages ─────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "BID_REVIEW",
            tender_id   = tender_id,
            data        = {
                "tq_package": tq_package,
                "pq_package": pq_package,
                "output":     bid_result,
            },
            skip_hitl   = skip_hitl,
        )

        if not decision["approved"]:
            logger.warning(f"[S7] Bid packages REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  7,
                "stage":         STAGE_7,
                "agent":         bid_agent.name,
                "status":        STATUS_FAILED,
                "tq_package":    tq_package,
                "pq_package":    pq_package,
                "hitl_required": True,
                "message":       f"Bid packages rejected: {decision['note']}",
            }

        # ── 6. SubmissionAgent — validate + generate receipt ──────────────────
        sub_agent  = SubmissionAgent()
        sub_result = sub_agent.process(tender_id, tq_package, pq_package, plan)

        receipt = sub_result.get("receipt")
        validation = sub_result.get("validation", {})

        if sub_result["status"] == "VALIDATION_FAILED":
            logger.error(f"[S7] Submission validation failed: {sub_result['message']}")
            return {
                "stage_number": 7, "stage": STAGE_7,
                "agent":        sub_agent.name,
                "status":       STATUS_FAILED,
                "validation":   validation,
                "message":      sub_result["message"],
            }

        # ── 7. Save receipt to JSON ───────────────────────────────────────────
        db.save_json_output(tender_id, "stage_7_submission_receipt", receipt)
        logger.info(f"[S7] Submission receipt saved | ACK: {receipt.get('acknowledgement_id')}")

        # ── 8. Persist everything to DB ───────────────────────────────────────
        db.execute(
            """INSERT OR REPLACE INTO stage7_outputs
               (tender_id, tq_json, pq_json, receipt_json, submitted_at,
                hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?)""",
            [
                tender_id,
                json.dumps(tq_package),
                json.dumps(pq_package),
                json.dumps(receipt),
                decision["reviewer_id"],
            ]
        )
        logger.info(f"[S7] Phase 7 officially COMPLETED for {tender_id}.")

        return {
            "stage_number":     7,
            "stage":            STAGE_7,
            "agent":            bid_agent.name,
            "status":           STATUS_COMPLETED,
            "tq_package":       tq_package,
            "pq_package":       pq_package,
            "receipt":          receipt,
            "validation":       validation,
            "compliance_score": validation.get("compliance_score", 0),
            "ack_id":           receipt.get("acknowledgement_id"),
            "hitl_required":    True,
            "hitl_approved":    True,
            "message":          (
                f"Stage 7 complete. Bid packages ready for portal upload. "
                f"ACK: {receipt.get('acknowledgement_id')}. "
                f"Compliance score: {validation.get('compliance_score')}%."
            ),
            "outputs": {
                "tq":      f"outputs/{tender_id}/stage_7_tq_package.json",
                "pq":      f"outputs/{tender_id}/stage_7_pq_package.json",
                "receipt": f"outputs/{tender_id}/stage_7_submission_receipt.json",
            }
        }

    except Exception as e:
        logger.error(f"[S7] Exception in stage_7_submission: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 7 error: {e}"}
