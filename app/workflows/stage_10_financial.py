"""
Stage 10 — Financial Evaluation (QCBS)
=======================================
Location: app/workflows/stage_10_financial.py

Orchestrates Phase 10:
  1. Verify Stage 9 quality score exists (ELIGIBLE bids only)
  2. Load Stage 7 PQ package from DB
  3. Run FinanceAgent → parse BOQ, compute QCBS financial score
  4. HITL Gate (FINANCIAL_REVIEW)
  5. Persist scorecard to DB + JSON

Key metric:
  QCBS Final (preview) = Stage9 Quality Contribution + Stage10 Financial Contribution
                       = 61.6 + Financial_Score × 0.30

Output file:
  outputs/{tender_id}/stage_10_financial_score.json
"""
import json
from app.agents.finance_agent import FinanceAgent
from app.core.database        import db
from app.core.constants       import (
    STAGE_10, STATUS_COMPLETED, STATUS_FAILED,
    QCBS_FINANCIAL_WEIGHT,
)
from app.core.logger          import get_logger

logger = get_logger(__name__)


def stage_10_financial(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 10 — Financial Evaluation.

    Args:
        data (dict):
            tender_id (str): existing tender ID (Stage 9 must be completed)
        skip_hitl (bool): auto-approve HITL gate (testing only)

    Returns:
        dict: Stage status, financial score, price matrix, QCBS preview.
    """
    tender_id = data.get("tender_id")
    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id."}

    logger.info(f"[S10] Starting Stage 10 for Tender {tender_id}")

    try:
        # ── 1. Load Stage 9 quality score (prerequisite) ──────────────────────
        row9 = db.fetch(
            "SELECT quality_score, qcbs_quality_contribution, grade "
            "FROM stage9_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row9:
            logger.warning("[S10] Stage 9 not found — proceeding without quality score context.")
            quality_score             = 0.0
            qcbs_quality_contribution = 0.0
        else:
            quality_score             = float(row9["quality_score"])
            qcbs_quality_contribution = float(row9["qcbs_quality_contribution"])
        logger.info(
            f"[S10] Stage 9 context | "
            f"Quality: {quality_score}/100 | Contribution: {qcbs_quality_contribution}/70"
        )

        # ── 2. Load Stage 7 PQ Package ─────────────────────────────────────────
        row7 = db.fetch(
            "SELECT pq_json FROM stage7_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row7:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 7 PQ not found for {tender_id}. Run Stage 7 first.",
            }
        pq_package = json.loads(row7["pq_json"])
        logger.info(
            f"[S10] PQ loaded | BOQ items: {len(pq_package.get('boq', []))} | "
            f"Value: {pq_package.get('total_bid_value', 'N/A')}"
        )

        # ── 3. Load Stage 1 tender summary (for real budget ceiling) ──────────
        tender_summary = {}
        row1 = db.fetch(
            "SELECT summary_json FROM stage1_outputs WHERE tender_id = ?",
            tender_id,
        )
        if row1 and row1.get("summary_json"):
            try:
                tender_summary = json.loads(row1["summary_json"])
            except Exception:
                pass

        # ── Run FinanceAgent ─────────────────────────────────────────────────
        agent  = FinanceAgent()
        result = agent.process(tender_id, pq_package, tender_summary=tender_summary)

        if result["status"] == STATUS_FAILED:
            return {
                "stage_number": 10, "stage": STAGE_10, "agent": agent.name,
                "status":       STATUS_FAILED,
                "message":      f"FinanceAgent failed: {result['message']}",
            }

        financial_score             = result["financial_score"]
        qcbs_financial_contribution = result["qcbs_financial_contribution"]
        price_matrix                = result["price_matrix"]
        budget_pct                  = result["budget_utilization_pct"]
        total_bid_inr               = result["total_bid_inr"]

        # ── Preview: Combined QCBS Score ──────────────────────────────────────
        qcbs_combined_preview = round(qcbs_quality_contribution + qcbs_financial_contribution, 2)

        # ── 4. Build full scorecard ────────────────────────────────────────────
        scorecard = {
            "tender_id":                   tender_id,
            "evaluated_at":                __import__("datetime").datetime.now().strftime("%Y-%m-%dT%H:%M:%S+05:30"),
            "financial_score":             financial_score,
            "qcbs_financial_weight":       QCBS_FINANCIAL_WEIGHT,
            "qcbs_financial_contribution": qcbs_financial_contribution,
            "total_bid_inr":               total_bid_inr,
            "total_bid_cr":                round(total_bid_inr / 1e7, 2),
            "budget_ceiling_cr":           round(result.get("budget_ceiling_inr", 250_000_000) / 1e7, 2),
            "budget_utilization_pct":      budget_pct,
            "savings_cr":                  price_matrix.get("savings_cr", 0),
            "price_matrix":                price_matrix,
            # QCBS Preview (Stage 11 will compute final)
            "qcbs_preview": {
                "quality_contribution":   qcbs_quality_contribution,
                "financial_contribution": qcbs_financial_contribution,
                "combined_score":         qcbs_combined_preview,
                "note":                   "Final QCBS score computed in Stage 11",
            },
            "hitl_decision": None,
            "hitl_reviewer": None,
        }

        # ── 5. Save intermediate scorecard to JSON ────────────────────────────
        db.save_json_output(tender_id, "stage_10_financial_score", scorecard)
        logger.info(
            f"[S10] Financial scorecard saved | "
            f"Score: {financial_score}/100 | QCBS: {qcbs_financial_contribution}/30 | "
            f"Preview combined: {qcbs_combined_preview}/100"
        )

        # ── 6. HITL — Financial Review ─────────────────────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "FINANCIAL_REVIEW",
            tender_id   = tender_id,
            data        = {"scorecard": scorecard, "output": scorecard},
            skip_hitl   = skip_hitl,
        )

        scorecard["hitl_decision"] = "APPROVED" if decision["approved"] else "REJECTED"
        scorecard["hitl_reviewer"] = decision["reviewer_id"]
        scorecard["hitl_note"]     = decision.get("note", "")

        if not decision["approved"]:
            logger.warning(f"[S10] Financial score REJECTED: {decision['note']}")
            db.save_json_output(tender_id, "stage_10_financial_score", scorecard)
            return {
                "stage_number":              10, "stage": STAGE_10,
                "agent":                     agent.name,
                "status":                    STATUS_FAILED,
                "financial_score":           financial_score,
                "qcbs_financial_contribution": qcbs_financial_contribution,
                "scorecard":                 scorecard,
                "hitl_required":             True,
                "message":                   f"Financial review rejected: {decision['note']}",
            }

        # ── 7. Persist final to DB ─────────────────────────────────────────────
        db.save_json_output(tender_id, "stage_10_financial_score", scorecard)
        db.execute(
            """INSERT OR REPLACE INTO stage10_outputs
               (tender_id, score_json, financial_score, qcbs_financial_contribution,
                total_bid_value_inr, budget_utilization_pct, hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)""",
            [
                tender_id,
                json.dumps(scorecard),
                financial_score,
                qcbs_financial_contribution,
                total_bid_inr,
                budget_pct,
                decision["reviewer_id"],
            ]
        )
        logger.info(
            f"[S10] Phase 10 COMPLETED for {tender_id} | "
            f"Financial: {financial_score}/100 | Contribution: {qcbs_financial_contribution}/30 | "
            f"QCBS Preview: {qcbs_combined_preview}/100"
        )

        return {
            "stage_number":                10,
            "stage":                       STAGE_10,
            "agent":                       agent.name,
            "status":                      STATUS_COMPLETED,
            "financial_score":             financial_score,
            "qcbs_financial_contribution": qcbs_financial_contribution,
            "qcbs_combined_preview":       qcbs_combined_preview,
            "budget_utilization_pct":      budget_pct,
            "savings_cr":                  scorecard["savings_cr"],
            "scorecard":                   scorecard,
            "price_matrix":                price_matrix,
            "hitl_required":               True,
            "hitl_approved":               True,
            "message": (
                f"Financial evaluation complete. "
                f"Score: {financial_score}/100. "
                f"QCBS financial: {qcbs_financial_contribution}/30. "
                f"QCBS combined preview: {qcbs_combined_preview}/100."
            ),
            "output": {
                "scorecard": f"outputs/{tender_id}/stage_10_financial_score.json",
            }
        }

    except Exception as e:
        logger.error(f"[S10] Exception: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 10 error: {e}"}
