"""
Query Agent — Phase 2
======================
Location: app/agents/query_agent.py

Takes tender extracted JSON + company profile → runs gap analysis
→ generates smart, targeted queries for tender authority.

Flow:
    Tender JSON (from DocumentAgent)   ─┐
    ChromaDB tender chunks (context)   ─┼──► LLM Gap Analysis
    ChromaDB company chunks (context)  ─┘
              ↓
         Gaps Identified (JSON)
              ↓
     LLM: Generate smart query per gap
              ↓
         QueryAgentOutput
"""
import json
from typing import List

from app.core.constants import AGENT_QUERY, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger    import get_logger
from app.services.llm_service       import LLMService
from app.rag.vector_store            import VectorStore
from app.models.response_models      import QueryAgentOutput, GapItem, QueryItem
from app.agents.gap_analyzer         import GapAnalyzer
from app.hitl.approval               import ApprovalManager
from app.models.hitl_models          import HITLTaskType

logger = get_logger(__name__)

# ── Prompts ────────────────────────────────────────────────────────────────────

QUERY_GEN_SYSTEM_PROMPT = """
You are an expert bid strategist. For each gap identified, generate ONE high-impact clarification query.
The goal is to resolve the gap, seek a waiver, ask for relaxation (MSME/Startup rules), or get a favorable interpretation.

Query Rules:
1. Professional, polite, and technical.
2. Directly targets the gap.
3. Suggests an alternative or cites a potential relaxation (like Startup India/MSME rules) if applicable.

Return ONLY valid JSON in this exact shape:
{
  "queries": [
    {
      "question": "direct question to tender authority",
      "category": "Eligibility/Technical/Financial/Document",
      "gap_addressed": "gap_type",
      "priority": "MUST_ASK/GOOD_TO_ASK/OPTIONAL"
    }
  ]
}
"""

QUERY_GEN_USER_PROMPT = """
Gaps Identified:
{gaps_json}

Generate targeted queries to mitigate these risks. Return ONLY the JSON.
"""


class QueryAgent:
    """
    Phase 2 — Query Generation Agent
    """

    def __init__(self):
        self.name          = AGENT_QUERY
        self.llm           = LLMService()
        self.vector_store  = VectorStore()
        self.gap_analyzer  = GapAnalyzer()
        self.approval_manager = ApprovalManager()

    def process(self, data: dict) -> dict:
        """
        Args:
            data (dict):
                "tender_extracted" (dict): JSON from Stage 1
                "tender_id"        (str): ChromaDB collection id
        """
        logger.info(f"[{self.name}] ── Phase 2 Starting ──────────────────────")

        tender_json = data.get("tender_extracted", {})
        tender_id   = data.get("tender_id")

        if not tender_json:
            return self._fail("No tender extraction data provided.")

        # ── STEP 1: Gather Context from ChromaDB ─────────────────────────────
        
        # Search Tender context (eligibility/financials)
        tender_context = self.vector_store.search(
            tender_id, 
            "eligibility criteria experience turnover annual turnover mandatory documents",
            top_k=4
        )
        # Truncate each chunk to avoid massive payloads
        tender_context_text = "\n\n".join([r["text"][:3000] for r in tender_context])

        # Search Company context
        company_context = self.vector_store.search_company(
            "turnover experience certifications past projects documents available gaps",
            top_k=4
        )
        company_context_text = "\n\n".join([r["text"][:3000] for r in company_context])

        # ── STEP 2: Identify Gaps ───────────────────────────────────────────
        gap_analysis = self.gap_analyzer.analyze(
            tender_json     = tender_json,
            tender_context  = tender_context_text,
            company_context = company_context_text
        )

        gaps = gap_analysis.get("gaps", [])
        risk_level = gap_analysis.get("risk_level", "LOW")
        logger.info(f"[{self.name}] Gaps identified: {len(gaps)} (Risk: {risk_level})")

        # ── STEP 3: Generate Smart Queries ──────────────────────────────────
        queries = []
        if gaps:
            logger.info(f"[{self.name}] Generating smart queries...")
            query_prompt = QUERY_GEN_USER_PROMPT.format(
                gaps_json = json.dumps(gaps, indent=2)
            )
            query_results = self.llm.generate_json(query_prompt, system=QUERY_GEN_SYSTEM_PROMPT, max_tokens=4000)
            queries = query_results.get("queries", [])
            logger.info(f"[{self.name}] Queries generated: {len(queries)}")
        else:
            logger.info(f"[{self.name}] No gaps found. Skipping query generation.")

        # ── STEP 4: Format Output ──────────────────────────────────────────
        # Resolve company name: caller data → company profile → sensible default
        company_name = data.get("company_name", "")
        if not company_name:
            try:
                profile_path = data.get("company_profile_path")
                if profile_path:
                    from app.agents.company_agent import CompanyAgent
                    _profile     = CompanyAgent().load_profile(profile_path)
                    company_name = _profile.get("company_name", "")
            except Exception:
                pass
        company_name = company_name or "Ooumph Limited"

        try:
            output = QueryAgentOutput(
                tender_id         = tender_id,
                company_name      = company_name,
                risk_level        = risk_level,
                gaps_identified   = [GapItem(**g) for g in gaps],
                queries_generated = [QueryItem(**q) for q in queries],
                total_queries     = len(queries),
                message           = f"Analysis complete. {len(gaps)} gaps and {len(queries)} queries generated."
            )
            
            # ── NEW: Create HITL Approval Task (Phase 2 HITL Hook) ─────────────
            if queries:
                self.approval_manager.create_task(
                    HITLTaskType.QUERY_APPROVAL,
                    output.model_dump(),
                    tender_id=tender_id
                )
                output.message += " [WAITING FOR APPROVAL]"

        except Exception as e:
            return self._fail(f"Output formatting failed: {e}")

        logger.info(f"[{self.name}] ── Phase 2 Complete ────────────────────────")

        return {
            "agent":       self.name,
            "status":      STATUS_COMPLETED,
            "output":      output.model_dump(),
            "message":     output.message,
            "next_stage":  "Stage 3 — Email Generation"
        }

    def _fail(self, message: str) -> dict:
        logger.error(f"[{self.name}] FAILED: {message}")
        return {
            "agent":   self.name,
            "status":  STATUS_FAILED,
            "message": message,
        }

