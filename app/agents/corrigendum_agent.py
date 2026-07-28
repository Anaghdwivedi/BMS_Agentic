"""
Corrigendum Agent
=================
Location: app/agents/corrigendum_agent.py

Brain of Phase 5.
Detects changes in corrigenda vs original tender and patches the summary.
"""
import json
from app.core.constants import AGENT_DOCUMENT, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger import get_logger
from app.services.llm_service import LLMService, DIFF_PROMPT
from app.agents.document_agent import DocumentAgent
from app.guardrails.corrigendum_validator import validate_corrigendum_output
from app.rag.vector_store import VectorStore

logger = get_logger(__name__)

class CorrigendumAgent:
    def __init__(self):
        self.name = "CorrigendumAgent"
        self.llm = LLMService()
        self.doc_agent = DocumentAgent()
        self.vector_store = VectorStore()

    def process(self, tender_id: str, corrigendum_pdf_path: str, original_summary: dict) -> dict:
        """
        Main entry point for corrigendum processing.
        """
        logger.info(f"[{self.name}] ── Starting Corrigendum Processing for {tender_id} ──")
        
        # 1. Extract text from source — accepts .txt / .pdf / .json
        try:
            from app.utils.file_utils import load_document_text
            raw_text = load_document_text(corrigendum_pdf_path)

            if not raw_text:
                return self._fail("Source extraction returned no text.")

            cleaned = self.doc_agent._clean_text(raw_text)
            chunks = self.doc_agent._chunk_text(cleaned)
            logger.info(f"[{self.name}] Source extracted and chunked into {len(chunks)} parts.")
        except Exception as e:
            return self._fail(f"Extraction failed: {e}")

        # 2. Semantic Diff via LLM
        chunk_results = []
        for i, chunk in enumerate(chunks):
            logger.info(f"[{self.name}] Running diff on chunk {i+1}/{len(chunks)}...")
            prompt = DIFF_PROMPT.format(
                original_summary=json.dumps(original_summary, indent=2),
                corrigendum_chunk=chunk
            )
            result = self.llm.generate_json(prompt, max_tokens=4096)
            if result and "changes" in result:
                chunk_results.append(result)

        if not chunk_results:
            return self._fail("No changes detected in any chunk by LLM.")

        # 3. Merge + Deduplicate changes
        merged_changes = self._merge_changes(chunk_results)
        logger.info(f"[{self.name}] Merged {len(merged_changes['changes'])} unique changes.")

        # 3b. Sanitize LLM output — the model occasionally returns entries
        # with missing/invalid fields. Drop unsalvageable ones and fill
        # sensible defaults for the rest so one bad row doesn't fail the
        # whole stage at the guardrail.
        clean_changes = self._sanitize_changes(merged_changes["changes"])
        if not clean_changes:
            return self._fail("All detected changes were malformed after sanitisation.")
        merged_changes["changes"] = clean_changes

        # 4. Patch the Stage 1 Summary
        updated_summary = self._patch_summary(original_summary, clean_changes)

        # 5. Guardrail check
        validation = validate_corrigendum_output(clean_changes, original_summary)

        return {
            "status": STATUS_COMPLETED if validation["valid"] else STATUS_FAILED,
            "changes": clean_changes,
            "updated_summary": updated_summary,
            "validation": validation,
            "message": "Corrigendum processed successfully." if validation["valid"] else "Validation failed."
        }

    # ─────────────────────────────────────────────────────────────────────────
    # SANITISER
    # ─────────────────────────────────────────────────────────────────────────
    def _sanitize_changes(self, changes: list[dict]) -> list[dict]:
        """
        Drop changes missing critical fields; fill safe defaults for optional
        ones. This keeps the pipeline robust against partial LLM output.

        Required (drop if missing): 'summary' OR 'new_value' (need something
          to describe the change).
        Required but fillable:
          - 'clause'       → derived from summary if absent
          - 'severity'     → defaults to MINOR if missing/invalid
          - 'change_type'  → defaults to MODIFIED if missing/invalid
        """
        valid_severity  = {"CRITICAL", "MINOR", "INFO"}
        valid_chg_type  = {"MODIFIED", "ADDED", "REMOVED"}

        cleaned = []
        dropped = 0

        for i, c in enumerate(changes, start=1):
            if not isinstance(c, dict):
                logger.warning(f"[{self.name}] Change #{i} is not a dict — dropped.")
                dropped += 1
                continue

            summary = (c.get("summary") or "").strip()
            new_val = (c.get("new_value") or "").strip() if c.get("new_value") else ""

            # Must have SOMETHING describing the change
            if not summary and not new_val:
                logger.warning(f"[{self.name}] Change #{i} has no summary or new_value — dropped.")
                dropped += 1
                continue

            # Derive clause if missing — use first line of summary, or a stub
            clause = (c.get("clause") or "").strip()
            if not clause:
                if summary:
                    clause = summary.split(".")[0][:80].strip() or f"Amendment {i}"
                else:
                    clause = f"Amendment {i}"
                logger.info(f"[{self.name}] Change #{i} missing clause — derived: '{clause}'")

            # Fill summary if missing but new_value exists
            if not summary:
                summary = f"Value updated to: {new_val[:120]}"

            # Normalise severity / change_type
            severity = (c.get("severity") or "").upper().strip()
            if severity not in valid_severity:
                severity = "MINOR"

            change_type = (c.get("change_type") or "").upper().strip()
            if change_type not in valid_chg_type:
                change_type = "MODIFIED"

            cleaned.append({
                "clause":              clause,
                "change_type":         change_type,
                "original_value":      c.get("original_value"),
                "new_value":           c.get("new_value"),
                "severity":            severity,
                "affects_eligibility": bool(c.get("affects_eligibility")),
                "affects_timeline":    bool(c.get("affects_timeline")),
                "affects_budget":      bool(c.get("affects_budget")),
                "summary":             summary,
            })

        if dropped:
            logger.warning(f"[{self.name}] Sanitiser dropped {dropped}/{len(changes)} malformed changes.")
        logger.info(f"[{self.name}] {len(cleaned)} valid changes after sanitisation.")
        return cleaned

    def _merge_changes(self, all_chunk_results: list[dict]) -> dict:
        """Merge delta JSONs from multiple chunks, prioritizing higher severity."""
        seen_clauses = {}
        for result in all_chunk_results:
            for change in result.get("changes", []):
                key = f"{change.get('clause', 'unknown')}_{change.get('change_type', 'MODIFIED')}".lower().strip()
                if key not in seen_clauses:
                    seen_clauses[key] = change
                else:
                    # Prefer CRITICAL severity if the same clause is updated in multiple chunks
                    if change.get("severity") == "CRITICAL":
                        seen_clauses[key] = change
        return {"changes": list(seen_clauses.values())}

    def _patch_summary(self, original: dict, changes: list[dict]) -> dict:
        """Apply deltas to the original summary JSON."""
        updated = original.copy()
        
        # Initialize patch tracker if not exists
        if "corrigenda_history" not in updated:
            updated["corrigenda_history"] = []
            
        for change in changes:
            # 1. Update Eligibility (List field in Stage 1 schema: "eligibility_criteria")
            if change.get("affects_eligibility"):
                if "eligibility_criteria" not in updated:
                    updated["eligibility_criteria"] = []
                
                # Logic: append new eligibility rule or mark modification
                entry = f"[Corrigendum] {change['clause']}: {change.get('new_value', change.get('summary'))}"
                updated["eligibility_criteria"].append(entry)
            
            # 2. Update Timeline (String field in Stage 1)
            if change.get("affects_timeline"):
                updated["timeline"] = f"{updated.get('timeline', '')} (Updated by Corrigendum: {change.get('summary')})"
            
            # 3. Update Budget (String field in Stage 1)
            if change.get("affects_budget"):
                updated["budget"] = f"{updated.get('budget', '')} (Updated by Corrigendum: {change.get('summary')})"

        updated["corrigendum_applied"] = True
        updated["corrigenda_history"].append({
            "applied_at": "now", # Placeholder
            "changes_count": len(changes)
        })
        
        return updated

    def _fail(self, message: str) -> dict:
        logger.error(f"[{self.name}] {message}")
        return {
            "status": STATUS_FAILED,
            "message": message
        }
