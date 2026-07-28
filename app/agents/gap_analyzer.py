"""
Gap Analyzer — Phase 2 Core Logic
===================================
Location: app/agents/gap_analyzer.py

Compares tender requirements vs company profile to identify specific gaps.
Uses LLM to perform unstructured comparison and mapping.
"""
import json
from app.core.logger import get_logger
from app.services.llm_service import LLMService

logger = get_logger(__name__)

# ── Prompts ────────────────────────────────────────────────────────────────────

GAP_ANALYSIS_SYSTEM_PROMPT = """
You are a senior government bid consultant. Your job is to identify "gaps" between what a Tender requires and what the Company currently has.

A "gap" occurs when the company might not meet a criteria, or it's borderline.
Severity Levels:
- HIGH: Likely disqualification (e.g., turnover/exp deficit > 20%)
- MEDIUM: Borderline or needs clarification (e.g., missing specific non-mandatory cert)
- LOW: Minor ambiguity

Return ONLY valid JSON in this exact shape:
{
  "risk_level": "HIGH/MEDIUM/LOW",
  "gaps": [
    {
      "gap_type": "turnover_gap/experience_gap/tech_gap/document_gap",
      "tender_requires": "exact requirement from tender",
      "company_has": "what company possesses",
      "severity": "HIGH/MEDIUM/LOW",
      "description": "very brief 1-sentence analysis"
    }
  ]
}

Brevity Rule: Keep 'description' and other text fields extremely concise to ensure complete JSON output.
"""

GAP_ANALYSIS_USER_PROMPT = """
Compare this Tender extract with the Company profile.

TENDER EXTRACT:
{tender_json}

TENDER CONTEXT (relevant chunks):
{tender_context}

COMPANY PROFILE:
{company_context}

Identify all gaps. Return ONLY the JSON.
"""

class GapAnalyzer:
    """
    Core logic to perform comparison analysis using LLM.
    """

    def __init__(self):
        self.llm = LLMService()

    def analyze(self, tender_json: dict, tender_context: str, company_context: str) -> dict:
        """
        Main logic for gap analysis.
        Compares specific fields from the extracted tender JSON with company profile.
        """
        logger.info("[GapAnalyzer] Running LLM Gap Analysis...")
        gap_prompt = GAP_ANALYSIS_USER_PROMPT.format(
            tender_json    = json.dumps(tender_json, indent=2),
            tender_context = tender_context,
            company_context = company_context
        )

        result = self.llm.generate_json(gap_prompt, system=GAP_ANALYSIS_SYSTEM_PROMPT, max_tokens=4000)
        if not result:
            logger.error("[GapAnalyzer] Analysis failed to return valid JSON.")
            return {"risk_level": "UNKNOWN", "gaps": []}

        return result
