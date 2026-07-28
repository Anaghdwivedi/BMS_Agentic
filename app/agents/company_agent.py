"""
Company Agent — Phase 1.5
=========================
Location: app/agents/company_agent.py

Loads a plain-text company profile (input/company/company_master.txt),
splits it into section chunks delimited by `## HEADER` lines, and stores
each section as a chunk in ChromaDB ("company_profile" collection).

Text format expected:

    ## COMPANY OVERVIEW
    Company Name: ...
    Years of Experience: ...

    ## FINANCIALS
    Annual Turnover: ...
    ...

Any line starting with `##` starts a new section. Everything until the
next `##` (or EOF) is the section body.

Output:
    {
        "agent":         "CompanyAgent",
        "status":        "COMPLETED",
        "company_name":  "Ooumph Limited",
        "chunks_stored": <n>,
        "profile_text":  "<full raw text>",
        "sections":      {"COMPANY OVERVIEW": "...", ...},
        "message":       "Company profile stored in ChromaDB."
    }
"""
import os
import re

from app.core.constants import AGENT_COMPANY, STATUS_COMPLETED, STATUS_FAILED
from app.core.logger    import get_logger
from app.rag.vector_store      import VectorStore

logger = get_logger(__name__)


class CompanyAgent:
    """Phase 1.5 — Company Profile Loader Agent (plain-text version)."""

    def __init__(self):
        self.name         = AGENT_COMPANY
        self.vector_store = VectorStore()

    # ─────────────────────────────────────────────────────────────────────────
    # MAIN ENTRY POINT
    # ─────────────────────────────────────────────────────────────────────────

    def process(self, profile_path: str) -> dict:
        """
        Load company_master.txt → split into sections → store in ChromaDB.

        Args:
            profile_path: path to the plain-text company profile file.
        """
        logger.info(f"[{self.name}] ── Phase 1.5 Starting ─────────────────────")

        text = self._load_text(profile_path)
        if text is None:
            return self._fail(f"Could not load company profile from: {profile_path}")

        sections = self._split_sections(text)
        if not sections:
            # No `## HEADER` markers (typical for raw .pdf uploads) — treat
            # the entire document as a single "FULL PROFILE" section so the
            # rest of the pipeline still gets useful context.
            logger.info(f"[{self.name}] No section markers found; using whole document as one chunk.")
            sections = {"FULL PROFILE": text.strip()}

        company_name = self._extract_company_name(sections)
        logger.info(f"[{self.name}] Profile loaded: {company_name} | sections={len(sections)}")

        chunks    = [f"{header}\n{body}" for header, body in sections.items()]
        metadatas = [{"section": header} for header in sections.keys()]

        try:
            self.vector_store.store_company_profile(chunks, metadatas)
            logger.info(f"[{self.name}] ✅ {len(chunks)} chunks stored in ChromaDB")
        except Exception as e:
            return self._fail(f"ChromaDB store failed: {e}")

        logger.info(f"[{self.name}] ── Phase 1.5 Complete ────────────────────────")

        return {
            "agent":         self.name,
            "status":        STATUS_COMPLETED,
            "company_name":  company_name,
            "chunks_stored": len(chunks),
            "profile_text":  text,
            "sections":      sections,
            "message":       f"Company profile for '{company_name}' stored in ChromaDB ({len(chunks)} sections).",
            "next_stage":    "Stage 2 — Query Agent (Gap Analysis)",
        }

    # ─────────────────────────────────────────────────────────────────────────
    # Backward-compatible helper used by post_query_agent
    # ─────────────────────────────────────────────────────────────────────────

    def load_profile(self, profile_path: str) -> dict:
        """
        Return the profile as a {section_header: body} dict without touching
        ChromaDB. Used by other agents that just need context. Caller must
        supply the path — no hardcoded default. Accepts .txt / .pdf / .json.
        """
        if not profile_path:
            logger.warning(f"[{self.name}] load_profile called without a path; returning empty dict.")
            return {}
        text = self._load_text(profile_path)
        if text is None:
            return {}
        sections = self._split_sections(text)
        if not sections and text.strip():
            # PDF or unstructured text with no `## HEADER` markers — give the
            # caller the whole document under one key so context isn't lost.
            sections = {"FULL PROFILE": text.strip()}
        return sections

    # ─────────────────────────────────────────────────────────────────────────
    # Internals
    # ─────────────────────────────────────────────────────────────────────────

    def _load_text(self, path: str) -> str | None:
        """
        Load company profile from any of .txt / .pdf / .json. PDFs are
        extracted via PyMuPDF; JSON files are flattened to `## HEADER`
        sections so the section splitter still works.
        """
        if not os.path.exists(path):
            logger.error(f"[{self.name}] File not found: {path}")
            return None
        try:
            from app.utils.file_utils import load_document_text
            return load_document_text(path)
        except Exception as e:
            logger.error(f"[{self.name}] Failed to load profile: {e}")
            return None

    @staticmethod
    def _split_sections(text: str) -> dict:
        """Split body by `## HEADER` markers. Returns {header: body}."""
        sections: dict[str, str] = {}
        current_header: str | None = None
        current_body:   list[str]  = []

        for line in text.splitlines():
            m = re.match(r"^##\s+(.+?)\s*$", line)
            if m:
                if current_header is not None:
                    sections[current_header] = "\n".join(current_body).strip()
                current_header = m.group(1).strip().upper()
                current_body   = []
            elif current_header is not None:
                current_body.append(line)

        if current_header is not None:
            sections[current_header] = "\n".join(current_body).strip()

        return sections

    @staticmethod
    def _extract_company_name(sections: dict) -> str:
        overview = sections.get("COMPANY OVERVIEW") or next(iter(sections.values()), "")
        for line in overview.splitlines():
            if ":" in line and "name" in line.lower():
                return line.split(":", 1)[1].strip()
        return "Unknown Company"

    def _fail(self, message: str) -> dict:
        logger.error(f"[{self.name}] {message}")
        return {
            "agent":   self.name,
            "status":  STATUS_FAILED,
            "message": message,
        }
