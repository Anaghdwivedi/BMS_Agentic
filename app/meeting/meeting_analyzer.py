import json
from typing import List, Dict, Any
from app.services.llm_service import LLMService
from app.core.logger import get_logger

logger = get_logger(__name__)

MEETING_ANALYZER_PROMPT = """
Analyze the meeting transcript below and respond with ONLY a JSON object. 
Your task is to:
1. Provide an executive summary.
2. Identify key discussion points, decisions made, action items, and next steps.
3. Identify meeting sentiment.
4. Cross-reference with Phase 2 Queries (if provided) and determine their resolution status.
5. Identify NEW queries or concerns raised during the meeting.

PHASE 2 QUERIES:
{phase2_queries}

TRANSCRIPT:
{transcript}

Return ONLY this JSON structure:
{{
  "executive_summary": "Concise summary",
  "key_discussion_points": [],
  "decisions_made": [],
  "action_items": [
      {{ "action": "text", "by_whom": "BIDDER/OFFICIAL" }}
  ],
  "meeting_sentiment": "Positive/Neutral/Negative",
  "next_steps": [],
  "resolved_queries": [
    {{
      "query_id": "original_id",
      "original_query": "text",
      "answer_from_meeting": "text",
      "status": "FULLY_RESOLVED/PARTIALLY_RESOLVED/UNRESOLVED"
    }}
  ],
  "new_queries": [
    {{
      "question": "text",
      "category": "Technical/Financial/etc",
      "priority": "HIGH/MEDIUM/LOW"
    }}
  ]
}}
"""

UNRESOLVED_ISSUES_PROMPT = """
You are analyzing a meeting transcript to find UNRESOLVED issues.

An unresolved issue is any problem, blocker, concern, open question, disagreement,
or pending decision that was brought up during the meeting but was NOT concluded,
assigned, or resolved by the end of the meeting.

Do NOT include items that were:
- Clearly decided upon
- Assigned as action items with an owner and deadline
- Listed as next steps with a clear plan

Already-resolved items for reference:
{summary_snippet}

TRANSCRIPT:
{transcript}

Respond with ONLY a JSON array. Each element must have these exact keys:
  "issue"           - a concise description of the unresolved item (1-2 sentences)
  "context"         - the relevant quote or context from the transcript
  "raised_by"       - speaker name who raised it, or "Unknown"
  "suggested_owner" - person who should follow up (if mentioned), else "TBD"
  "priority"        - one of: "High", "Medium", "Low"

If there are no unresolved issues, return an empty array: []
"""

class MeetingAnalyzer:
    """
    Analyzes meeting transcripts for query resolution and new insights.
    Uses Claude-based prompts for advanced detection of unresolved issues.
    """

    def __init__(self):
        self.llm = LLMService()

    def analyze(self, transcript: str, phase2_queries: List[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Main logic for summarizing and mapping meeting discussions.
        """
        logger.info("[MeetingAnalyzer] Running LLM analysis on transcript...")
        
        # Take first 80k chars to fit context window
        context_transcript = transcript[:80000]

        prompt = MEETING_ANALYZER_PROMPT.format(
            phase2_queries = json.dumps(phase2_queries or [], indent=2),
            transcript     = context_transcript
        )

        try:
            result = self.llm.generate_json(prompt, system="Expert Bid Analyst", max_tokens=4000)
            
            # Step 2: Identify unresolved issues specifically
            unresolved = self.identify_unresolved_issues(context_transcript, result)
            result["unresolved_issues"] = unresolved
            
            return result
        except Exception as e:
            logger.error(f"[MeetingAnalyzer] Analysis failed: {e}")
            return {
                "executive_summary": "Analysis failed.",
                "resolved_queries": [],
                "new_queries": [],
                "decisions_made": [],
                "action_items": [],
                "unresolved_issues": []
            }

    def identify_unresolved_issues(self, transcript: str, summary: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Specialized detection of open-ended problems or open questions.
        """
        logger.info("[MeetingAnalyzer] Identifying unresolved issues...")
        
        summary_snippet = json.dumps({
            "action_items":   summary.get("action_items", []),
            "decisions_made": summary.get("decisions_made", []),
            "next_steps":     summary.get("next_steps", []),
        }, indent=2)

        prompt = UNRESOLVED_ISSUES_PROMPT.format(
            summary_snippet = summary_snippet,
            transcript      = transcript[:80000]
        )

        try:
            issues = self.llm.generate_json(prompt, system="Expert Problem Resolver", max_tokens=2000)
            return issues if isinstance(issues, list) else []
        except Exception as e:
            logger.warning(f"[MeetingAnalyzer] Unresolved issues detection skipped: {e}")
            return []
