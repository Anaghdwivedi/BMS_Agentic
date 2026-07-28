"""
ScoringAgent — Phase 9: Technical Evaluation (QCBS)
=====================================================
Location: app/agents/scoring_agent.py

Evaluates the submitted Technical Qualification (TQ) bid package across
5 QCBS quality dimensions using a single structured LLM call.

QCBS Quality Dimensions (Total = 100 pts):
  ┌─────────────────────────────────────────────┬──────┐
  │ Dimension                                   │ Max  │
  ├─────────────────────────────────────────────┼──────┤
  │ 1. Experience & Past References             │  25  │
  │ 2. Team Composition & Qualifications        │  20  │
  │ 3. Technical Approach & Methodology         │  25  │
  │ 4. Understanding of Requirements            │  15  │
  │ 5. Risk Mitigation & Innovation             │  15  │
  └─────────────────────────────────────────────┴──────┘
  Quality Score = sum of all dimensions (0-100)
  QCBS Contribution = Quality Score × 0.70
"""
import json
from datetime import datetime
from app.core.logger      import get_logger
from app.core.constants   import QCBS_QUALITY_WEIGHT
from app.services.llm_service import LLMService

logger = get_logger(__name__)

# ── Dimension definitions ─────────────────────────────────────────────────────
DIMENSIONS = [
    {
        "id":          "experience",
        "name":        "Experience & Past References",
        "max_score":   25,
        "description": (
            "Evaluate depth and relevance of past projects: government AI/Robotics CoE "
            "deployments, project values, client credibility, completion records. "
            "Award 20-25 for 3+ large government projects. 10-19 for some relevant work. "
            "0-9 for no relevant experience."
        ),
    },
    {
        "id":          "team",
        "name":        "Team Composition & Qualifications",
        "max_score":   20,
        "description": (
            "Evaluate CVs, certifications, domain expertise. Look for PhD/Master's in AI/ML, "
            "PMP-certified managers, 5+ years relevant experience per role. "
            "Award 16-20 for an excellent multidisciplinary team. 8-15 for adequate. 0-7 for weak."
        ),
    },
    {
        "id":          "methodology",
        "name":        "Technical Approach & Methodology",
        "max_score":   25,
        "description": (
            "Evaluate the implementation methodology, phases, Gantt alignment, hardware spec "
            "precision (A100 GPU, networking), AI lab design. "
            "Award 20-25 for detailed phased plan with clear deliverables. "
            "10-19 for adequate. 0-9 for vague."
        ),
    },
    {
        "id":          "understanding",
        "name":        "Understanding of Requirements",
        "max_score":   15,
        "description": (
            "Evaluate alignment with BOT model, corrigendum awareness, scope comprehension. "
            "Does the bid acknowledge BOT conditions? Does it cite corrigendum changes? "
            "Award 12-15 for comprehensive. 6-11 for partial. 0-5 for missing."
        ),
    },
    {
        "id":          "innovation",
        "name":        "Risk Mitigation & Innovation",
        "max_score":   15,
        "description": (
            "Evaluate proactive risk management plan, supply chain backup, performance guarantees, "
            "innovative features beyond minimum specification. "
            "Award 12-15 for detailed risk plan with mitigations. 6-11 for basic. 0-5 for generic."
        ),
    },
]

SCORING_PROMPT = """
You are an expert government tender technical evaluator using the QCBS framework.

Tender Requirements (for reference):
{tender_summary}

Submitted Technical Qualification (TQ) Package:
{tq_package}

Task: Score the TQ package across the following 5 dimensions. Be fair, consistent and specific.
Return ONLY valid JSON with this exact structure:

{{
  "dimension_scores": [
    {{
      "id": "experience",
      "name": "Experience & Past References",
      "max_score": 25,
      "awarded_score": 0,
      "percentage": 0,
      "justification": "Specific reason for score based on TQ content",
      "evidence_found": ["specific quote or reference from TQ"],
      "gaps": ["what is missing or weak"]
    }},
    {{
      "id": "team",
      "name": "Team Composition & Qualifications",
      "max_score": 20,
      "awarded_score": 0,
      "percentage": 0,
      "justification": "...",
      "evidence_found": [],
      "gaps": []
    }},
    {{
      "id": "methodology",
      "name": "Technical Approach & Methodology",
      "max_score": 25,
      "awarded_score": 0,
      "percentage": 0,
      "justification": "...",
      "evidence_found": [],
      "gaps": []
    }},
    {{
      "id": "understanding",
      "name": "Understanding of Requirements",
      "max_score": 15,
      "awarded_score": 0,
      "percentage": 0,
      "justification": "...",
      "evidence_found": [],
      "gaps": []
    }},
    {{
      "id": "innovation",
      "name": "Risk Mitigation & Innovation",
      "max_score": 15,
      "awarded_score": 0,
      "percentage": 0,
      "justification": "...",
      "evidence_found": [],
      "gaps": []
    }}
  ],
  "strengths": ["Top 3 strengths of this bid"],
  "weaknesses": ["Top 3 weaknesses of this bid"],
  "overall_assessment": "2-3 sentence summary of technical quality"
}}

Scoring Rules:
1. awarded_score MUST NOT exceed max_score for that dimension.
2. percentage = (awarded_score / max_score) × 100 (round to 1 decimal).
3. justification must reference specific content from the TQ package.
4. Be consistent — similar quality bids should score similarly.
5. Return ONLY the JSON, no text before or after.

Dimension Guidance:
{dimension_guidance}
"""


class ScoringAgent:
    """
    Phase 9 Agent — QCBS Technical Evaluation.

    Scores the TQ bid package across 5 weighted dimensions and
    computes the QCBS quality contribution (score × 0.70).
    """
    name = "ScoringAgent"

    def __init__(self):
        self.llm = LLMService()
        logger.info(f"[{self.name}] Initialized | QCBS Quality Weight: {QCBS_QUALITY_WEIGHT}")

    def process(
        self,
        tender_id:      str,
        tender_summary: dict,
        tq_package:     dict,
    ) -> dict:
        """
        Score the TQ package using QCBS methodology.

        Args:
            tender_id      : The tender ID
            tender_summary : Final approved tender summary
            tq_package     : Stage 7 TQ package dict

        Returns:
            dict: {
                "status": "COMPLETED" | "FAILED",
                "scorecard": {...},
                "quality_score": float,
                "qcbs_quality_contribution": float,
                "grade": str,
                "message": str
            }
        """
        logger.info(f"[{self.name}] ── Starting QCBS Technical Scoring for {tender_id} ──")

        # Prepare context
        tender_str = json.dumps({
            "eligibility_criteria":    tender_summary.get("eligibility_criteria", []),
            "technical_requirements":  tender_summary.get("technical_requirements", []),
            "scope_of_work":           tender_summary.get("scope_of_work", "")[:500],
            "special_conditions":      tender_summary.get("special_conditions", []),
        }, indent=2)

        tq_str = json.dumps({
            "executive_summary":             str(tq_package.get("executive_summary", ""))[:400],
            "understanding_of_requirements": tq_package.get("understanding_of_requirements", ""),
            "technical_approach":            tq_package.get("technical_approach", ""),
            "methodology":                   tq_package.get("methodology", [])[:4],
            "team_composition":              tq_package.get("team_composition", [])[:5],
            "past_project_references":       tq_package.get("past_project_references", [])[:5],
            "compliance_matrix":             tq_package.get("compliance_matrix", [])[:8],
            "risk_mitigation_plan":          tq_package.get("risk_mitigation_plan", [])[:4],
            "unique_value_proposition":      tq_package.get("unique_value_proposition", ""),
        }, indent=2)

        dim_guidance = "\n".join(
            f"  {d['id'].upper()} (max {d['max_score']} pts): {d['description']}"
            for d in DIMENSIONS
        )

        prompt = SCORING_PROMPT.format(
            tender_summary     = tender_str,
            tq_package         = tq_str,
            dimension_guidance = dim_guidance,
        )

        logger.info(f"[{self.name}] Running LLM scoring call...")
        raw = self.llm.generate_json(prompt, max_tokens=4000)

        if not raw or "dimension_scores" not in raw:
            logger.error(f"[{self.name}] LLM did not return valid scoring structure.")
            return self._fail("LLM scoring call did not return valid dimension_scores structure.")

        # ── Validate & normalise scores ───────────────────────────────────────
        dim_map = {d["id"]: d["max_score"] for d in DIMENSIONS}
        total_awarded = 0
        total_max     = sum(d["max_score"] for d in DIMENSIONS)

        for dim in raw["dimension_scores"]:
            dim_id    = dim.get("id", "")
            max_score = dim_map.get(dim_id, 25)
            awarded   = min(max(float(dim.get("awarded_score", 0)), 0), max_score)
            dim["awarded_score"] = round(awarded, 1)
            dim["percentage"]    = round((awarded / max_score) * 100, 1) if max_score else 0
            total_awarded       += awarded

        quality_score             = round(total_awarded, 1)
        qcbs_quality_contribution = round(quality_score * QCBS_QUALITY_WEIGHT, 2)
        grade                     = self._compute_grade(quality_score)

        logger.info(
            f"[{self.name}] ✅ Scoring complete | "
            f"Quality: {quality_score}/{total_max} | "
            f"QCBS Contribution: {qcbs_quality_contribution} | "
            f"Grade: {grade}"
        )

        scorecard = {
            "tender_id":                   tender_id,
            "scored_at":                   datetime.now().strftime("%Y-%m-%dT%H:%M:%S+05:30"),
            "quality_score":               quality_score,
            "quality_score_max":           total_max,
            "quality_percentage":          round((quality_score / total_max) * 100, 1),
            "qcbs_quality_weight":         QCBS_QUALITY_WEIGHT,
            "qcbs_quality_contribution":   qcbs_quality_contribution,
            "grade":                       grade,
            "dimension_scores":            raw["dimension_scores"],
            "strengths":                   raw.get("strengths", []),
            "weaknesses":                  raw.get("weaknesses", []),
            "overall_assessment":          raw.get("overall_assessment", ""),
            "hitl_decision":               None,
            "hitl_reviewer":               None,
        }

        return {
            "status":                    "COMPLETED",
            "scorecard":                 scorecard,
            "quality_score":             quality_score,
            "qcbs_quality_contribution": qcbs_quality_contribution,
            "grade":                     grade,
            "message": (
                f"QCBS technical scoring complete. "
                f"Quality score: {quality_score}/100. "
                f"QCBS contribution: {qcbs_quality_contribution}/70. "
                f"Grade: {grade}."
            ),
        }

    def _compute_grade(self, score: float) -> str:
        """Map quality score to QCBS grade."""
        if score >= 85:  return "A"
        if score >= 70:  return "B"
        if score >= 55:  return "C"
        return "D"

    def _fail(self, message: str) -> dict:
        return {
            "status":                    "FAILED",
            "scorecard":                 None,
            "quality_score":             0,
            "qcbs_quality_contribution": 0,
            "grade":                     "F",
            "message":                   message,
        }
