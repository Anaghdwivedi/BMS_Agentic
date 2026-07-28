"""
Document Agent — Phase 1
========================
Location: app/agents/document_agent.py

Reads tender PDF or text → extracts structured JSON → feeds Query Agent.

Flow:
    PDF / Text Input
         ↓
    PDF Extraction  (PyMuPDF + OCR fallback)
         ↓
    Text Cleaning   (remove junk, normalize spaces)
         ↓
    Chunking        (size=1000, overlap=200)
         ↓
    LLM Extraction  (Claude / Groq — each chunk separately)
         ↓
    Merge + Dedup   (combine all chunk results)
         ↓
    Validate        (guardrails check)
         ↓
    Structured JSON → Stage 2 (Query Agent)

Output JSON shape:
    {
        "title":                  "string",
        "scope_of_work":          "string",
        "eligibility_criteria":   ["..."],
        "technical_requirements": ["..."],
        "timeline":               "string",
        "budget":                 "string",
        "special_conditions":     ["..."]
    }
"""
import os
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

from app.core.constants import AGENT_DOCUMENT, STATUS_COMPLETED, STATUS_FAILED
from app.core.config    import settings
from app.core.logger    import get_logger
from app.services.llm_service       import LLMService
from app.guardrails.validators       import validate_tender_extraction
from app.rag.vector_store            import VectorStore
from app.rag.embeddings              import build_metadatas_for_chunks

logger = get_logger(__name__)


# ── Prompts ────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """
You are an expert government tender analyst with 10+ years of experience.
Your job is to read tender/RFP text and extract structured information precisely.

CRITICAL RULES:
1. Return ONLY valid JSON — no text before or after the JSON
2. Do NOT hallucinate — only extract what is explicitly written in the text
3. If a field is not found, return empty string "" or empty list []
4. Be precise and concise — no extra words
5. Each list item must be a plain string
6. Never add fields outside the defined schema
"""

EXTRACTION_PROMPT = """
Extract structured information from this tender document text.

Return ONLY this exact JSON — nothing else, no explanation:

{{
  "title": "full project/tender name",
  "scope_of_work": "clear description of what work is required",
  "eligibility_criteria": ["criterion 1", "criterion 2"],
  "technical_requirements": ["requirement 1", "requirement 2"],
  "timeline": "project duration or deadline",
  "budget": "estimated budget or contract value",
  "special_conditions": ["condition 1", "condition 2"]
}}

TENDER TEXT:
{chunk}

Remember: ONLY JSON. No markdown. No explanation. No extra text.
"""


class DocumentAgent:
    """
    Phase 1 — Tender Understanding Agent

    Accepts:
        data["tender"]    → raw tender text string
        data["file_path"] → path to PDF file

    Returns:
        dict with "extracted" key containing structured JSON
    """

    def __init__(self):
        self.name          = AGENT_DOCUMENT
        self.llm           = LLMService()
        self.chunk_size    = settings.CHUNK_SIZE    # 15000 chars
        self.chunk_overlap = settings.CHUNK_OVERLAP # 2000 chars
        self.vector_store  = VectorStore()          # ChromaDB local store

    # ─────────────────────────────────────────────────────────────────────────
    # MAIN ENTRY POINT
    # ─────────────────────────────────────────────────────────────────────────

    def process(self, data: dict) -> dict:
        """
        Main method — called by stage_1_tender.py

        Args:
            data (dict):
                "tender"    (str): raw text input
                "file_path" (str): path to PDF file

        Returns:
            dict: {agent, status, extracted, chunks_processed, validation, message}
        """
        logger.info(f"[{self.name}] ── Phase 1 Starting ──────────────────────")

        # ── STEP 1: Get raw text ──────────────────────────────────────────────
        raw_text = self._get_raw_text(data)
        if not raw_text:
            return self._fail("No input provided. Need 'tender' text or 'file_path'.")

        if len(raw_text.strip()) < 50:
            return self._fail("Input text too short (< 50 chars). Check your input.")

        # ── STEP 2: Clean text ────────────────────────────────────────────────
        cleaned = self._clean_text(raw_text)
        logger.info(f"[{self.name}] Text after cleaning: {len(cleaned)} chars")

        # ── STEP 3: Split into chunks ─────────────────────────────────────────
        chunks = self._chunk_text(cleaned)
        logger.info(f"[{self.name}] Chunks created: {len(chunks)}")

        # ── STEP 3b: Store chunks in ChromaDB ────────────────────────────────
        tender_id   = data.get("tender_id") or str(uuid.uuid4())[:8]
        source_file = data.get("file_path", "text_input")
        self._store_chunks_in_chroma(chunks, tender_id, source_file)

        # ── STEP 4: Extract from each chunk via LLM (parallel) ───────────────
        logger.info(
            f"[{self.name}] Extracting {len(chunks)} chunks "
            f"(max_workers={settings.LLM_MAX_WORKERS})..."
        )
        with ThreadPoolExecutor(max_workers=settings.LLM_MAX_WORKERS) as pool:
            all_results = list(pool.map(
                self._extract_chunk,
                chunks,
                range(1, len(chunks) + 1),
            ))
        chunk_results = [r for r in all_results if r]

        if not chunk_results:
            return self._fail("LLM returned no results from any chunk.")

        # ── STEP 5: Merge all chunk results ───────────────────────────────────
        merged = self._merge_results(chunk_results)
        logger.info(f"[{self.name}] Results merged from {len(chunk_results)} chunks")

        # ── STEP 6: Validate output ───────────────────────────────────────────
        validation = validate_tender_extraction(merged)
        if validation["warnings"]:
            for w in validation["warnings"]:
                logger.warning(f"[{self.name}] ⚠ {w}")

        logger.info(f"[{self.name}] ── Phase 1 Complete ────────────────────────")

        return {
            "agent":            self.name,
            "status":           STATUS_COMPLETED,
            "extracted":        merged,
            "tender_id":        tender_id,
            "chunks_processed": len(chunks),
            "validation":       validation,
            "raw_text_length":  len(cleaned),
            "message":          "Tender document parsed, stored in ChromaDB, and structured successfully.",
            "next_stage":       "Stage 2 — Query Agent",
        }

    # ─────────────────────────────────────────────────────────────────────────
    # STEP 1 — GET RAW TEXT
    # ─────────────────────────────────────────────────────────────────────────

    def _get_raw_text(self, data: dict) -> str:
        """Get text from either file_path or direct tender string."""

        if data.get("file_path"):
            logger.info(f"[{self.name}] Source: PDF → {data['file_path']}")
            return self._extract_from_pdf(data["file_path"])

        elif data.get("tender"):
            logger.info(f"[{self.name}] Source: text ({len(data['tender'])} chars)")
            return data["tender"]

        return ""

    def _extract_from_pdf(self, file_path: str) -> str:
        """
        Extract text from PDF using PyMuPDF.
        Falls back to OCR for scanned pages.
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        try:
            import fitz  # PyMuPDF

            MAX_PAGES = 60  # Increased from 30; warn user when truncated
            text = ""
            truncated = False

            with fitz.open(file_path) as doc:
                total_pages = len(doc)
                for page_num, page in enumerate(doc):
                    if page_num >= MAX_PAGES:
                        truncated = True
                        break

                    page_text = page.get_text()

                    if page_text.strip():
                        text += f"\n--- PAGE {page_num + 1} ---\n{page_text}"
                    else:
                        logger.info(f"[{self.name}] Page {page_num+1}: no text, trying OCR...")
                        ocr_text = self._ocr_page(page)
                        if ocr_text:
                            text += f"\n--- PAGE {page_num + 1} (OCR) ---\n{ocr_text}"

            if truncated:
                logger.warning(
                    f"[{self.name}] PDF has {total_pages} pages but only {MAX_PAGES} were "
                    f"processed. Content beyond page {MAX_PAGES} was skipped."
                )
                text += (
                    f"\n\n[WARNING: This document has {total_pages} pages. "
                    f"Only pages 1–{MAX_PAGES} were processed. "
                    f"Review pages {MAX_PAGES+1}–{total_pages} manually for additional requirements.]"
                )

            logger.info(f"[{self.name}] PDF extracted: {len(text)} chars")
            return text

        except ImportError:
            raise ImportError("PyMuPDF not installed. Run: pip install pymupdf")
        except Exception as e:
            raise RuntimeError(f"PDF extraction failed: {e}")

    def _ocr_page(self, page) -> str:
        """OCR fallback for scanned PDF pages using pytesseract + Pillow."""
        try:
            import fitz
            from PIL import Image
            import pytesseract
            import io

            # Render at 2x scale for better OCR accuracy
            mat = fitz.Matrix(2, 2)
            pix = page.get_pixmap(matrix=mat)
            img = Image.open(io.BytesIO(pix.tobytes("png")))

            return pytesseract.image_to_string(img, lang="eng")

        except ImportError:
            logger.warning("[OCR] pytesseract/Pillow not installed — skipping OCR.")
            return ""
        except Exception as e:
            logger.warning(f"[OCR] Failed: {e}")
            return ""

    # ─────────────────────────────────────────────────────────────────────────
    # STEP 2 — CLEAN TEXT
    # ─────────────────────────────────────────────────────────────────────────

    def _clean_text(self, text: str) -> str:
        """
        Clean raw extracted text:
        - Remove null bytes and control characters
        - Collapse multiple spaces
        - Reduce excessive blank lines
        - Merge broken lines (heuristic)
        """
        import re

        # Remove null bytes and carriage returns
        text = text.replace('\x00', '').replace('\r', '\n')

        # Collapse multiple spaces → single space
        text = re.sub(r' {2,}', ' ', text)

        # Max 2 consecutive blank lines
        text = re.sub(r'\n{3,}', '\n\n', text)

        # Merge broken lines:
        # If line doesn't end with punctuation AND next line starts lowercase → join
        lines  = text.split('\n')
        merged = []
        i      = 0

        while i < len(lines):
            line = lines[i].strip()

            if (
                line
                and i + 1 < len(lines)
                and lines[i + 1].strip()
                and not line.endswith(('.', ':', ';', '-', ')', '('))
                and lines[i + 1].strip()[0].islower()
            ):
                line = line + ' ' + lines[i + 1].strip()
                i += 2
            else:
                i += 1

            if line:
                merged.append(line)

        return '\n'.join(merged).strip()

    # ─────────────────────────────────────────────────────────────────────────
    # STEP 3 — CHUNK TEXT
    # ─────────────────────────────────────────────────────────────────────────

    def _chunk_text(self, text: str) -> list[str]:
        """
        Split text into overlapping chunks.
        Default: chunk_size=1000, overlap=200.

        Example:
            Text: 3000 chars
            Chunks: [0:1000], [800:1800], [1600:2600], [2400:3000]
        """
        chunks  = []
        start   = 0
        size    = self.chunk_size
        overlap = self.chunk_overlap

        while start < len(text):
            end   = min(start + size, len(text))
            chunk = text[start:end].strip()

            if chunk:
                chunks.append(chunk)

            if end == len(text):
                break

            start += size - overlap

        return chunks

    # ─────────────────────────────────────────────────────────────────────────
    # STEP 4 — EXTRACT FROM CHUNK VIA LLM
    # ─────────────────────────────────────────────────────────────────────────

    def _extract_chunk(self, chunk: str, chunk_num: int) -> dict:
        """
        Send one chunk to the LLM and get structured JSON back.

        Returns:
            dict of extracted fields, or {} on failure
        """
        prompt = EXTRACTION_PROMPT.format(chunk=chunk)

        try:
            result = self.llm.generate_json(prompt, system=SYSTEM_PROMPT)

            if result:
                logger.info(f"[{self.name}] Chunk {chunk_num}: ✅ {len(result)} fields extracted")
            else:
                logger.warning(f"[{self.name}] Chunk {chunk_num}: ⚠ empty result")

            return result

        except Exception as e:
            logger.error(f"[{self.name}] Chunk {chunk_num} failed: {e}")
            return {}

    # ─────────────────────────────────────────────────────────────────────────
    # STEP 5 — MERGE RESULTS
    # ─────────────────────────────────────────────────────────────────────────

    def _merge_results(self, results: list[dict]) -> dict:
        """
        Merge extraction results from all chunks into one clean output.

        Strategy:
        - String fields → keep first non-empty value
        - List fields   → union of all values, deduplicated (case-insensitive)
        """
        final = {
            "title":                  "",
            "scope_of_work":          "",
            "eligibility_criteria":   [],
            "technical_requirements": [],
            "timeline":               "",
            "budget":                 "",
            "special_conditions":     [],
        }

        for res in results:
            if not isinstance(res, dict):
                continue

            for key in final:
                val = res.get(key)
                if val is None:
                    continue

                if isinstance(final[key], list):
                    # Extend list — skip empty, non-string items
                    if isinstance(val, list):
                        for item in val:
                            if isinstance(item, str) and item.strip():
                                final[key].append(item.strip())
                    elif isinstance(val, str) and val.strip():
                        final[key].append(val.strip())
                else:
                    # String — take first non-empty value
                    if not final[key] and isinstance(val, str) and val.strip():
                        final[key] = val.strip()

        # Deduplicate lists (case-insensitive comparison)
        list_fields = ["eligibility_criteria", "technical_requirements", "special_conditions"]
        for field in list_fields:
            seen   = set()
            unique = []
            for item in final[field]:
                key = item.lower().strip()
                if key not in seen:
                    seen.add(key)
                    unique.append(item)
            final[field] = unique

        return final

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────────────

    def _store_chunks_in_chroma(
        self,
        chunks: list[str],
        tender_id: str,
        source_file: str = "",
    ) -> None:
        """
        Store text chunks into ChromaDB for semantic retrieval.

        Called automatically after chunking. Chunks are indexed and can be
        searched by downstream agents (Query Agent, Validation Agent, etc.)

        Args:
            chunks:      list of text chunk strings
            tender_id:   unique tender identifier
            source_file: original PDF path
        """
        try:
            metadatas = build_metadatas_for_chunks(chunks, tender_id, source_file)
            self.vector_store.store_chunks(tender_id, chunks, metadatas)
            logger.info(
                f"[{self.name}] ✅ {len(chunks)} chunks stored in ChromaDB "
                f"(tender_id='{tender_id}')"
            )
        except Exception as e:
            # Non-fatal — extraction continues even if ChromaDB write fails
            logger.warning(f"[{self.name}] ⚠ ChromaDB store failed (non-fatal): {e}")

    def _fail(self, message: str) -> dict:

        logger.error(f"[{self.name}] FAILED: {message}")
        return {
            "agent":    self.name,
            "status":   STATUS_FAILED,
            "extracted": None,
            "message":  message,
        }