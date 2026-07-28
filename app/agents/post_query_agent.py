"""
Post-Query Agent — Phase 4
===========================
Location: app/agents/post_query_agent.py

Takes Phase 3 output and:
1. Picks up unresolved queries from meeting
2. Picks up new queries raised in meeting
3. Refines + rephrases them professionally
4. Prioritizes by severity
5. Drafts follow-up email
6. HITL gate for approval
"""
import json
from datetime import datetime, timedelta

from app.core.constants import (
    AGENT_POST_QUERY, STATUS_COMPLETED, STATUS_FAILED,
    HITL_EMAIL_APPROVAL, HITL_TIMEOUT_SECONDS,
)
from app.core.logger import get_logger
from app.services.llm_service import LLMService

logger = get_logger(__name__)


# ── Prompts ────────────────────────────────────────────────────────────────────

REFINE_SYSTEM = """
You are a senior bid manager refining pre-bid queries after a meeting.
Your goal is to make unresolved and new queries more precise and professional.
"""

REFINE_PROMPT = """
After a pre-bid meeting, these queries remain unresolved or were newly raised.
Refine them into clear, professional queries suitable for official follow-up.

UNRESOLVED QUERIES (from original list, not addressed in meeting):
{unresolved_json}

NEW QUERIES (raised during meeting, need official written response):
{new_queries_json}

MEETING CONTEXT:
{meeting_summary}

For each query:
1. Keep the core concern but make it more precise
2. Add specific reference to meeting if discussed
3. Assign priority based on impact on bid qualification
4. Suggest the type of response needed

Return ONLY this JSON:
{{
  "refined_queries": [
    {{
      "id": 1,
      "original_source": "unresolved" or "new_from_meeting",
      "category": "Eligibility/Technical/Financial/Timeline/Legal",
      "question": "Refined professional query text",
      "priority": "HIGH/MEDIUM/LOW",
      "reason": "Why this needs official clarification",
      "response_needed": "Written confirmation / Clarification / Relaxation / Timeline",
      "meeting_reference": "If discussed in meeting, what was said"
    }}
  ],
  "summary": "2-line summary of pending issues"
}}

Return ONLY JSON. No explanation. No markdown.
"""

EMAIL_SYSTEM = """
You are a professional bid manager writing a formal follow-up email
after a pre-bid meeting. Be concise and professional.
"""

FOLLOWUP_EMAIL_PROMPT = """
Draft a formal follow-up email after a pre-bid meeting.

TENDER TITLE: {title}
TENDER REF: {tender_ref}
COMPANY NAME: {company_name}
MEETING DATE: {meeting_date}
QUERIES TO FOLLOW UP:
{queries_text}

Return ONLY this JSON:
{{
  "subject": "Follow-up on Pre-Bid Meeting Queries — {title} — {tender_ref}",
  "body": "Complete formal email text",
  "to": "",
  "cc": ""
}}

Email structure:
1. Thank for the meeting
2. Reference meeting date and tender
3. State these queries need written clarification
4. List all queries numbered
5. Request response before bid submission deadline
6. Professional closing

Return ONLY JSON.
"""


class PostQueryAgent:
    """
    Phase 4 — Post-Meeting Query Refinement Agent

    Input:
        data["stage_3"]    → Stage 3 output (meeting analysis)
        data["stage_2"]    → Stage 2 output (original queries)
        data["tender_id"]  → Tender reference
        data["tender_ref"] → Tender number

    Output:
        refined_queries + follow-up email + HITL
    """

    def __init__(self):
        self.name = AGENT_POST_QUERY
        self.llm  = LLMService()

    def process(self, data: dict) -> dict:
        logger.info(f"[{self.name}] ── Phase 4 Starting ──────────────────────")

        tender_id  = data.get("tender_id", "unknown")
        tender_ref = data.get("tender_ref", "REF-TBD")

        # ── Get Phase 3 data ──────────────────────────────────────
        stage_3 = data.get("stage_3", {})
        if not stage_3:
            return self._fail("No Stage 3 output found. Run Meeting Agent first.")

        s3_output = stage_3.get("output", stage_3)
        analysis  = s3_output.get("analysis", {})

        # ── Get unresolved + new queries ──────────────────────────
        # Stage 3 emits the key as "unresolved_issues"; fall back to "unresolved_queries"
        # for forward compatibility if Stage 3 is ever updated.
        unresolved   = analysis.get("unresolved_issues") or analysis.get("unresolved_queries", [])
        new_queries  = analysis.get("new_queries", [])
        meeting_sum  = analysis.get("meeting_summary", "")
        meeting_date = s3_output.get("meeting_date", datetime.now().strftime("%Y-%m-%d"))

        logger.info(
            f"[{self.name}] Unresolved: {len(unresolved)} | "
            f"New from meeting: {len(new_queries)}"
        )

        # ── If nothing to follow up ───────────────────────────────
        if not unresolved and not new_queries:
            logger.info(f"[{self.name}] No pending queries — all resolved in meeting!")
            return {
                "agent":          self.name,
                "status":         STATUS_COMPLETED,
                "tender_id":      tender_id,
                "query_count":    0,
                "refined_queries": [],
                "email_draft":    None,
                "hitl":           None,
                "message":        "All queries resolved in meeting. No follow-up needed!",
                "next_stage":     "Stage 5 — Corrigendum Agent",
            }

        # ── Get company + tender info ──────────────────────────────
        company, tender_title = self._get_context(data)

        # ── Step 1: Refine queries ────────────────────────────────
        refined = self._refine_queries(unresolved, new_queries, meeting_sum)
        if not refined:
            # Fallback: use raw queries without refinement
            refined = self._build_fallback_queries(unresolved, new_queries)

        logger.info(f"[{self.name}] Refined {len(refined)} queries")

        # ── Step 2: Draft follow-up email ─────────────────────────
        email = self._draft_followup_email(
            refined, tender_title, tender_ref,
            company.get("company_name", "[Company Name]"),
            meeting_date
        )
        logger.info(f"[{self.name}] Follow-up email drafted")

        # ── Step 3: HITL gate ─────────────────────────────────────
        auto_at = datetime.utcnow() + timedelta(seconds=HITL_TIMEOUT_SECONDS)
        hitl = {
            "type":        HITL_EMAIL_APPROVAL,
            "status":      "PENDING",
            "stage":       4,
            "auto_send_at": auto_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "message": (
                f"Review {len(refined)} follow-up queries. "
                f"Approve email to send officially. "
                f"Auto-sends in 3 hours if no action."
            ),
        }

        logger.info(f"[{self.name}] ── Phase 4 Complete ────────────────────────")

        return {
            "agent":           self.name,
            "status":          STATUS_COMPLETED,
            "tender_id":       tender_id,
            "tender_ref":      tender_ref,
            "meeting_date":    meeting_date,
            "unresolved_count": len(unresolved),
            "new_count":       len(new_queries),
            "query_count":     len(refined),
            "refined_queries": refined,
            "email_draft":     email,
            "hitl":            hitl,
            "message": (
                f"Phase 4 complete. "
                f"{len(unresolved)} unresolved + {len(new_queries)} new = "
                f"{len(refined)} follow-up queries. "
                f"Email draft ready for approval."
            ),
            "next_stage": "Stage 5 — Corrigendum Agent",
        }

    # ─────────────────────────────────────────────────────────────

    def _get_context(self, data: dict) -> tuple:
        """Get company profile and tender title."""
        company = {}
        title   = "Tender"

        try:
            profile_path = data.get("company_profile_path")
            if profile_path:
                from app.agents.company_agent import CompanyAgent
                company = CompanyAgent().load_profile(profile_path)
        except Exception:
            pass

        try:
            stage_1 = data.get("stage_1", {})
            if stage_1:
                ext   = stage_1.get("extracted") or stage_1.get("output", {}).get("extracted", {})
                title = ext.get("title", "Tender") if ext else "Tender"
        except Exception:
            pass

        return company, title

    def _refine_queries(
        self,
        unresolved:  list,
        new_queries: list,
        meeting_sum: str,
    ) -> list:
        """Refine queries via LLM."""
        prompt = REFINE_PROMPT.format(
            unresolved_json  = json.dumps(unresolved[:10],  indent=2),
            new_queries_json = json.dumps(new_queries[:10], indent=2),
            meeting_summary  = meeting_sum[:500] if meeting_sum else "No summary available.",
        )
        try:
            result = self.llm.generate_json(prompt, system=REFINE_SYSTEM)
            if result and "refined_queries" in result:
                validated = []
                for i, q in enumerate(result["refined_queries"]):
                    q_text = q.get("question")
                    if isinstance(q, dict) and q_text:
                        validated.append({
                            "id":               i + 1,
                            "original_source":  q.get("original_source", "unresolved"),
                            "category":         q.get("category", "General"),
                            "question":         q_text,
                            "priority":         q.get("priority", "MEDIUM"),
                            "reason":           q.get("reason", ""),
                            "response_needed":  q.get("response_needed", "Clarification"),
                            "meeting_reference": q.get("meeting_reference", ""),
                        })
                return validated
        except Exception as e:
            logger.warning(f"[{self.name}] Refine LLM failed: {e}")
        return []

    def _build_fallback_queries(self, unresolved: list, new_queries: list) -> list:
        """Build query list without LLM."""
        refined = []
        idx     = 1

        for q in unresolved:
            query_text = q.get("question") or q.get("original_query") or q.get("query", "")
            if query_text:
                refined.append({
                    "id":              idx,
                    "original_source": "unresolved",
                    "category":        q.get("category", "General"),
                    "question":        query_text,
                    "priority":        q.get("priority", "MEDIUM"),
                    "reason":          "Not resolved in pre-bid meeting",
                    "response_needed": "Written clarification",
                    "meeting_reference": "",
                })
                idx += 1

        for q in new_queries:
            query_text = q.get("question") or q.get("query", "")
            if query_text:
                refined.append({
                    "id":              idx,
                    "original_source": "new_from_meeting",
                    "category":        q.get("topic", q.get("category", "General")),
                    "question":        query_text,
                    "priority":        q.get("priority", "MEDIUM"),
                    "reason":          "Raised during pre-bid meeting",
                    "response_needed": "Official written response",
                    "meeting_reference": "Raised in meeting",
                })
                idx += 1

        return refined

    def _draft_followup_email(
        self,
        queries:      list,
        title:        str,
        tender_ref:   str,
        company_name: str,
        meeting_date: str,
    ) -> dict:
        """Draft follow-up email via LLM."""
        queries_text = ""
        for q in queries:
            src  = "🔴 UNRESOLVED" if q["original_source"] == "unresolved" else "🆕 NEW"
            queries_text += f"Query {q['id']} [{q['category']}] — {q['priority']} — {src}\n"
            queries_text += f"{q['question']}\n"
            if q.get("meeting_reference"):
                queries_text += f"Meeting reference: {q['meeting_reference']}\n"
            queries_text += "\n"

        prompt = FOLLOWUP_EMAIL_PROMPT.format(
            title        = title,
            tender_ref   = tender_ref,
            company_name = company_name,
            meeting_date = meeting_date,
            queries_text = queries_text,
        )

        try:
            result = self.llm.generate_json(prompt, system=EMAIL_SYSTEM)
            if result and "subject" in result and "body" in result:
                return {
                    "subject": result["subject"],
                    "body":    result["body"],
                    "to":      result.get("to", ""),
                    "cc":      result.get("cc", ""),
                }
        except Exception as e:
            logger.warning(f"[{self.name}] Email LLM failed: {e}. Using fallback.")

        return self._fallback_email(title, tender_ref, company_name, meeting_date, queries)

    def _fallback_email(self, title, ref, company, date, queries) -> dict:
        subject = f"Follow-up on Pre-Bid Queries — {title} — {ref}"
        body    = (
            f"Dear Sir/Madam,\n\n"
            f"Sub: Follow-up on Pre-Bid Meeting Queries — {title}\n"
            f"Ref: {ref}\n\n"
            f"We thank you for organizing the pre-bid meeting on {date}.\n\n"
            f"Pursuant to discussions at the meeting, the following queries "
            f"require official written clarification:\n\n"
        )
        for q in queries:
            src   = "(Unresolved)" if q["original_source"] == "unresolved" else "(New Query)"
            body += f"Query {q['id']} [{q['category']}] — {q['priority']} Priority {src}\n"
            body += f"Q: {q['question']}\n\n"

        body += (
            f"We request official written responses to the above queries "
            f"before the bid submission deadline.\n\n"
            f"Thanking you,\n\n{company}"
        )
        return {"subject": subject, "body": body, "to": "", "cc": ""}

    def _fail(self, msg: str) -> dict:
        logger.error(f"[{self.name}] FAILED: {msg}")
        return {"agent": self.name, "status": STATUS_FAILED, "message": msg}
