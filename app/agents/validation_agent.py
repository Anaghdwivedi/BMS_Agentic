"""
ValidationAgent — Phase 8: Bid Opening & Eligibility Validation
================================================================
Location: app/agents/validation_agent.py

Two-layer validation engine:

  Layer 1 — Rule Engine (deterministic, instant, zero LLM cost):
      Checks each eligibility criterion directly from DB data.

  Layer 2 — LLM Discrepancy Checker (single call, nuanced):
      Analyzes the TQ text for gaps not caught by rules.

Output:
  - overall_status: ELIGIBLE | CONDITIONALLY_ELIGIBLE | NOT_ELIGIBLE
  - eligibility_score: 0-100
  - passed_criteria, failed_criteria, missing_documents, discrepancies
  - recommendation: PROCEED | SEEK_CLARIFICATION | REJECT
"""
import json
import re
from datetime import datetime
from app.core.logger   import get_logger
from app.services.llm_service import LLMService

logger = get_logger(__name__)

# ── Scoring thresholds ────────────────────────────────────────────────────────
ELIGIBLE_THRESHOLD              = 80   # ≥80 + no CRITICAL fail → ELIGIBLE
CONDITIONALLY_ELIGIBLE_THRESHOLD = 60  # 60-79 → CONDITIONALLY_ELIGIBLE

# ── LLM discrepancy prompt ────────────────────────────────────────────────────
DISCREPANCY_PROMPT = """
You are a government tender eligibility evaluator performing a TQ opening check.

Tender Eligibility Requirements:
{eligibility_criteria}

Submitted TQ Package (Technical Qualification):
{tq_summary}

Submitted PQ Package (Financial Bid):
{pq_summary}

Task: Identify any discrepancies, gaps, or contradictions between what the
tender requires and what the submitted bid provides. Return ONLY valid JSON.

{{
  "discrepancies": [
    {{
      "field": "Field name (e.g. Turnover, Experience, ISO cert)",
      "tender_requires": "What the tender mandates",
      "bid_states": "What the bid claims/shows",
      "severity": "CRITICAL | HIGH | MEDIUM | LOW",
      "flag": "DISQUALIFYING | WARNING | INFORMATIONAL"
    }}
  ],
  "overall_assessment": "One paragraph summary of eligibility status",
  "additional_missing_items": ["Any missing items not in the mandatory checklist"]
}}

Rules:
1. Return ONLY valid JSON.
2. CRITICAL/DISQUALIFYING = bid should be rejected outright.
3. HIGH/WARNING = clarification needed before progression.
4. Only flag real issues — don't fabricate problems.
5. If no discrepancies found, return empty arrays with a positive assessment.
"""


class ValidationAgent:
    """
    Phase 8 Agent — Bid Opening & Eligibility Validation.

    Validates submitted TQ + PQ packages against tender eligibility
    criteria using both deterministic rules and LLM analysis.
    """
    name = "ValidationAgent"

    def __init__(self):
        self.llm = LLMService()
        logger.info(f"[{self.name}] Initialized.")

    def process(
        self,
        tender_id:      str,
        tender_summary: dict,
        plan:           dict,
        tq_package:     dict,
        pq_package:     dict,
    ) -> dict:
        """
        Run full eligibility validation.

        Args:
            tender_id      : The tender ID
            tender_summary : Final approved summary (post-corrigendum Stage 5)
            plan           : Stage 6 bid preparation plan (checklist)
            tq_package     : Stage 7 TQ package
            pq_package     : Stage 7 PQ package

        Returns:
            dict: Full eligibility report.
        """
        logger.info(f"[{self.name}] ── Starting Eligibility Validation for {tender_id} ──")

        eligibility_criteria = tender_summary.get("eligibility_criteria", [])
        mandatory_checklist  = [
            item for item in plan.get("checklist", [])
            if item.get("mandatory")
        ]

        # ── Layer 1: Rule Engine ──────────────────────────────────────────────
        passed, failed, missing = self._run_rule_engine(
            eligibility_criteria, mandatory_checklist, tq_package, pq_package
        )
        logger.info(
            f"[{self.name}] Rule engine: "
            f"{len(passed)} passed | {len(failed)} failed | {len(missing)} missing docs"
        )

        # ── Layer 2: LLM Discrepancy Checker ─────────────────────────────────
        logger.info(f"[{self.name}] Running LLM discrepancy analysis...")
        discrepancies, llm_assessment, llm_extra_missing = self._run_llm_check(
            eligibility_criteria, tq_package, pq_package
        )
        logger.info(f"[{self.name}] LLM analysis: {len(discrepancies)} discrepancies found.")

        # Merge missing documents
        all_missing = list(set(missing + llm_extra_missing))

        # ── Score Calculation ─────────────────────────────────────────────────
        total_checks    = len(passed) + len(failed)
        has_critical    = any(f.get("severity") == "CRITICAL" for f in failed)
        has_critical   |= any(d.get("severity") == "CRITICAL" for d in discrepancies)
        critical_disq   = any(d.get("flag") == "DISQUALIFYING" for d in discrepancies)

        if total_checks > 0:
            base_score = round((len(passed) / total_checks) * 100)
        else:
            base_score = 100

        # Deduct for discrepancies
        for d in discrepancies:
            sev = d.get("severity", "LOW")
            base_score -= {"CRITICAL": 20, "HIGH": 10, "MEDIUM": 5, "LOW": 2}.get(sev, 0)
        score = max(0, min(100, base_score))

        # ── Overall Status ────────────────────────────────────────────────────
        if critical_disq or (has_critical and score < ELIGIBLE_THRESHOLD):
            status         = "NOT_ELIGIBLE"
            recommendation = "REJECT"
        elif score >= ELIGIBLE_THRESHOLD and not has_critical:
            status         = "ELIGIBLE"
            recommendation = "PROCEED"
        else:
            status         = "CONDITIONALLY_ELIGIBLE"
            recommendation = "SEEK_CLARIFICATION"

        logger.info(
            f"[{self.name}] ✅ Validation complete | "
            f"Status: {status} | Score: {score}% | Recommendation: {recommendation}"
        )

        report = {
            "tender_id":        tender_id,
            "evaluated_at":     datetime.now().strftime("%Y-%m-%dT%H:%M:%S+05:30"),
            "overall_status":   status,
            "eligibility_score": score,
            "recommendation":   recommendation,
            "passed_criteria":  passed,
            "failed_criteria":  failed,
            "missing_documents": all_missing,
            "discrepancies":    discrepancies,
            "llm_assessment":   llm_assessment,
            "rule_engine_summary": {
                "total_checks":  total_checks,
                "passed":        len(passed),
                "failed":        len(failed),
                "critical_fail": has_critical,
            },
            "hitl_decision":  None,
            "hitl_reviewer":  None,
        }

        return {
            "status":    "COMPLETED",
            "report":    report,
            "message":   (
                f"Eligibility validation complete. Status: {status}. "
                f"Score: {score}%. Recommendation: {recommendation}."
            ),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # LAYER 1 — RULE ENGINE
    # ─────────────────────────────────────────────────────────────────────────

    def _run_rule_engine(
        self,
        eligibility_criteria: list,
        mandatory_checklist:  list,
        tq_package:           dict,
        pq_package:           dict,
    ):
        """Run deterministic rule checks against eligibility criteria."""
        passed  = []
        failed  = []
        missing = []

        compliance_matrix = tq_package.get("compliance_matrix", [])
        compliance_map    = {
            str(c.get("requirement", "") or "").lower(): c
            for c in compliance_matrix
            if isinstance(c, dict)
        }

        emd_details       = pq_package.get("emd_details", {}) or {}
        tq_text           = json.dumps(tq_package).lower()

        # ── Rule 1: EMD submitted ─────────────────────────────────────────────
        emd_amount = str(emd_details.get("amount", "") or "")
        if emd_amount and any(k in emd_amount.lower() for k in ["10", "lakh", "lakhs"]):
            passed.append({
                "criterion": "EMD Submitted",
                "value":     emd_amount,
                "status":    "PASS",
                "severity":  "CRITICAL",
            })
        else:
            failed.append({
                "criterion": "EMD Submitted",
                "value":     emd_amount or "Not found",
                "status":    "FAIL",
                "severity":  "CRITICAL",
                "note":      "EMD of Rs. 10 Lakhs is mandatory.",
            })

        # ── Rule 2: Check each eligibility criterion via compliance matrix ────
        for criterion in eligibility_criteria:
            # Defensive: criterion may be an int/None/dict after corrigendum
            # patch or LLM glitch; coerce to a meaningful string.
            if not criterion:
                continue
            if isinstance(criterion, dict):
                criterion = criterion.get("text") or criterion.get("summary") or str(criterion)
            criterion = str(criterion)
            criterion_lower = criterion.lower()
            matched         = None

            # Look for matching entry in compliance matrix
            for key, entry in compliance_map.items():
                if any(word in key for word in criterion_lower.split()[:3]):
                    matched = entry
                    break

            # Also check raw TQ text for keyword presence
            keywords = self._extract_keywords(criterion_lower)
            in_tq    = any(kw in tq_text for kw in keywords)

            if matched and matched.get("status") == "COMPLIANT":
                passed.append({
                    "criterion": criterion,
                    "value":     matched.get("our_response", "See TQ compliance matrix"),
                    "status":    "PASS",
                    "severity":  self._criterion_severity(criterion_lower),
                })
            elif in_tq:
                passed.append({
                    "criterion": criterion,
                    "value":     "Referenced in TQ document",
                    "status":    "PASS",
                    "severity":  self._criterion_severity(criterion_lower),
                })
            else:
                sev = self._criterion_severity(criterion_lower)
                failed.append({
                    "criterion": criterion,
                    "value":     "Not found in TQ submission",
                    "status":    "FAIL",
                    "severity":  sev,
                    "note":      f"Tender requires: {criterion}",
                })

        # ── Rule 3: Mandatory checklist docs coverage ─────────────────────────
        tq_sections = set(tq_package.keys())
        pq_sections = set(pq_package.keys())
        all_sections = tq_sections | pq_sections

        for item in mandatory_checklist:
            if not isinstance(item, dict):
                continue
            doc     = str(item.get("document", "") or "")
            cat     = str(item.get("category", "") or "")
            doc_key = doc.lower().replace(" ", "_")

            # Check if document category is at least covered
            cat_covered = (
                (cat == "TECHNICAL" and "methodology" in all_sections) or
                (cat == "FINANCIAL" and "boq" in all_sections) or
                (cat == "LEGAL"     and "compliance_matrix" in all_sections) or
                (cat == "SUPPORTING" and "team_composition" in all_sections)
            )

            if not cat_covered and doc_key not in tq_text:
                missing.append(doc)

        return passed, failed, missing

    def _extract_keywords(self, criterion: str) -> list:
        """Extract the most relevant keywords from a criterion string."""
        stopwords = {"in", "of", "for", "the", "a", "an", "and", "or", "with",
                     "must", "be", "is", "are", "has", "have", "to", "from"}
        words = [w.strip(".,();:") for w in criterion.split() if len(w) > 3]
        return [w for w in words if w not in stopwords][:5]

    def _criterion_severity(self, criterion_lower: str) -> str:
        """Infer severity from the criterion text."""
        critical_keywords = [
            "turnover", "experience", "year", "iso", "blacklist",
            "emd", "security", "bot", "eligib"
        ]
        for kw in critical_keywords:
            if kw in criterion_lower:
                return "CRITICAL"
        return "HIGH"

    # ─────────────────────────────────────────────────────────────────────────
    # LAYER 2 — LLM DISCREPANCY CHECKER
    # ─────────────────────────────────────────────────────────────────────────

    def _run_llm_check(
        self,
        eligibility_criteria: list,
        tq_package:           dict,
        pq_package:           dict,
    ) -> tuple:
        """Run LLM analysis to catch discrepancies not found by rules."""
        try:
            tq_summary = {
                "compliance_matrix":         tq_package.get("compliance_matrix", [])[:8],
                "understanding":             tq_package.get("understanding_of_requirements", ""),
                "unique_value_proposition":  tq_package.get("unique_value_proposition", ""),
                "executive_summary":         str(tq_package.get("executive_summary", ""))[:500],
            }
            pq_summary = {
                "total_bid_value":  pq_package.get("total_bid_value", ""),
                "emd_details":      pq_package.get("emd_details", {}),
                "bid_validity_days": pq_package.get("bid_validity_days", 0),
                "boq_count":        len(pq_package.get("boq", [])),
            }

            prompt = DISCREPANCY_PROMPT.format(
                eligibility_criteria = json.dumps(eligibility_criteria, indent=2),
                tq_summary           = json.dumps(tq_summary, indent=2),
                pq_summary           = json.dumps(pq_summary, indent=2),
            )

            result = self.llm.generate_json(prompt, max_tokens=2048)
            if not result:
                return [], "LLM analysis unavailable.", []

            discrepancies   = result.get("discrepancies", [])
            assessment      = result.get("overall_assessment", "")
            extra_missing   = result.get("additional_missing_items", [])
            return discrepancies, assessment, extra_missing

        except Exception as e:
            logger.warning(f"[{self.name}] LLM check failed (non-fatal): {e}")
            return [], "LLM discrepancy analysis could not be completed.", []
