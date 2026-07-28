"""
embeddings.py — Embedding Utilities
=====================================
Provides text embedding helpers for ChromaDB and semantic comparison.

ChromaDB by default uses its own built-in embedding model (sentence-transformers).
This module wraps that behaviour and provides additional utilities for
computing similarity scores, finding the most relevant chunks manually, etc.

For Phase 1, ChromaDB handles embeddings automatically — this module provides
supplemental utilities for the Retriever and future agents.
"""
import re
from app.core.logger import get_logger

logger = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# KEYWORD-BASED RELEVANCE SCORING (no dependencies needed)
# ─────────────────────────────────────────────────────────────────────────────

def keyword_relevance_score(text: str, query: str) -> float:
    """
    Simple TF (term frequency) based relevance score.
    Used as a fast fallback when vector search is unavailable.

    Args:
        text:  the chunk text
        query: the search query

    Returns:
        float between 0.0 (no match) and 1.0 (perfect match)
    """
    text_lower  = text.lower()
    query_words = re.findall(r'\w+', query.lower())

    if not query_words:
        return 0.0

    matches     = sum(1 for word in query_words if word in text_lower)
    return round(matches / len(query_words), 4)


def rank_chunks_by_keyword(
    chunks: list[str],
    query: str,
    top_k: int = 5,
) -> list[dict]:
    """
    Rank a list of text chunks by keyword relevance to a query.

    Args:
        chunks: list of text chunk strings
        query:  the question or search term
        top_k:  number of top results to return

    Returns:
        list of {text, score, index} dicts, sorted by score descending
    """
    scored = []
    for i, chunk in enumerate(chunks):
        score = keyword_relevance_score(chunk, query)
        scored.append({"text": chunk, "score": score, "index": i})

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


# ─────────────────────────────────────────────────────────────────────────────
# METADATA ENRICHMENT
# ─────────────────────────────────────────────────────────────────────────────

def build_chunk_metadata(
    chunk: str,
    chunk_index: int,
    tender_id: str,
    source_file: str = "",
    page_num: int    = -1,
) -> dict:
    """
    Build a metadata dict for a chunk to be stored in ChromaDB.

    Args:
        chunk:       actual text content
        chunk_index: sequential position in the document
        tender_id:   ID of the parent tender
        source_file: original PDF filename
        page_num:    page number if known (-1 if unknown)

    Returns:
        metadata dict
    """
    return {
        "tender_id":   tender_id,
        "chunk_index": chunk_index,
        "source_file": source_file,
        "page_num":    page_num,
        "char_count":  len(chunk),
    }


def build_metadatas_for_chunks(
    chunks: list[str],
    tender_id: str,
    source_file: str = "",
) -> list[dict]:
    """
    Build metadata for every chunk in a list.

    Args:
        chunks:      list of chunk text strings
        tender_id:   unique tender ID
        source_file: original PDF filename

    Returns:
        list of metadata dicts (parallel to chunks list)
    """
    return [
        build_chunk_metadata(
            chunk       = chunk,
            chunk_index = i,
            tender_id   = tender_id,
            source_file = source_file,
        )
        for i, chunk in enumerate(chunks)
    ]
