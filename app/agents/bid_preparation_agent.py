"""
BidPreparationAgent — Phase 7: Bid Document Drafting
======================================================
Location: app/agents/bid_preparation_agent.py

Reads Stage 6 bid preparation plan + final tender summary (post-corrigendum)
and generates two bid packages using LLM:

  1. Technical Qualification (TQ) Package:
       - Executive Summary, Technical Approach, Methodology
       - Team Composition, Implementation Timeline
       - Past References, Compliance Matrix

  2. Price Qualification (PQ) / Financial Package:
       - Bill of Quantities (BOQ) with pricing
       - Payment Schedule (50-30-20%)
       - EMD/Bid Security details, Bid Validity
"""
import json
from app.core.logger import get_logger
from app.services.llm_service import LLMService

logger = get_logger(__name__)

# ── TQ Prompt ─────────────────────────────────────────────────────────────────

TQ_PROMPT = """
You are a senior bid writer for a government technology tender.

Tender Requirements (final, post-corrigendum):
{tender_summary}

Bid Preparation Plan (Stage 6):
{plan_summary}

Company Profile (Our Credentials):
{company_summary}

Task: Draft the Technical Qualification (TQ) bid package. Return ONLY valid JSON.

{{
  "executive_summary": "2-3 paragraph company introduction and bid overview",
  "understanding_of_requirements": "Brief paragraph showing understanding of the tender scope",
  "technical_approach": "Our overall technical strategy for this engagement",
  "methodology": [
    {{"phase": "Phase name", "duration": "X months", "activities": ["activity 1", "activity 2"], "deliverables": ["deliverable 1"]}}
  ],
  "team_composition": [
    {{"role": "Project Manager", "qualifications": "PMP certified, 10+ years", "responsibility": "Overall project delivery"}}
  ],
  "implementation_timeline": [
    {{"week": "Week 1-2", "milestone": "Site preparation and setup", "status": "PLANNED"}}
  ],
  "past_project_references": [
    {{"project": "Project name", "client": "Client name", "value": "Rs. X Crores", "year": "2023", "relevance": "Similar AI/Robotics CoE setup"}}
  ],
  "compliance_matrix": [
    {{"requirement": "Requirement from tender", "our_response": "How we meet it", "status": "COMPLIANT"}}
  ],
  "unique_value_proposition": "What differentiates our bid from competitors",
  "risk_mitigation_plan": [
    {{"risk": "Risk description", "mitigation": "Our mitigation strategy"}}
  ]
}}

Rules:
1. Return ONLY valid JSON — no text before or after.
2. Be professional and EXTREMELY concise (max 15 words per description field).
3. Include at least 5 compliance matrix items covering eligibility criteria.
4. Methodology must cover the full project lifecycle.
5. Keep all values realistic for a Rs. 25 Crore AI/Robotics CoE project.
"""

# ── PQ Prompt ─────────────────────────────────────────────────────────────────

PQ_PROMPT = """
You are a senior financial bid writer for a government technology tender.

Tender Requirements (final, post-corrigendum):
{tender_summary}

Bid Preparation Plan (Stage 6):
{plan_summary}

Company Profile (Our Credentials):
{company_summary}

Task: Draft the Price Qualification (PQ) / Financial Bid package. Return ONLY valid JSON.

{{
  "total_bid_value": "Rs. XX Crores",
  "total_bid_value_inr": 0,
  "currency": "INR",
  "boq": [
    {{
      "sl_no": 1,
      "item_description": "Item name",
      "category": "HARDWARE | SOFTWARE | SERVICES | TRAINING | INFRASTRUCTURE",
      "quantity": 1,
      "unit": "Nos/Lot/Months",
      "unit_price_inr": 0,
      "total_price_inr": 0,
      "remarks": "Brief remark"
    }}
  ],
  "payment_schedule": [
    {{"milestone": "Hardware Delivery & Installation", "percentage": 50, "amount_inr": 0, "trigger": "Upon successful installation"}},
    {{"milestone": "System Commissioning & Go-Live", "percentage": 30, "amount_inr": 0, "trigger": "Upon successful commissioning"}},
    {{"milestone": "Final Acceptance & Handover", "percentage": 20, "amount_inr": 0, "trigger": "Upon acceptance certificate"}}
  ],
  "emd_details": {{
    "amount": "Rs. 10,00,000",
    "amount_inr": 1000000,
    "mode": "Demand Draft / Bank Guarantee",
    "validity_days": 180
  }},
  "bid_validity_days": 180,
  "financial_assumptions": ["Assumption 1", "Assumption 2"],
  "taxes_and_duties": "GST @ 18% applicable on services; hardware as per actual",
  "price_basis": "Firm price, not subject to escalation during contract period"
}}

Rules:
1. Return ONLY valid JSON — no text before or after.
2. Total bid value must not exceed Rs. 25 Crores (2,50,00,000 INR).
3. BOQ must cover: Hardware, Software licenses, Service/Installation, Training, O&M.
4. Payment schedule must follow 50%-30%-20% structure.
5. Be concise in item descriptions to ensure the full JSON structure is returned.
6. All numeric fields must be actual numbers, not strings.
"""


class BidPreparationAgent:
    """
    Phase 7 Agent — Bid Document Drafting.

    Generates Technical (TQ) and Financial (PQ) bid packages from
    the approved tender summary and Stage 6 preparation plan.
    """
    name = "BidPreparationAgent"

    def __init__(self):
        self.llm = LLMService()
        logger.info(f"[{self.name}] Initialized.")

    def process(self, tender_id: str, summary: dict, plan: dict, company_profile=None) -> dict:
        """
        Generate TQ and PQ bid packages.

        Args:
            tender_id       : The tender identifier
            summary         : Final approved tender summary (post-corrigendum)
            plan            : Stage 6 bid preparation plan dict
            company_profile : Optional company profile context. Accepts either
                              a plain-text string (new format, from
                              input/company/company_master.txt) or a dict
                              (legacy format) for backward compatibility.

        Returns:
            dict: {
                "status": "COMPLETED" | "FAILED",
                "tq_package": {...},
                "pq_package": {...},
                "message": str
            }
        """
        logger.info(f"[{self.name}] ── Starting Bid Document Drafting for {tender_id} ──")

        # Prepare context strings (cap to avoid token overflow)
        tender_str = json.dumps(summary, indent=2)[:5000]
        if company_profile is None:
            company_str = "N/A"
        elif isinstance(company_profile, str):
            company_str = company_profile[:5000]
        else:
            company_str = json.dumps(company_profile, indent=2)[:5000]
        plan_str    = json.dumps({
            "checklist":  plan.get("checklist",  [])[:10],
            "milestones": plan.get("milestones", [])[:8],
            "risk_areas": plan.get("risk_areas", [])[:5],
            "key_requirements_summary": plan.get("key_requirements_summary", ""),
        }, indent=2)

        # ── LLM Call 1: Technical Qualification Package ───────────────────────
        logger.info(f"[{self.name}] Generating Technical Qualification (TQ) package...")
        tq_prompt = TQ_PROMPT.format(
            tender_summary  = tender_str,
            plan_summary    = plan_str,
            company_summary = company_str
        )
        tq_package = self.llm.generate_json(tq_prompt, max_tokens=4000)

        if not tq_package or "compliance_matrix" not in tq_package:
            logger.error(f"[{self.name}] TQ package generation failed.")
            return self._fail("LLM did not return a valid TQ package structure.")

        logger.info(
            f"[{self.name}] ✅ TQ Package generated | "
            f"Compliance items: {len(tq_package.get('compliance_matrix', []))} | "
            f"Methodology phases: {len(tq_package.get('methodology', []))}"
        )

        # ── LLM Call 2: Price Qualification Package ───────────────────────────
        logger.info(f"[{self.name}] Generating Price Qualification (PQ) package...")
        pq_prompt = PQ_PROMPT.format(
            tender_summary  = tender_str,
            plan_summary    = plan_str,
            company_summary = company_str
        )
        pq_package = self.llm.generate_json(pq_prompt, max_tokens=4000)

        if not pq_package or "boq" not in pq_package:
            logger.error(f"[{self.name}] PQ package generation failed.")
            return self._fail("LLM did not return a valid PQ package structure.")

        logger.info(
            f"[{self.name}] ✅ PQ Package generated | "
            f"BOQ items: {len(pq_package.get('boq', []))} | "
            f"Total bid: {pq_package.get('total_bid_value', 'N/A')}"
        )

        return {
            "status":     "COMPLETED",
            "tq_package": tq_package,
            "pq_package": pq_package,
            "message": (
                f"Bid packages generated: TQ ({len(tq_package.get('compliance_matrix',[]))} "
                f"compliance items), PQ ({len(pq_package.get('boq',[]))} BOQ items, "
                f"{pq_package.get('total_bid_value','N/A')})."
            ),
        }

    def _fail(self, message: str) -> dict:
        return {
            "status":     "FAILED",
            "tq_package": None,
            "pq_package": None,
            "message":    message,
        }
