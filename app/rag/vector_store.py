"""
vector_store.py — ChromaDB Wrapper
=====================================
Stores and retrieves tender document chunks using ChromaDB.

Each tender gets its own collection: "tender_<tender_id>"
Chunks are stored with:
  - id: unique chunk identifier
  - document: actual text of the chunk
  - metadata: page_num, chunk_index, source_file, tender_id
"""
import os
import uuid
import logging

try:
    import chromadb
    from chromadb.config import Settings as ChromaSettings
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False
    class ChromaSettings: pass  # Dummy for type hints

from app.core.logger import get_logger
from app.core.constants import CHROMA_PERSIST_DIR, CHROMA_COLLECTION_PREFIX

logger = get_logger(__name__)


class VectorStore:
    """
    ChromaDB-backed local vector store for tender document chunks.

    Usage:
        store = VectorStore()
        store.store_chunks("tender_001", chunks_list, metadatas_list)
        results = store.search("tender_001", "eligibility criteria", top_k=5)
        store.delete_tender("tender_001")
    """

    def __init__(self, persist_dir: str = CHROMA_PERSIST_DIR):
        """
        Initialize ChromaDB with local persistence.
        """
        self.persist_dir = persist_dir
        self.client      = None

        if not CHROMA_AVAILABLE:
            logger.error("[VectorStore] ChromaDB library is NOT installed. RAG features will be disabled.")
            return

        try:
            os.makedirs(persist_dir, exist_ok=True)
            self.client = chromadb.PersistentClient(
                path=persist_dir,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            logger.info(f"[VectorStore] ChromaDB initialized → {persist_dir}")
        except Exception as e:
            logger.error(f"[VectorStore] Failed to initialize ChromaDB: {e}")
            self.client = None

    # ─────────────────────────────────────────────────────────────────────────
    # STORE
    # ─────────────────────────────────────────────────────────────────────────

    def store_chunks(
        self,
        tender_id: str,
        chunks: list[str],
        metadatas: list[dict] | None = None,
    ) -> str:
        """
        Store all text chunks from a tender document into ChromaDB.
        """
        collection_name = f"{CHROMA_COLLECTION_PREFIX}{tender_id}"
        
        if not self.client:
            logger.warning(f"[VectorStore] ChromaDB offline. Skipping store for {tender_id}")
            return collection_name

        try:
            collection = self.client.get_or_create_collection(collection_name)

            if not chunks:
                logger.warning(f"[VectorStore] No chunks provided for {tender_id}")
                return collection_name

            # Build IDs and metadata
            ids  = [str(uuid.uuid4()) for _ in chunks]
            meta = metadatas if metadatas else [{"chunk_index": i} for i in range(len(chunks))]

            # Add chunks — ChromaDB auto-embeds using its default embedding fn
            collection.add(
                ids       = ids,
                documents = chunks,
                metadatas = meta,
            )

            logger.info(f"[VectorStore] Stored {len(chunks)} chunks → collection: {collection_name}")
        except Exception as e:
            logger.error(f"[VectorStore] collection.add failed: {e}")

        return collection_name

    # ─────────────────────────────────────────────────────────────────────────
    # SEARCH
    # ─────────────────────────────────────────────────────────────────────────

    def search(
        self,
        tender_id: str,
        query: str,
        top_k: int = 5,
    ) -> list[dict]:
        """
        Semantic search within a tender's chunks.
        """
        if not self.client:
            logger.warning("[VectorStore] ChromaDB offline. Skipping search.")
            return []

        collection_name = f"{CHROMA_COLLECTION_PREFIX}{tender_id}"

        try:
            collection = self.client.get_collection(collection_name)
        except Exception:
            logger.warning(f"[VectorStore] Collection not found: {collection_name}")
            return []

        try:
            results = collection.query(
                query_texts = [query],
                n_results   = min(top_k, collection.count()),
            )

            output = []
            if results and results["documents"]:
                docs      = results["documents"][0]
                metas     = results["metadatas"][0]
                distances = results["distances"][0]

                for doc, meta, dist in zip(docs, metas, distances):
                    output.append({
                        "text":     doc,
                        "metadata": meta,
                        "distance": round(dist, 4),
                    })

            logger.info(f"[VectorStore] Search '{query[:40]}...' → {len(output)} results")
            return output
        except Exception as e:
            logger.error(f"[VectorStore] collection.query failed: {e}")
            return []

    # ─────────────────────────────────────────────────────────────────────────
    # DELETE / INFO
    # ─────────────────────────────────────────────────────────────────────────

    def delete_tender(self, tender_id: str) -> bool:
        """
        Delete a tender's entire collection from ChromaDB.
        """
        if not self.client:
            return False

        collection_name = f"{CHROMA_COLLECTION_PREFIX}{tender_id}"
        try:
            self.client.delete_collection(collection_name)
            logger.info(f"[VectorStore] Deleted collection: {collection_name}")
            return True
        except Exception as e:
            logger.warning(f"[VectorStore] Could not delete {collection_name}: {e}")
            return False

    def list_tenders(self) -> list[str]:
        """Return all stored tender IDs."""
        if not self.client:
            return []

        try:
            collections = self.client.list_collections()
            prefix      = CHROMA_COLLECTION_PREFIX
            
            # Handle both string list and object list return types (ChromeDB API changes)
            tender_ids = []
            for c in collections:
                name = c if isinstance(c, str) else getattr(c, 'name', None)
                if name and name.startswith(prefix):
                    tender_ids.append(name.replace(prefix, ""))
            return tender_ids
        except Exception:
            return []

    def get_chunk_count(self, tender_id: str) -> int:
        """Return number of chunks stored for a tender."""
        if not self.client:
            return 0
        try:
            collection = self.client.get_collection(f"{CHROMA_COLLECTION_PREFIX}{tender_id}")
            return collection.count()
        except Exception:
            return 0

    # ─────────────────────────────────────────────────────────────────────────
    # COMPANY PROFILE METHODS (Phase 1.5)
    # ─────────────────────────────────────────────────────────────────────────

    def store_company_profile(
        self,
        chunks: list[str],
        metadatas: list[dict] | None = None,
    ) -> str:
        """
        Store company profile text chunks into the singleton 'company_profile' collection.
        """
        from app.core.constants import CHROMA_COMPANY_COLLECTION

        if not self.client:
            return CHROMA_COMPANY_COLLECTION

        # Always start fresh — company profile is a singleton
        try:
            self.client.delete_collection(CHROMA_COMPANY_COLLECTION)
            logger.info("[VectorStore] Cleared old company_profile collection")
        except Exception:
            pass  # doesn't exist yet — fine

        try:
            collection = self.client.get_or_create_collection(CHROMA_COMPANY_COLLECTION)

            if not chunks:
                logger.warning("[VectorStore] No company chunks provided")
                return CHROMA_COMPANY_COLLECTION

            ids  = [str(uuid.uuid4()) for _ in chunks]
            meta = metadatas if metadatas else [{"chunk_index": i} for i in range(len(chunks))]

            collection.add(
                ids       = ids,
                documents = chunks,
                metadatas = meta,
            )

            logger.info(f"[VectorStore] Company profile stored: {len(chunks)} chunks → '{CHROMA_COMPANY_COLLECTION}'")
        except Exception as e:
            logger.error(f"[VectorStore] store_company_profile failed: {e}")

        return CHROMA_COMPANY_COLLECTION

    def search_company(self, query: str, top_k: int = 5) -> list[dict]:
        """
        Semantic search within the company profile collection.
        """
        from app.core.constants import CHROMA_COMPANY_COLLECTION

        if not self.client:
            return []

        try:
            collection = self.client.get_collection(CHROMA_COMPANY_COLLECTION)
            
            # Use 0 if collection is empty
            count = collection.count()
            n_res = min(top_k, count) if count > 0 else 0
            
            if n_res == 0:
                logger.warning(f"[VectorStore] Company collection '{CHROMA_COMPANY_COLLECTION}' is empty.")
                return []

            results = collection.query(
                query_texts = [query],
                n_results   = n_res,
            )

            output = []
            if results and results["documents"]:
                docs      = results["documents"][0]
                metas     = results["metadatas"][0]
                distances = results["distances"][0]

                for doc, meta, dist in zip(docs, metas, distances):
                    output.append({
                        "text":     doc,
                        "metadata": meta,
                        "distance": round(dist, 4),
                    })

            logger.info(f"[VectorStore] Company search '{query[:40]}' → {len(output)} results")
            return output
        except Exception as e:
            logger.error(f"[VectorStore] search_company failed: {e}")
            return []

    def get_company_chunk_count(self) -> int:
        """Return number of company profile chunks stored."""
        from app.core.constants import CHROMA_COMPANY_COLLECTION
        try:
            collection = self.client.get_collection(CHROMA_COMPANY_COLLECTION)
            return collection.count()
        except Exception:
            return 0

