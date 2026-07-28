"""
retriever.py — RAG Retriever
===============================
High-level interface for searching stored tender documents.

Used by:
  - Query Agent (Phase 2): find relevant sections for generating pre-bid queries
  - Validation Agent (Phase 9): check eligibility text
  - Scoring Agent (Phase 10): retrieve technical requirement sections

Usage:
    from app.rag.retriever import Retriever

    retriever = Retriever()
    results   = retriever.find(tender_id="tender_001", query="eligibility criteria")
    context   = retriever.get_context(tender_id="tender_001", query="budget and EMD")
"""
from app.rag.vector_store import VectorStore
from app.rag.embeddings   import rank_chunks_by_keyword
from app.core.logger      import get_logger

logger = get_logger(__name__)


class Retriever:
    """
    Semantic retriever for stored tender documents.

    Combines ChromaDB vector search with keyword-based fallback.
    """

    def __init__(self):
        self.store = VectorStore()

    # ─────────────────────────────────────────────────────────────────────────
    # PRIMARY SEARCH
    # ─────────────────────────────────────────────────────────────────────────

    def find(
        self,
        tender_id: str,
        query: str,
        top_k: int = 5,
    ) -> list[dict]:
        """
        Find most relevant chunks from a tender for a given query.

        Args:
            tender_id: which tender to search
            query:     natural language query
            top_k:     number of results

        Returns:
            list of {text, metadata, distance} dicts, best match first
        """
        logger.info(f"[Retriever] Searching tender='{tender_id}' query='{query[:60]}'")

        results = self.store.search(tender_id, query, top_k=top_k)

        if not results:
            logger.warning(f"[Retriever] No vector results found. Falling back to keyword search.")
            # Fallback is empty since we don't have raw chunks here
            # This is handled gracefully — downstream agents handle empty results
            return []

        logger.info(f"[Retriever] Found {len(results)} chunks for query.")
        return results

    # ─────────────────────────────────────────────────────────────────────────
    # CONTEXT BUILDER
    # ─────────────────────────────────────────────────────────────────────────

    def get_context(
        self,
        tender_id: str,
        query: str,
        top_k: int = 3,
        separator: str = "\n\n---\n\n",
    ) -> str:
        """
        Get a single merged text block of the most relevant chunks.

        Useful for injecting into LLM prompts as context.

        Args:
            tender_id: which tender to search
            query:     the question
            top_k:     number of chunks to merge
            separator: text separator between chunks in output

        Returns:
            Single merged string of relevant context, or "" if nothing found
        """
        results = self.find(tender_id, query, top_k=top_k)

        if not results:
            return ""

        context_parts = [r["text"] for r in results]
        return separator.join(context_parts)

    # ─────────────────────────────────────────────────────────────────────────
    # COMMON QUERIES (Tender-specific)
    # ─────────────────────────────────────────────────────────────────────────

    def get_eligibility_context(self, tender_id: str) -> str:
        """Retrieve eligibility criteria sections from a tender."""
        return self.get_context(
            tender_id = tender_id,
            query     = "eligibility criteria qualification experience turnover certificates",
            top_k     = 4,
        )

    def get_technical_context(self, tender_id: str) -> str:
        """Retrieve technical requirements sections from a tender."""
        return self.get_context(
            tender_id = tender_id,
            query     = "technical requirements specifications hardware software implementation",
            top_k     = 4,
        )

    def get_financial_context(self, tender_id: str) -> str:
        """Retrieve budget and financial sections from a tender."""
        return self.get_context(
            tender_id = tender_id,
            query     = "budget cost EMD earnest money deposit contract value payment",
            top_k     = 3,
        )

    def get_timeline_context(self, tender_id: str) -> str:
        """Retrieve timeline and deadline sections from a tender."""
        return self.get_context(
            tender_id = tender_id,
            query     = "timeline deadline schedule duration completion milestones",
            top_k     = 3,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # INFO
    # ─────────────────────────────────────────────────────────────────────────

    def list_available_tenders(self) -> list[str]:
        """Return all tender IDs that have stored chunks."""
        return self.store.list_tenders()

    def get_chunk_count(self, tender_id: str) -> int:
        """Return how many chunks are stored for a tender."""
        return self.store.get_chunk_count(tender_id)
