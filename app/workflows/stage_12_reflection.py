"""
Stage 12 — Reflection & Guardrails
=====================================
Location: app/workflows/stage_12_reflection.py

Orchestrates Phase 12:
  1. Load all upstream data from DB (Stages 8, 9, 10, 11)
  2. Load tender summary (Stage 5 or Stage 1)
  3. Run ReflectionAgent → deterministic validation
  4. CRITICAL HITL Gate (REFLECTION_REVIEW)
  5. Persist validation report to DB + JSON

Output: outputs/{tender_id}/stage_12_validation_report.json
"""
import json
from app.agents.reflection_agent import ReflectionAgent
from app.core.database           import db
from app.core.constants          import (
    STAGE_12, STATUS_COMPLETED, STATUS_FAILED,
)
from app.core.logger             import get_logger

logger = get_logger(__name__)


def stage_12_reflection(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow wrapper for Phase 12 — Reflection & Guardrails.

    Args:
        data (dict):
            tender_id (str): tender ID (Stages 8–11 must be completed)
        skip_hitl (bool): auto-approve (testing only)

    Returns:
        dict: Stage status, validation report, validated scores.
    """
    tender_id = data.get("tender_id")
    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id."}

    logger.info(f"[S12] Starting Stage 12 for {tender_id}")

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

        # ── 2. Load Stage 8 eligibility report ─────────────────────────────────
        row8 = db.fetch(
            "SELECT report_json, eligibility_status, eligibility_score "
            "FROM stage8_outputs WHERE tender_id = ?",
            tender_id
        )
        if row8 and row8.get("report_json"):
            stage8_data = json.loads(row8["report_json"])
        elif row8:
            stage8_data = {
                "eligibility_status": row8.get("eligibility_status", "ELIGIBLE"),
                "eligibility_score":  row8.get("eligibility_score", 100),
                "overall_status":     row8.get("eligibility_status", "ELIGIBLE"),
            }
        else:
            stage8_data = {"overall_status": "ELIGIBLE", "eligibility_score": 100}
            logger.warning("[S12] Stage 8 not found — assuming ELIGIBLE.")

        # ── 3. Load Stage 9 technical scorecard ────────────────────────────────
        row9 = db.fetch(
            "SELECT score_json, quality_score, qcbs_quality_contribution, grade "
            "FROM stage9_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row9:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 9 (technical scoring) not found for {tender_id}.",
            }
        if row9.get("score_json"):
            stage9_data = json.loads(row9["score_json"])
        else:
            stage9_data = {}
        # Ensure top-level fields exist even if score_json was partial
        stage9_data.setdefault("quality_score", float(row9["quality_score"]))
        stage9_data.setdefault("qcbs_quality_contribution",
                               float(row9["qcbs_quality_contribution"]))
        stage9_data.setdefault("grade", row9["grade"])
        stage9_data.setdefault("tender_id", tender_id)

        logger.info(
            f"[S12] Stage 9 | Quality: {stage9_data['quality_score']}/100 | "
            f"Contribution: {stage9_data['qcbs_quality_contribution']}/70"
        )

        # ── 4. Load Stage 10 financial scorecard ───────────────────────────────
        row10 = db.fetch(
            "SELECT score_json, financial_score, qcbs_financial_contribution, "
            "total_bid_value_inr, budget_utilization_pct "
            "FROM stage10_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row10:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 10 (financial evaluation) not found for {tender_id}.",
            }
        if row10.get("score_json"):
            stage10_data = json.loads(row10["score_json"])
        else:
            stage10_data = {}
        stage10_data.setdefault("financial_score",
                                float(row10["financial_score"]))
        stage10_data.setdefault("qcbs_financial_contribution",
                                float(row10["qcbs_financial_contribution"]))
        stage10_data.setdefault("total_bid_inr",
                                float(row10.get("total_bid_value_inr", 0)))
        stage10_data.setdefault("tender_id", tender_id)

        logger.info(
            f"[S12] Stage 10 | Financial: {stage10_data['financial_score']}/100 | "
            f"Contribution: {stage10_data['qcbs_financial_contribution']}/30"
        )

        # ── 5. Load Stage 11 decision report ───────────────────────────────────
        row11 = db.fetch(
            "SELECT report_json, final_qcbs_score, award_decision, "
            "decision_confidence FROM stage11_outputs WHERE tender_id = ?",
            tender_id
        )
        if not row11:
            return {
                "status":  STATUS_FAILED,
                "message": f"Stage 11 (decision engine) not found for {tender_id}.",
            }
        if row11.get("report_json"):
            stage11_data = json.loads(row11["report_json"])
        else:
            stage11_data = {}
        stage11_data.setdefault("final_qcbs_score",
                                float(row11["final_qcbs_score"]))
        stage11_data.setdefault("award_decision", row11["award_decision"])
        stage11_data.setdefault("tender_id", tender_id)

        logger.info(
            f"[S12] Stage 11 | Final: {stage11_data['final_qcbs_score']}/100 | "
            f"Decision: {stage11_data['award_decision']}"
        )

        # ── 6. Run ReflectionAgent ─────────────────────────────────────────────
        agent  = ReflectionAgent()
        result = agent.process(
            tender_id      = tender_id,
            stage9_data    = stage9_data,
            stage10_data   = stage10_data,
            stage11_data   = stage11_data,
            stage8_data    = stage8_data,
            tender_summary = tender_summary,
        )

        if result["status"] == STATUS_FAILED:
            return {
                "stage_number": 12, "stage": STAGE_12, "agent": agent.name,
                "status":       STATUS_FAILED,
                "message":      f"ReflectionAgent failed: {result['message']}",
            }

        report     = result["validation_report"]
        is_clean   = result["is_clean"]
        crit_count = result["critical_count"]
        warn_count = result["warning_count"]

        # ── 7. Save intermediate report ────────────────────────────────────────
        db.save_json_output(tender_id, "stage_12_validation_report", report)
        logger.info(
            f"[S12] Report saved | Rules: {report['total_rules']} | "
            f"Passed: {report['passed']} | Failed: {report['failed']} | "
            f"Clean: {is_clean}"
        )

        # ── 8. HITL — Reflection Review ────────────────────────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "REFLECTION_REVIEW",
            tender_id   = tender_id,
            data        = {"report": report, "output": report},
            skip_hitl   = skip_hitl,
        )

        report["hitl_decision"] = "APPROVED" if decision["approved"] else "REJECTED"
        report["hitl_reviewer"] = decision["reviewer_id"]
        report["hitl_note"]     = decision.get("note", "")

        if not decision["approved"]:
            logger.warning(
                f"[S12] Validation REJECTED by {decision['reviewer_id']}: "
                f"{decision['note']}"
            )
            db.save_json_output(tender_id, "stage_12_validation_report", report)
            return {
                "stage_number":     12, "stage": STAGE_12, "agent": agent.name,
                "status":           STATUS_FAILED,
                "total_rules":      report["total_rules"],
                "passed_count":     report["passed"],
                "failed_count":     report["failed"],
                "critical_count":   crit_count,
                "warning_count":    warn_count,
                "is_clean":         is_clean,
                "validation_report": report,
                "hitl_required":    True,
                "message": (
                    f"Validation rejected by {decision['reviewer_id']}: "
                    f"{decision['note']}"
                ),
            }

        # ── 9. Persist final approved report ───────────────────────────────────
        db.save_json_output(tender_id, "stage_12_validation_report", report)
        db.execute(
            """INSERT OR REPLACE INTO stage12_outputs
               (tender_id, report_json, total_rules, passed_rules,
                failed_rules, is_clean, hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)""",
            [
                tender_id,
                json.dumps(report),
                report["total_rules"],
                report["passed"],
                report["failed"],
                1 if is_clean else 0,
                decision["reviewer_id"],
            ]
        )
        logger.info(
            f"[S12] Phase 12 COMPLETED for {tender_id} | "
            f"Clean: {is_clean} | Critical: {crit_count} | Warnings: {warn_count}"
        )

        return {
            "stage_number":       12,
            "stage":              STAGE_12,
            "agent":              agent.name,
            "status":             STATUS_COMPLETED,
            "total_rules":        report["total_rules"],
            "passed_count":       report["passed"],
            "failed_count":       report["failed"],
            "critical_count":     crit_count,
            "warning_count":      warn_count,
            "is_clean":           is_clean,
            "validated_scores":   result["validated_scores"],
            "validation_report":  report,
            "hitl_required":      True,
            "hitl_approved":      True,
            "message": (
                f"Reflection complete. "
                f"{report['total_rules']} rules: {report['passed']} passed, "
                f"{report['failed']} failed. "
                f"{'Pipeline is CLEAN ✅' if is_clean else f'{crit_count} CRITICAL issues ❌'}."
            ),
            "output": {
                "report": f"outputs/{tender_id}/stage_12_validation_report.json",
            }
        }

    except Exception as e:
        logger.error(f"[S12] Exception: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 12 error: {e}"}
