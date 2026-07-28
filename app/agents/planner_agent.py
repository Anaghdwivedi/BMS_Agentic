"""
PlannerAgent — Phase 6: Bid Preparation Planning
==================================================
Location: app/agents/planner_agent.py

Reads the final approved tender summary (post-corrigendum) and generates:
  1. Document Checklist   — Every mandatory/supporting document to submit
  2. Milestone Plan       — Backwards from submission deadline
  3. Risk Summary         — Gap areas that need urgently attention

The agent uses a structured JSON prompt to ensure consistent output.
"""
import json
from datetime import datetime
from app.core.logger import get_logger
from app.services.llm_service import LLMService

logger = get_logger(__name__)

# ── Prompt ────────────────────────────────────────────────────────────────────

PLAN_PROMPT = """
You are a Bid Strategy Planner for a government tender.

Tender Summary (post-corrigendum):
{tender_summary}

Today's Date: {today}
Submission Deadline (extract from tender if available): {deadline}

Your task: Generate a complete, actionable bid preparation plan. Return ONLY valid JSON.

{{
  "submission_deadline": "DD/MM/YYYY or 'Not specified'",
  "checklist": [
    {{
      "document": "Document name",
      "category": "LEGAL | TECHNICAL | FINANCIAL | SUPPORTING",
      "mandatory": true,
      "description": "Brief description of what's needed",
      "assigned_to": "Role e.g. Legal Team, Finance Team, Technical Lead",
      "days_to_collect": 5
    }}
  ],
  "milestones": [
    {{
      "milestone": "Milestone description",
      "days_before_deadline": 30,
      "responsible": "Role / Team",
      "priority": "HIGH | MEDIUM | LOW"
    }}
  ],
  "risk_areas": [
    {{
      "risk": "Risk description",
      "severity": "CRITICAL | HIGH | MEDIUM",
      "mitigation": "Mitigation action"
    }}
  ],
  "key_requirements_summary": "2-3 sentence summary of the most critical eligibility and technical requirements from the corrigendum."
}}

Rules:
1. Return ONLY valid JSON — no text before or after.
2. LIMITS: Max 20 Checklist items, Max 8 Milestones, Max 5 Risk Areas.
3. Be EXTREMELY CONCISE in descriptions (max 10 words each).
4. Extract the actual submission deadline from the tender summary if present.
5. Include ALL mandatory documents implied by eligibility criteria (ISO certs, turnover certs, IT returns, etc.).
6. Identify at least 3 risk areas from the CRITICAL corrigendum changes.
"""


class PlannerAgent:
    """
    Phase 6 Agent — Bid Preparation Planning.

    Converts tender summary + corrigendum changes into an actionable
    project plan for the bid team.
    """
    name = "PlannerAgent"

    def __init__(self):
        self.llm = LLMService()
        logger.info(f"[{self.name}] Initialized.")

    def process(self, tender_id: str, summary: dict) -> dict:
        """
        Generate a bid preparation plan from the approved tender summary.

        Args:
            tender_id : The tender identifier
            summary   : The fully approved tender summary dict (post-corrigendum)

        Returns:
            dict: {
                "status": "COMPLETED" | "FAILED",
                "output": {checklist, milestones, risk_areas, ...},
                "message": str
            }
        """
        logger.info(f"[{self.name}] ── Starting Bid Preparation Planning for {tender_id} ──")

        # Extract deadline from summary if parseable
        deadline = self._extract_deadline(summary)
        today    = datetime.now().strftime("%d/%m/%Y")

        # Selective summary to avoid token bloat
        context = {
            "title": summary.get("title", "unknown"),
            "eligibility_criteria": summary.get("eligibility_criteria", [])[:30], # Top 30
            "technical_requirements": summary.get("technical_requirements", [])[:20], # Top 20
            "timeline": summary.get("timeline", "Not specified"),
            "budget": summary.get("budget", "Not specified"),
            "special_conditions": summary.get("special_conditions", [])[:15], # Top 15
        }

        prompt = PLAN_PROMPT.format(
            tender_summary = json.dumps(context, indent=2),
            today          = today,
            deadline       = deadline,
        )

        logger.info(f"[{self.name}] Calling LLM for bid plan generation...")
        result = self.llm.generate_json(prompt, max_tokens=4000)

        if not result or "checklist" not in result:
            logger.error(f"[{self.name}] LLM returned invalid plan structure.")
            return self._fail("LLM did not return a valid plan structure.")

        checklist  = result.get("checklist",  [])
        milestones = result.get("milestones", [])
        risks      = result.get("risk_areas", [])

        logger.info(
            f"[{self.name}] ✅ Plan generated | "
            f"Checklist: {len(checklist)} | "
            f"Milestones: {len(milestones)} | "
            f"Risks: {len(risks)}"
        )

        return {
            "status":  "COMPLETED",
            "output":  result,
            "message": (
                f"Bid preparation plan generated: {len(checklist)} checklist items, "
                f"{len(milestones)} milestones, {len(risks)} risk areas identified."
            ),
        }

    def _extract_deadline(self, summary: dict) -> str:
        """Try to extract submission deadline from the summary timeline field."""
        timeline = summary.get("timeline", "")
        # Look for dd/mm/yyyy pattern
        import re
        matches = re.findall(r"\d{2}/\d{2}/\d{4}", timeline)
        if matches:
            return matches[0]
        # Fallback: look for common keywords
        for segment in str(timeline).split("("):
            if "submission" in segment.lower() or "last date" in segment.lower():
                dates = re.findall(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}", segment)
                if dates:
                    return dates[0]
        return "Not specified — check tender document"

    def _fail(self, message: str) -> dict:
        return {
            "status":  "FAILED",
            "output":  None,
            "message": message,
        }
