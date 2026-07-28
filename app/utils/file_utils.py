"""
file_utils.py — Unified document loader
========================================
Location: app/utils/file_utils.py

Reads .txt / .pdf / .json files into a unified text representation so the
rest of the pipeline doesn't have to care what format the tester uploaded.

Used by:
  - app/agents/company_agent.py        (company profile)
  - app/workflows/stage_7_submission.py (company profile fallback)
  - app/agents/corrigendum_agent.py    (corrigendum source)
"""
import json
import os
from typing import Optional

from app.core.logger import get_logger

logger = get_logger(__name__)

# Formats accepted by load_document_text()
SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".json"}


def load_document_text(path: str, max_pdf_pages: Optional[int] = None) -> str:
    """
    Load any .txt / .pdf / .json file into a single plain-text string.

    Args:
        path:           absolute or relative path to the input file
        max_pdf_pages:  cap PDF extraction at N pages (None = no cap)

    Returns:
        str: extracted text

    Raises:
        FileNotFoundError: if path doesn't exist
        ValueError:        if file extension is not supported
    """
    if not path or not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")

    ext = os.path.splitext(path)[1].lower()

    if ext == ".txt":
        return _load_txt(path)

    if ext == ".pdf":
        return _load_pdf(path, max_pages=max_pdf_pages)

    if ext == ".json":
        return _load_json_as_text(path)

    raise ValueError(
        f"Unsupported file format '{ext}' for: {path}. "
        f"Supported: {sorted(SUPPORTED_EXTENSIONS)}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Per-format loaders
# ─────────────────────────────────────────────────────────────────────────────

def _load_txt(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    logger.info(f"[file_utils] Loaded TXT: {path} ({len(text)} chars)")
    return text


def _load_pdf(path: str, max_pages: Optional[int] = None) -> str:
    """Extract text from PDF via PyMuPDF, optionally capped at N pages."""
    try:
        import fitz  # PyMuPDF
    except ImportError as e:
        raise RuntimeError(
            "PyMuPDF is required to read PDF files. "
            "Install with: pip install PyMuPDF"
        ) from e

    parts: list[str] = []
    page_count = 0
    truncated  = False

    doc = fitz.open(path)
    try:
        for i, page in enumerate(doc):
            if max_pages is not None and i >= max_pages:
                truncated = True
                break
            page_text = page.get_text() or ""
            if page_text.strip():
                parts.append(f"--- PAGE {i + 1} ---\n{page_text}")
                page_count += 1
    finally:
        doc.close()

    text = "\n\n".join(parts)
    suffix = " (truncated)" if truncated else ""
    logger.info(
        f"[file_utils] Loaded PDF: {path} "
        f"({page_count} pages, {len(text)} chars){suffix}"
    )
    return text


def _load_json_as_text(path: str) -> str:
    """
    Load a JSON file and convert it to a flat, human-readable text block
    suitable for LLM context. Top-level keys become `## HEADER` sections so
    the existing CompanyAgent section-splitter still works on JSON inputs.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    text = _json_to_section_text(data)
    logger.info(f"[file_utils] Loaded JSON: {path} ({len(text)} chars)")
    return text


def _json_to_section_text(obj, indent: int = 0) -> str:
    """
    Convert arbitrary JSON to a readable text representation.
    At the top level, dict keys are turned into `## HEADER` sections so the
    output is compatible with the section-splitter used elsewhere.
    """
    if isinstance(obj, dict):
        # Top-level: emit `## HEADER` per key
        if indent == 0:
            chunks: list[str] = []
            for key, value in obj.items():
                if str(key).startswith("_"):
                    continue  # skip metadata keys (_meta, _comment, etc.)
                header = str(key).replace("_", " ").upper()
                body = _json_to_section_text(value, indent=1).strip()
                chunks.append(f"## {header}\n{body}")
            return "\n\n".join(chunks)

        # Nested dict
        lines = []
        for key, value in obj.items():
            if str(key).startswith("_"):
                continue
            label = str(key).replace("_", " ").title()
            inner = _json_to_section_text(value, indent=indent + 1)
            if "\n" in inner:
                lines.append(f"{'  ' * indent}{label}:\n{inner}")
            else:
                lines.append(f"{'  ' * indent}{label}: {inner}")
        return "\n".join(lines)

    if isinstance(obj, list):
        # List of dicts: render each as a sub-block; otherwise comma-join scalars
        if obj and isinstance(obj[0], dict):
            lines = []
            for i, item in enumerate(obj, start=1):
                inner = _json_to_section_text(item, indent=indent + 1)
                lines.append(f"{'  ' * indent}{i}.\n{inner}")
            return "\n".join(lines)
        return ", ".join(str(x) for x in obj)

    return str(obj)
