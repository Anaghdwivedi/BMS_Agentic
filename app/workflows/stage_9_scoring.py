"""
Stage 9 — Technical Evaluation (QCBS Scoring)
===============================================
Location: app/workflows/stage_9_scoring.py

Orchestrates Phase 9:
  1. Load Stage 7 TQ + Stage 5 summary from DB
  2. Run ScoringAgent → 5-dimension QCBS quality evaluation
  3. HITL Gate (SCORE_VALIDATION) — human validates the scorecard
  4. Persist to DB + JSON

Output file:
  outputs/{tender_id}/stage_9_technical_score.json
"""
import json
from app.agents.scoring_agent import ScoringAgent
from app.core.database        import db
from app.core.constants       import STAGE_9, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger          import get_logger

logger = get_logger(__name__)


def stage_9_scoring(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 9 — Technical Evaluation.

    Args:
        data (dict):
            tender_id (str): existing tender ID (Stage 8 must be completed)
        skip_hitl (bool): auto-approve HITL (testing only)

    Returns:
        dict: Stage status, scorecard, quality score, grade.
    """
    tender_id = data.get("tender_id")

    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id in input data."}

    logger.info(f"[S9] Starting Stage 9 for Tender {tender_id}")

    try:
        # ── 1. Verify Stage 8 eligibility (respect HITL override) ──────────────
        row8 = db.fetch(
            "SELECT eligibility_status, hitl_approved_by FROM stage8_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row8:
            logger.warning(f"[S9] Stage 8 record not found — proceeding without eligibility check.")
        elif row8["eligibility_status"] == "NOT_ELIGIBLE" and not row8["hitl_approved_by"]:
            return {
                "status":  STATUS_FAILED,
                "message": f"Bid marked NOT_ELIGIBLE in Stage 8 without approval — cannot proceed to scoring.",
            }
        
        if row8 and row8["hitl_approved_by"] and row8["eligibility_status"] == "NOT_ELIGIBLE":
            logger.info(f"[S9] Proceeding with NOT_ELIGIBLE status due to HITL override by {row8['hitl_approved_by']}.")

        # ── 2. Load final tender summary ───────────────────────────────────────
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

        # ── 3. Load Stage 7 TQ Package ─────────────────────────────────────────
        row7 = db.fetch(
            "SELECT tq_json FROM stage7_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row7:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 7 TQ not found for {tender_id}. Run Stage 7 first.",
            }
        tq_package = json.loads(row7["tq_json"])
        logger.info(f"[S9] TQ package loaded ({len(tq_package)} sections).")

        # ── 4. Run ScoringAgent ────────────────────────────────────────────────
        agent  = ScoringAgent()
        result = agent.process(tender_id, tender_summary, tq_package)

        if result["status"] == STATUS_FAILED:
            return {
                "stage_number": 9, "stage": STAGE_9, "agent": agent.name,
                "status":       STATUS_FAILED,
                "message":      f"ScoringAgent failed: {result['message']}",
            }

        scorecard                  = result["scorecard"]
        quality_score              = result["quality_score"]
        qcbs_quality_contribution  = result["qcbs_quality_contribution"]
        grade                      = result["grade"]

        # ── 5. Save intermediate scorecard to JSON ─────────────────────────────
        db.save_json_output(tender_id, "stage_9_technical_score", scorecard)
        logger.info(f"[S9] Scorecard saved → outputs/{tender_id}/stage_9_technical_score.json")

        # ── 6. HITL — Score Validation Gate ───────────────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "SCORE_VALIDATION",
            tender_id   = tender_id,
            data        = {"scorecard": scorecard, "output": scorecard},
            skip_hitl   = skip_hitl,
        )

        # Stamp HITL decision into scorecard
        scorecard["hitl_decision"] = "APPROVED" if decision["approved"] else "REJECTED"
        scorecard["hitl_reviewer"] = decision["reviewer_id"]
        scorecard["hitl_note"]     = decision.get("note", "")

        if not decision["approved"]:
            logger.warning(f"[S9] Score REJECTED by {decision['reviewer_id']} — {decision['note']}")
            db.save_json_output(tender_id, "stage_9_technical_score", scorecard)
            return {
                "stage_number":              9,
                "stage":                     STAGE_9,
                "agent":                     agent.name,
                "status":                    STATUS_FAILED,
                "quality_score":             quality_score,
                "qcbs_quality_contribution": qcbs_quality_contribution,
                "grade":                     grade,
                "scorecard":                 scorecard,
                "hitl_required":             True,
                "message":                   f"Score rejected by {decision['reviewer_id']}: {decision['note']}",
            }

        # ── 7. Persist final approved score to DB ──────────────────────────────
        db.save_json_output(tender_id, "stage_9_technical_score", scorecard)
        db.execute(
            """INSERT OR REPLACE INTO stage9_outputs
               (tender_id, score_json, quality_score, qcbs_quality_contribution,
                grade, hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)""",
            [
                tender_id,
                json.dumps(scorecard),
                quality_score,
                qcbs_quality_contribution,
                grade,
                decision["reviewer_id"],
            ]
        )
        logger.info(
            f"[S9] Phase 9 COMPLETED | "
            f"Quality: {quality_score}/100 | QCBS: {qcbs_quality_contribution}/70 | Grade: {grade}"
        )

        return {
            "stage_number":              9,
            "stage":                     STAGE_9,
            "agent":                     agent.name,
            "status":                    STATUS_COMPLETED,
            "scorecard":                 scorecard,
            "quality_score":             quality_score,
            "qcbs_quality_contribution": qcbs_quality_contribution,
            "grade":                     grade,
            "hitl_required":             True,
            "hitl_approved":             True,
            "message": (
                f"Technical evaluation complete. "
                f"Quality: {quality_score}/100. "
                f"QCBS contribution: {qcbs_quality_contribution}/70. "
                f"Grade: {grade}."
            ),
            "output": {
                "scorecard": f"outputs/{tender_id}/stage_9_technical_score.json",
            }
        }

    except Exception as e:
        logger.error(f"[S9] Exception in stage_9_scoring: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 9 error: {e}"}
