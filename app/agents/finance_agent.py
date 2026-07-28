"""
FinanceAgent — Phase 10: Financial Evaluation (QCBS)
======================================================
Location: app/agents/finance_agent.py

Parses the PQ/BOQ package, normalizes prices, computes financial score.

QCBS Financial Framework:
  ┌──────────────────────────────────────────────────────────┐
  │ Financial Score = (Budget_Ceiling / Bid_Price) × 100     │
  │                  capped at 100                           │
  │ QCBS Financial Contribution = Financial Score × 0.30     │
  │                                                          │
  │ Rationale: Bids below budget are rewarded proportionally │
  │ A bid at exactly budget ceiling = 100 points             │
  │ A bid 5% below ceiling ≈ 105 → capped to 100            │
  └──────────────────────────────────────────────────────────┘

Price Matrix (per category):
  HARDWARE   | SOFTWARE | SERVICES | TRAINING | INFRASTRUCTURE | O&M
  Normalized score per category vs market benchmark using LLM.
"""
import json
import re
from datetime import datetime
from app.core.logger    import get_logger
from app.core.constants import QCBS_FINANCIAL_WEIGHT
from app.services.llm_service import LLMService

logger = get_logger(__name__)

# Budget ceiling from tender (Rs. 25 Crores = 250,000,000 INR)
DEFAULT_BUDGET_CEILING_INR = 250_000_000

PRICE_ANALYSIS_PROMPT = """
You are a government tender financial evaluator performing QCBS price analysis.

Tender Budget Ceiling: {budget_ceiling_str}

Submitted Financial Bid (PQ Package):
{pq_summary}

Task: Evaluate the price reasonableness of this bid. Return ONLY valid JSON.

{{
  "category_analysis": [
    {{
      "category": "HARDWARE",
      "bid_amount_inr": 0,
      "market_benchmark_inr": 0,
      "reasonableness_score": 0,
      "verdict": "COMPETITIVE | FAIR | HIGH | VERY_HIGH",
      "note": "Brief explanation"
    }}
  ],
  "total_bid_inr": 0,
  "price_competitiveness": "VERY_COMPETITIVE | COMPETITIVE | FAIR | ABOVE_MARKET",
  "payment_schedule_assessment": "Assessment of 50-30-20% payment schedule",
  "emd_assessment": "Assessment of EMD amount",
  "financial_risks": ["Risk 1", "Risk 2"],
  "financial_strengths": ["Strength 1", "Strength 2"],
  "overall_financial_assessment": "2-3 sentence summary"
}}

Evaluation Rules:
1. reasonableness_score: 0-100 (100 = perfectly market aligned, lower = overpriced)
2. Base market benchmarks on common government IT project rates in India.
3. GPU A100 servers: ~Rs. 7-8 Crores per unit (8x = Rs. 56-64 Crores... adjusted for bulk).
4. Software licenses for 3 years: Rs. 1.5-3 Crores.
5. Services/installation: 8-12% of hardware cost.
6. O&M (3 years): 15-20% of total project cost per year.
7. Return ONLY the JSON. No text before or after.
"""


class FinanceAgent:
    """
    Phase 10 Agent — QCBS Financial Evaluation.

    Parses PQ BOQ, normalizes by category, computes QCBS financial
    score and contribution (score × 0.30).
    """
    name = "FinanceAgent"

    def __init__(self):
        self.llm = LLMService()
        logger.info(f"[{self.name}] Initialized | QCBS Financial Weight: {QCBS_FINANCIAL_WEIGHT}")

    def process(
        self,
        tender_id:        str,
        pq_package:       dict,
        budget_ceiling:   float = DEFAULT_BUDGET_CEILING_INR,
        tender_summary:   dict  = None,
    ) -> dict:
        """
        Evaluate the PQ/BOQ financial package.

        Args:
            tender_id      : The tender ID
            pq_package     : Stage 7 PQ package dict
            budget_ceiling : Budget ceiling in INR (default = Rs. 25 Crores)
            tender_summary : Stage 1 extraction dict; budget is read from it when present
                             and overrides the default budget_ceiling.

        Returns:
            dict with financial_score, qcbs_financial_contribution, price_matrix, etc.
        """
        logger.info(f"[{self.name}] ── Starting Financial Evaluation for {tender_id} ──")

        # Prefer budget extracted from tender summary over the hardcoded default
        if tender_summary and budget_ceiling == DEFAULT_BUDGET_CEILING_INR:
            budget_sources = [
                tender_summary.get("budget", ""),
                str(tender_summary.get("financial_details", {}).get("budget", ""))
                    if isinstance(tender_summary.get("financial_details"), dict) else "",
                tender_summary.get("estimated_cost", ""),
            ]
            for src in budget_sources:
                extracted = self._extract_inr(str(src))
                if extracted > 0:
                    budget_ceiling = extracted
                    logger.info(
                        f"[{self.name}] Budget ceiling from tender summary: "
                        f"Rs. {budget_ceiling / 1e7:.2f} Cr"
                    )
                    break

        # ── Step 1: Parse PQ package ──────────────────────────────────────────
        parsed = self._parse_pq(pq_package)
        logger.info(
            f"[{self.name}] Parsed | BOQ items: {parsed['boq_count']} | "
            f"Total bid: Rs. {parsed['total_bid_inr'] / 1e7:.2f} Crores"
        )

        # ── Step 2: Compute QCBS Financial Score ─────────────────────────────
        total_bid     = parsed["total_bid_inr"]
        if total_bid <= 0:
            total_bid = budget_ceiling  # fallback

        # QCBS: Financial Score = (Budget_Ceiling / Bid_Price) × 100, max 100
        raw_financial_score    = min((budget_ceiling / total_bid) * 100, 100)
        financial_score        = round(raw_financial_score, 2)
        qcbs_financial_contrib = round(financial_score * QCBS_FINANCIAL_WEIGHT, 2)
        budget_utilization_pct = round((total_bid / budget_ceiling) * 100, 1)

        logger.info(
            f"[{self.name}] QCBS Financial Score: {financial_score} | "
            f"Contribution: {qcbs_financial_contrib}/30 | "
            f"Budget utilized: {budget_utilization_pct}%"
        )

        # ── Step 3: LLM Price Analysis ────────────────────────────────────────
        logger.info(f"[{self.name}] Running LLM price analysis...")
        budget_ceiling_str = f"Rs. {budget_ceiling / 1e7:.2f} Crores (INR {budget_ceiling:,.0f})"
        pq_summary = {
            "total_bid_value":   pq_package.get("total_bid_value", ""),
            "total_bid_inr":     total_bid,
            "budget_ceiling":    budget_ceiling_str,
            "boq":               pq_package.get("boq", [])[:10],
            "payment_schedule":  pq_package.get("payment_schedule", []),
            "emd_details":       pq_package.get("emd_details", {}),
            "bid_validity_days": pq_package.get("bid_validity_days", 180),
        }
        llm_result = self._run_llm_analysis(pq_summary, budget_ceiling_str)

        # ── Step 4: Build Price Matrix ────────────────────────────────────────
        price_matrix = self._build_price_matrix(parsed, llm_result, budget_ceiling)

        logger.info(f"[{self.name}] ✅ Financial evaluation complete.")

        return {
            "status":                      "COMPLETED",
            "financial_score":             financial_score,
            "qcbs_financial_contribution": qcbs_financial_contrib,
            "budget_utilization_pct":      budget_utilization_pct,
            "total_bid_inr":               total_bid,
            "budget_ceiling_inr":          budget_ceiling,
            "price_matrix":                price_matrix,
            "llm_analysis":                llm_result,
            "parsed_financials":           parsed,
            "message": (
                f"Financial evaluation complete. "
                f"Bid: Rs. {total_bid/1e7:.2f} Cr / Budget: Rs. 25 Cr "
                f"({budget_utilization_pct}% utilized). "
                f"Financial score: {financial_score}/100. "
                f"QCBS contribution: {qcbs_financial_contrib}/30."
            ),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────────────

    def _parse_pq(self, pq_package: dict) -> dict:
        """Extract and normalize key financial values from PQ package."""
        boq = pq_package.get("boq", [])

        # Try to get total bid value from explicit field first
        total_bid_inr = pq_package.get("total_bid_value_inr", 0)
        if not total_bid_inr:
            total_bid_inr = self._extract_inr(pq_package.get("total_bid_value", ""))
        if not total_bid_inr:
            # Sum from BOQ
            total_bid_inr = sum(
                float(item.get("total_price_inr", 0) or 0)
                for item in boq
            )

        # Category breakdown
        category_totals = {}
        for item in boq:
            cat   = item.get("category", "OTHER")
            price = float(item.get("total_price_inr", 0) or 0)
            category_totals[cat] = category_totals.get(cat, 0) + price

        # Payment schedule
        payment_schedule = pq_package.get("payment_schedule", [])
        payment_pcts     = [p.get("percentage", 0) for p in payment_schedule]

        # EMD
        emd = pq_package.get("emd_details", {})
        emd_inr = float(emd.get("amount_inr", 0) or 0)
        if not emd_inr:
            emd_inr = self._extract_inr(emd.get("amount", ""))

        return {
            "total_bid_inr":    total_bid_inr,
            "boq_count":        len(boq),
            "category_totals":  category_totals,
            "payment_pcts":     payment_pcts,
            "emd_inr":          emd_inr,
            "bid_validity_days": pq_package.get("bid_validity_days", 180),
        }

    def _extract_inr(self, value_str: str) -> float:
        """Extract numeric INR value from strings like 'Rs. 24.85 Crores'."""
        if not value_str:
            return 0.0
        # Remove currency symbols and commas
        s = str(value_str).lower().replace(",", "").replace("rs.", "").replace("rs", "").strip()
        # Find numbers
        nums = re.findall(r"[\d]+\.?\d*", s)
        if not nums:
            return 0.0
        val = float(nums[0])
        # Scale by unit
        if "crore" in s or "cr" in s:
            val *= 1e7
        elif "lakh" in s or "lac" in s:
            val *= 1e5
        return val

    def _run_llm_analysis(self, pq_summary: dict, budget_ceiling_str: str = "Rs. 25.00 Crores") -> dict:
        """Run LLM price reasonableness analysis."""
        try:
            prompt = PRICE_ANALYSIS_PROMPT.format(
                pq_summary         = json.dumps(pq_summary, indent=2),
                budget_ceiling_str = budget_ceiling_str,
            )
            result = self.llm.generate_json(prompt, max_tokens=2000)
            if not result:
                return {"error": "LLM analysis unavailable"}
            return result
        except Exception as e:
            logger.warning(f"[{self.name}] LLM analysis failed (non-fatal): {e}")
            return {"error": str(e)}

    def _build_price_matrix(
        self,
        parsed:          dict,
        llm_result:      dict,
        budget_ceiling:  float,
    ) -> dict:
        """Build the normalized price matrix from parsed + LLM data."""
        category_totals = parsed.get("category_totals", {})
        total_bid       = parsed.get("total_bid_inr", 0)
        cat_analysis    = llm_result.get("category_analysis", [])
        cat_map         = {c.get("category", ""): c for c in cat_analysis}

        rows = []
        for cat, amount in category_totals.items():
            pct_of_total = round((amount / total_bid * 100), 1) if total_bid else 0
            pct_of_budget = round((amount / budget_ceiling * 100), 1) if budget_ceiling else 0
            llm_cat = cat_map.get(cat, {})

            rows.append({
                "category":              cat,
                "bid_amount_inr":        amount,
                "bid_amount_cr":         round(amount / 1e7, 2),
                "pct_of_total_bid":      pct_of_total,
                "pct_of_budget":         pct_of_budget,
                "market_benchmark_inr":  llm_cat.get("market_benchmark_inr", 0),
                "reasonableness_score":  llm_cat.get("reasonableness_score", 75),
                "verdict":               llm_cat.get("verdict", "FAIR"),
                "note":                  llm_cat.get("note", ""),
            })

        # Sort by bid amount descending
        rows.sort(key=lambda x: x["bid_amount_inr"], reverse=True)

        return {
            "categories":                 rows,
            "total_bid_inr":              total_bid,
            "total_bid_cr":               round(total_bid / 1e7, 2),
            "budget_ceiling_cr":          round(budget_ceiling / 1e7, 2),
            "budget_utilization_pct":     parsed.get("budget_utilization_pct",
                                            round(total_bid / budget_ceiling * 100, 1)),
            "savings_inr":                max(0, budget_ceiling - total_bid),
            "savings_cr":                 round(max(0, budget_ceiling - total_bid) / 1e7, 2),
            "payment_schedule_pcts":      parsed.get("payment_pcts", []),
            "emd_inr":                    parsed.get("emd_inr", 0),
            "overall_competitiveness":    llm_result.get("price_competitiveness", "FAIR"),
            "financial_risks":            llm_result.get("financial_risks", []),
            "financial_strengths":        llm_result.get("financial_strengths", []),
            "llm_assessment":             llm_result.get("overall_financial_assessment", ""),
        }

    def _fail(self, message: str) -> dict:
        return {
            "status":                      "FAILED",
            "financial_score":             0,
            "qcbs_financial_contribution": 0,
            "price_matrix":                {},
            "message":                     message,
        }
