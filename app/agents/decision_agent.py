"""
DecisionAgent — Phase 11: Decision Engine (QCBS / L1)
======================================================
Location: app/agents/decision_agent.py

Consolidates Stage 9 (quality) + Stage 10 (financial) scores,
applies the QCBS formula or L1 logic, and produces a final
award decision with LLM-generated narrative justification.

QCBS Formula:
  Final Score = Quality_Score × 0.70 + Financial_Score × 0.30

Decision Thresholds:
  AWARD             ≥ 70 — Proceed to contract award
  CONDITIONAL_AWARD  55–69 — Award with specific conditions
  SHORTLIST          50–54 — Second-round negotiation
  REJECT             < 50 — Bid disqualified

L1 Logic (alternative):
  Lowest evaluated financial bid wins (quality must clear min threshold)
  Min quality threshold = 60 for L1 eligibility
"""
import json
from datetime import datetime
from app.core.logger    import get_logger
from app.core.constants import (
    QCBS_QUALITY_WEIGHT, QCBS_FINANCIAL_WEIGHT,
    EVAL_METHOD_QCBS, EVAL_METHOD_L1,
)
from app.services.llm_service import LLMService

logger = get_logger(__name__)

AWARD_THRESHOLD             = 70.0
CONDITIONAL_AWARD_THRESHOLD = 55.0
SHORTLIST_THRESHOLD         = 50.0

DECISION_NARRATIVE_PROMPT = """
You are a senior government tender evaluation officer writing the official
award decision narrative for a competitive bid.

Tender: {tender_title}
Evaluation Method: {eval_method}

QCBS Scorecard:
  Quality Score     : {quality_score}/100 (Weight: 70%) -> Contribution: {quality_contrib}/70
  Financial Score   : {financial_score}/100 (Weight: 30%) -> Contribution: {financial_contrib}/30
  FINAL QCBS Score  : {final_score}/100

Eligibility Status  : {eligibility_status} (Score: {eligibility_score}%)
Award Decision      : {award_decision}

Price Matrix Summary:
{price_summary}

Task: Return ONLY the JSON object below — no text before or after the braces.
The award_narrative field must contain your full 3-4 paragraph formal justification
in government procurement language.

{{
  "award_narrative": "Full 3-4 paragraph formal award justification",
  "decision_confidence": "HIGH | MEDIUM | LOW",
  "conditions": [
    "Any specific conditions attached to the award (empty list if clean AWARD)"
  ],
  "risk_flags": [
    "Any residual risks for procurement officer to monitor post-award"
  ],
  "next_steps": [
    "Issue Letter of Intent (LOI) within 7 working days",
    "Finalize contract within 30 days of LOI",
    "Request performance security (5% of contract value)",
    "Conduct kick-off meeting within 14 days of contract signing"
  ]
}}

Rules:
1. Use formal government procurement language throughout award_narrative.
2. conditions = [] for a clean AWARD with no issues.
3. next_steps must be specific and actionable.
4. Output ONLY the JSON — zero characters outside the outer braces.
"""


class DecisionAgent:
    """Phase 11 Agent — Decision Engine (QCBS/L1)."""
    name = "DecisionAgent"

    def __init__(self):
        self.llm = LLMService()
        logger.info(f"[{self.name}] Initialized | "
                    f"QCBS: {QCBS_QUALITY_WEIGHT}Q + {QCBS_FINANCIAL_WEIGHT}F")

    def process(
        self,
        tender_id:              str,
        tender_summary:         dict,
        quality_score:          float,
        quality_contribution:   float,
        financial_score:        float,
        financial_contribution: float,
        eligibility_status:     str   = "ELIGIBLE",
        eligibility_score:      float = 100.0,
        price_matrix:           dict  = None,
        eval_method:            str   = EVAL_METHOD_QCBS,
    ) -> dict:
        logger.info(
            f"[{self.name}] ── Computing Final Decision for {tender_id} "
            f"[Method: {eval_method}] ──"
        )

        # ── Compute Final Score ───────────────────────────────────────────────
        if eval_method == EVAL_METHOD_QCBS:
            final_score = round(quality_contribution + financial_contribution, 2)
        else:
            # L1: financial score wins if quality clears 60
            final_score = round(financial_score, 2) if quality_score >= 60 else 0.0
            if quality_score < 60:
                logger.warning(f"[{self.name}] L1: Quality {quality_score}<60 — disqualified.")

        logger.info(f"[{self.name}] Final {eval_method} Score: {final_score}/100")

        # ── Award Decision ────────────────────────────────────────────────────
        if eligibility_status == "NOT_ELIGIBLE":
            award_decision = "REJECT"
            logger.warning(f"[{self.name}] Override REJECT — NOT_ELIGIBLE (Stage 8).")
        elif final_score >= AWARD_THRESHOLD:
            award_decision = "AWARD"
        elif final_score >= CONDITIONAL_AWARD_THRESHOLD:
            award_decision = "CONDITIONAL_AWARD"
        elif final_score >= SHORTLIST_THRESHOLD:
            award_decision = "SHORTLIST"
        else:
            award_decision = "REJECT"

        logger.info(f"[{self.name}] Award Decision: {award_decision}")

        # ── LLM Narrative ─────────────────────────────────────────────────────
        logger.info(f"[{self.name}] Generating award narrative...")
        price_summary = self._build_price_summary(price_matrix)

        prompt = DECISION_NARRATIVE_PROMPT.format(
            tender_title       = tender_summary.get("title", "AI/Robotics CoE Tender"),
            eval_method        = eval_method,
            quality_score      = quality_score,
            quality_contrib    = quality_contribution,
            financial_score    = financial_score,
            financial_contrib  = financial_contribution,
            final_score        = final_score,
            eligibility_status = eligibility_status,
            eligibility_score  = eligibility_score,
            award_decision     = award_decision,
            price_summary      = price_summary,
        )
        llm = self._run_llm(prompt)

        logger.info(
            f"[{self.name}] Scoring complete | Final: {final_score}/100 | "
            f"Decision: {award_decision} | Confidence: {llm.get('decision_confidence','N/A')}"
        )

        report = {
            "tender_id":              tender_id,
            "decided_at":             datetime.now().strftime("%Y-%m-%dT%H:%M:%S+05:30"),
            "evaluation_method":      eval_method,
            "quality_score":          quality_score,
            "quality_contribution":   quality_contribution,
            "financial_score":        financial_score,
            "financial_contribution": financial_contribution,
            "final_qcbs_score":       final_score,
            "eligibility_status":     eligibility_status,
            "eligibility_score":      eligibility_score,
            "award_decision":         award_decision,
            "decision_confidence":    llm.get("decision_confidence", "HIGH"),
            "award_narrative":        llm.get("award_narrative", ""),
            "conditions":             llm.get("conditions", []),
            "risk_flags":             llm.get("risk_flags", []),
            "next_steps":             llm.get("next_steps", []),
            "hitl_decision":          None,
            "hitl_reviewer":          None,
        }

        return {
            "status":             "COMPLETED",
            "report":             report,
            "final_qcbs_score":   final_score,
            "award_decision":     award_decision,
            "decision_confidence": llm.get("decision_confidence", "HIGH"),
            "message": (
                f"Decision engine: Final QCBS {final_score}/100. "
                f"Decision: {award_decision}. "
                f"Confidence: {llm.get('decision_confidence','HIGH')}."
            ),
        }

    def _build_price_summary(self, price_matrix: dict) -> str:
        if not price_matrix:
            return "Price matrix not available."
        cats = price_matrix.get("categories", [])
        lines = [
            f"  {c['category']}: Rs. {c.get('bid_amount_cr',0):.2f} Cr ({c.get('verdict','FAIR')})"
            for c in cats[:5]
        ]
        lines.append(
            f"  TOTAL: Rs. {price_matrix.get('total_bid_cr',0):.2f} Cr "
            f"/ Budget Rs. {price_matrix.get('budget_ceiling_cr',25):.2f} Cr "
            f"({price_matrix.get('budget_utilization_pct',0):.1f}% utilized)"
        )
        return "\n".join(lines)

    def _run_llm(self, prompt: str) -> dict:
        try:
            result = self.llm.generate_json(prompt, max_tokens=2500)
            if result:
                return result
        except Exception as e:
            logger.warning(f"[{self.name}] LLM narrative failed (non-fatal): {e}")
        return {
            "award_narrative":     "Award decision determined by QCBS formula evaluation.",
            "decision_confidence": "MEDIUM",
            "conditions":          [],
            "risk_flags":          [],
            "next_steps":          [
                "Issue Letter of Intent within 7 working days.",
                "Finalize contract within 30 days of LOI.",
                "Request 5% performance security.",
                "Conduct kick-off meeting within 14 days of contract signing.",
            ],
        }
