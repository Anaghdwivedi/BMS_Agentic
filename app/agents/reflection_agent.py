"""
ReflectionAgent — Phase 12: Reflection & Guardrails
=====================================================
Location: app/agents/reflection_agent.py

Post-decision quality gate that validates the entire pipeline output.
Uses deterministic rules (no LLM) to detect:
  - QCBS arithmetic errors
  - Score inconsistencies across stages
  - Missing data fields
  - Financial integrity violations
  - Decision logic violations
  - LLM hallucinations in narrative text

Produces a validated result set with clean, rule-compliant scores.
"""
import json
from datetime import datetime
from app.core.logger    import get_logger
from app.core.constants import QCBS_QUALITY_WEIGHT, QCBS_FINANCIAL_WEIGHT
from app.guardrails.rules import run_all_rules

logger = get_logger(__name__)


class ReflectionAgent:
    """
    Phase 12 Agent — Reflection & Guardrails.

    Runs 30+ deterministic validation rules on the combined outputs
    of Stages 8–11 and produces a validated result set.
    """
    name = "ReflectionAgent"

    def __init__(self):
        logger.info(f"[{self.name}] Initialized | "
                    f"QCBS: {QCBS_QUALITY_WEIGHT}Q + {QCBS_FINANCIAL_WEIGHT}F")

    def process(
        self,
        tender_id:      str,
        stage9_data:    dict,
        stage10_data:   dict,
        stage11_data:   dict,
        stage8_data:    dict,
        tender_summary: dict,
    ) -> dict:
        """
        Run all validation rules and produce a validation report.

        Args:
            tender_id:      The tender ID
            stage9_data:    Stage 9 technical scorecard JSON
            stage10_data:   Stage 10 financial scorecard JSON
            stage11_data:   Stage 11 decision report JSON
            stage8_data:    Stage 8 eligibility report JSON
            tender_summary: Original/amended tender summary

        Returns:
            dict: {
                "status": "COMPLETED" | "FAILED",
                "validation_report": { ... },
                "message": str,
            }
        """
        logger.info(f"[{self.name}] ── Starting Reflection for {tender_id} ──")

        try:
            # ── Run all rules ─────────────────────────────────────────────────
            all_results = run_all_rules(
                tender_id       = tender_id,
                stage9_scorecard  = stage9_data,
                stage10_scorecard = stage10_data,
                stage11_report    = stage11_data,
                stage8_report     = stage8_data,
                tender_summary    = tender_summary,
            )

            # ── Classify results ──────────────────────────────────────────────
            total_rules = len(all_results)
            passed      = [r for r in all_results if r["passed"]]
            failed      = [r for r in all_results if not r["passed"]]

            critical_failures = [r for r in failed if r["severity"] == "CRITICAL"]
            warning_flags     = [r for r in failed if r["severity"] == "WARNING"]
            info_flags        = [r for r in failed if r["severity"] == "INFO"]

            is_clean = len(critical_failures) == 0

            logger.info(
                f"[{self.name}] Rules executed: {total_rules} | "
                f"Passed: {len(passed)} | Failed: {len(failed)} | "
                f"Critical: {len(critical_failures)} | "
                f"Warnings: {len(warning_flags)} | Clean: {is_clean}"
            )

            # ── Build validated scores (canonical values from upstream) ───────
            validated_scores = self._build_validated_scores(
                stage9_data, stage10_data, stage11_data, stage8_data
            )

            # ── Build validation report ───────────────────────────────────────
            validation_report = {
                "tender_id":          tender_id,
                "validated_at":       datetime.now().strftime("%Y-%m-%dT%H:%M:%S+05:30"),
                "total_rules":        total_rules,
                "passed":             len(passed),
                "failed":             len(failed),
                "critical_failures":  critical_failures,
                "warning_flags":      warning_flags,
                "info_flags":         info_flags,
                "all_results":        all_results,
                "is_clean":           is_clean,
                "validated_scores":   validated_scores,
                "hitl_decision":      None,
                "hitl_reviewer":      None,
            }

            status_msg = (
                f"Reflection complete. "
                f"{total_rules} rules executed: {len(passed)} passed, {len(failed)} failed. "
                f"Critical failures: {len(critical_failures)}. "
                f"{'Pipeline output is CLEAN ✅' if is_clean else f'{len(critical_failures)} CRITICAL issues found ❌'}."
            )

            if critical_failures:
                logger.warning(
                    f"[{self.name}] ❌ {len(critical_failures)} CRITICAL failures detected:"
                )
                for cf in critical_failures:
                    logger.warning(f"  [{cf['rule_id']}] {cf['message']}")

            return {
                "status":            "COMPLETED",
                "validation_report": validation_report,
                "total_rules":       total_rules,
                "passed_count":      len(passed),
                "failed_count":      len(failed),
                "critical_count":    len(critical_failures),
                "warning_count":     len(warning_flags),
                "is_clean":          is_clean,
                "validated_scores":  validated_scores,
                "message":           status_msg,
            }

        except Exception as e:
            logger.error(f"[{self.name}] Exception: {e}")
            return {
                "status":  "FAILED",
                "message": f"Reflection agent error: {e}",
            }

    def _build_validated_scores(
        self,
        stage9_data:  dict,
        stage10_data: dict,
        stage11_data: dict,
        stage8_data:  dict,
    ) -> dict:
        """
        Build a canonical validated score set from upstream data.
        These are the 'source of truth' scores extracted directly from
        each stage's own output (not the downstream copy).
        """
        # Source-of-truth from each stage
        quality_score      = float(stage9_data.get("quality_score", 0))
        financial_score    = float(stage10_data.get("financial_score", 0))
        eligibility_status = stage8_data.get("overall_status",
                                stage8_data.get("eligibility_status", "ELIGIBLE"))
        eligibility_score  = float(stage8_data.get("eligibility_score", 0))

        # Recompute contributions from scratch (no trust in downstream copies)
        quality_contribution   = round(quality_score * QCBS_QUALITY_WEIGHT, 2)
        financial_contribution = round(financial_score * QCBS_FINANCIAL_WEIGHT, 2)
        final_qcbs_score       = round(quality_contribution + financial_contribution, 2)

        # Grade
        if quality_score >= 85:
            grade = "A"
        elif quality_score >= 70:
            grade = "B"
        elif quality_score >= 55:
            grade = "C"
        else:
            grade = "D"

        # Award decision (recomputed)
        if eligibility_status == "NOT_ELIGIBLE":
            award_decision = "REJECT"
        elif final_qcbs_score >= 70:
            award_decision = "AWARD"
        elif final_qcbs_score >= 55:
            award_decision = "CONDITIONAL_AWARD"
        elif final_qcbs_score >= 50:
            award_decision = "SHORTLIST"
        else:
            award_decision = "REJECT"

        return {
            "quality_score":             quality_score,
            "quality_contribution":      quality_contribution,
            "financial_score":           financial_score,
            "financial_contribution":    financial_contribution,
            "final_qcbs_score":          final_qcbs_score,
            "grade":                     grade,
            "eligibility_status":        eligibility_status,
            "eligibility_score":         eligibility_score,
            "award_decision":            award_decision,
            "evaluation_method":         stage11_data.get("evaluation_method", "QCBS"),
            "total_bid_cr":              stage10_data.get("total_bid_cr",
                                            round(float(stage10_data.get("total_bid_inr", 0)) / 1e7, 2)),
            "budget_ceiling_cr":         float(stage10_data.get("budget_ceiling_cr", 25.0)),
            "note": "Scores recomputed by ReflectionAgent from upstream stage outputs.",
        }
