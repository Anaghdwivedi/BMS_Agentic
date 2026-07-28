"""
Corrigendum Drafter Service
===========================
Location: app/services/corrigendum_drafter.py

Auto-generates a government-style corrigendum .txt document from the
pre-bid meeting insights (Stage 3 output). Useful when the real
government corrigendum hasn't been issued yet, or as a reference draft.

Output is saved to: input/corrigendum/<tender_id>_auto_corrigendum.txt
"""
import json
import os
from datetime import datetime

from app.services.llm_service import LLMService
from app.core.logger import get_logger

logger = get_logger(__name__)


CORRIGENDUM_DRAFT_PROMPT = """
You are drafting a CORRIGENDUM (amendment document) on behalf of a government
tender authority, based on the clarifications and decisions made during the
pre-bid meeting.

Produce a formal, plain-text corrigendum that a bidder would find useful. The
output MUST be plain text (no markdown, no HTML). Use clear numbered sections.

ORIGINAL TENDER SUMMARY:
{tender_summary}

MEETING INSIGHTS:
Resolved queries (with official answers):
{resolved_queries}

Decisions made:
{decisions_made}

Clarifications / key discussion points:
{discussion_points}

New queries raised (not yet answered):
{new_queries}

Action items:
{action_items}

Draft the corrigendum using this exact structure:

CORRIGENDUM NO. 1
Tender ID: {tender_id}
Date: {date}

1. PREAMBLE
   <1-2 sentences referencing the pre-bid meeting and its outcomes.>

2. AMENDMENTS TO ELIGIBILITY / TECHNICAL CRITERIA
   <List each amendment as a numbered bullet. Include the original clause
    (paraphrased) and the revised clause. If none, write "No amendments.">

3. CLARIFICATIONS ISSUED
   <List each clarification with the original question and the authority's answer.>

4. EXTENSIONS OR TIMELINE CHANGES
   <If any timeline changed, state it; else "No change in timelines.">

5. ADDITIONAL DOCUMENTS / REQUIREMENTS
   <If any new document is required or removed, state it.>

6. OPEN ITEMS
   <List any unanswered queries that remain open after the meeting.>

7. CLOSING
   <Short closing note. Sign off as the Tender Authority.>

Return ONLY the plain-text corrigendum — no JSON, no code fences, no commentary.
"""


def draft_corrigendum_from_meeting(
    tender_id: str,
    tender_summary: dict,
    meeting_analysis: dict,
    output_dir: str = "input/corrigendum",
) -> str | None:
    """
    Generate a corrigendum .txt from Stage 3 meeting insights and save it.

    Args:
        tender_id:        Tender identifier (used in filename).
        tender_summary:   Stage 1 extracted summary dict.
        meeting_analysis: Stage 3 meeting_analyzer output dict.
        output_dir:       Directory to save the file (created if missing).

    Returns:
        Absolute-ish path to the generated .txt file, or None on failure.
    """
    llm = LLMService()

    resolved = meeting_analysis.get("resolved_queries", []) or []
    decisions = meeting_analysis.get("decisions_made", []) or []
    points = meeting_analysis.get("key_discussion_points", []) or []
    new_q = meeting_analysis.get("new_queries", []) or []
    actions = meeting_analysis.get("action_items", []) or []

    prompt = CORRIGENDUM_DRAFT_PROMPT.format(
        tender_id         = tender_id,
        date              = datetime.now().strftime("%Y-%m-%d"),
        tender_summary    = json.dumps(tender_summary, indent=2)[:3500],
        resolved_queries  = json.dumps(resolved, indent=2)[:2500] or "(none)",
        decisions_made    = json.dumps(decisions, indent=2)[:1500] or "(none)",
        discussion_points = json.dumps(points, indent=2)[:1500] or "(none)",
        new_queries       = json.dumps(new_q, indent=2)[:1500] or "(none)",
        action_items      = json.dumps(actions, indent=2)[:1500] or "(none)",
    )

    logger.info(f"[CorrigendumDrafter] Generating corrigendum for {tender_id}...")
    json_prompt = (
        prompt
        + '\n\nIMPORTANT: Return a single JSON object: {"corrigendum": "<the full plain-text corrigendum here>"}.'
    )
    try:
        wrapped = llm.generate_json(json_prompt, max_tokens=3000)
        text = (wrapped or {}).get("corrigendum", "") if isinstance(wrapped, dict) else ""
    except Exception as e:
        logger.error(f"[CorrigendumDrafter] LLM call failed: {e}")
        return None

    if not text or len(text.strip()) < 80:
        logger.error("[CorrigendumDrafter] LLM returned empty or too-short corrigendum.")
        return None

    os.makedirs(output_dir, exist_ok=True)
    filename = f"{tender_id}_auto_corrigendum.txt"
    filepath = os.path.join(output_dir, filename)

    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(text.strip() + "\n")
        logger.info(f"[CorrigendumDrafter] Saved: {filepath} ({len(text)} chars)")
        return filepath
    except Exception as e:
        logger.error(f"[CorrigendumDrafter] Failed to save corrigendum: {e}")
        return None
