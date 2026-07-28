"""
Meeting Agent — Phase 3 (Enhanced API Version)
=============================================
Location: app/agents/meeting_agent.py

Input sources:
    1. Fireflies meeting_id (Automated fetching via API)
    2. Fireflies transcript (Manual copy-paste)
    3. Audio file path (Groq Whisper fallback)

Flow:
    Fetch/Receive Transcript
         ↓
    Parse + Clean (Line-by-line)
         ↓
    Summary + Query Resolution + Unresolved Issues Detection (Claude)
         ↓
    Audio Download (Optional)
         ↓
    ChromaDB Store
"""
import os
from datetime import datetime
from pathlib import Path

from app.core.constants import (
    AGENT_MEETING, STATUS_COMPLETED, STATUS_FAILED,
    HITL_MEETING_REVIEW,
)
from app.core.logger import get_logger
from app.services.fireflies_service import FirefliesService
from app.meeting.meeting_analyzer import MeetingAnalyzer

logger = get_logger(__name__)


class MeetingAgent:
    """
    Phase 3 — Meeting Processing Agent (Enhanced)
    """

    def __init__(self):
        self.name = AGENT_MEETING
        self.fireflies = FirefliesService()
        self.analyzer = MeetingAnalyzer()

    def process(self, data: dict) -> dict:
        logger.info(f"[{self.name}] ── Phase 3 Starting ──────────────────────")

        tender_id    = data.get("tender_id", "unknown")
        meeting_id   = data.get("meeting_id")
        meeting_date = data.get("meeting_date", datetime.now().strftime("%Y-%m-%d"))

        # ── Step 1: Get transcript ────────────────────────────────
        transcript_data = self._get_transcript_data(data)
        transcript = transcript_data.get("transcript")
        
        if not transcript:
            return self._fail(
                "No transcript found. Provide 'meeting_id', 'transcript' text, or 'audio_path'."
            )

        source = transcript_data.get("source", "unknown")
        logger.info(f"[{self.name}] Source: {source} | {len(transcript)} chars")

        # ── Step 2: Analyze (Summary, Queries, Unresolved Issues) ──
        phase2_queries = self._get_queries(data)
        analysis = self.analyzer.analyze(
            transcript     = transcript,
            phase2_queries = phase2_queries
        )
        
        logger.info(
            f"[{self.name}] Analysis Complete: "
            f"Resolved={len(analysis.get('resolved_queries',[]))} | "
            f"Unresolved={len(analysis.get('unresolved_issues',[]))} | "
            f"New={len(analysis.get('new_queries',[]))}"
        )

        # ── Step 3: Audio Download (if applicable) ────────────────
        audio_local = None
        if transcript_data.get("audio_url"):
            output_dir = Path("outputs/meeting_audio")
            output_dir.mkdir(parents=True, exist_ok=True)
            audio_base = output_dir / f"meeting_{tender_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            audio_local = self.fireflies.download_audio(transcript_data["audio_url"], str(audio_base))

        # ── Step 4: Store in ChromaDB ─────────────────────────────
        self._store(tender_id, transcript, analysis)

        logger.info(f"[{self.name}] ── Phase 3 Complete ────────────────────────")

        return {
            "agent":             self.name,
            "status":            STATUS_COMPLETED,
            "tender_id":         tender_id,
            "meeting_id":        meeting_id,
            "meeting_date":      meeting_date,
            "transcript_source": source,
            "transcript":        transcript,
            "transcript_line_by_line": transcript_data.get("line_by_line", []),
            "audio_url":         transcript_data.get("audio_url"),
            "audio_local":       audio_local,
            "analysis":          analysis,
            "hitl": {
                "type":    HITL_MEETING_REVIEW,
                "status":  "PENDING",
                "stage":   3,
                "message": (
                    f"Review meeting summary. "
                    f"{len(analysis.get('resolved_queries',[]))} queries resolved, "
                    f"{len(analysis.get('unresolved_issues',[]))} unresolved issues identified. "
                ),
            },
            "message": (
                f"Meeting processed via {source}. "
                f"{len(analysis.get('resolved_queries',[]))} Phase 2 queries mapped. "
                f"{len(analysis.get('unresolved_issues', []))} unresolved issues found."
            ),
            "next_stage": "Stage 4 — Post-Meeting Query Refinement",
        }

    # ─────────────────────────────────────────────────────────────

    def _get_transcript_data(self, data: dict) -> dict:
        """ Fetches transcript from API, text, or audio. """
        
        # 1. Fireflies API (Best)
        mid = data.get("meeting_id")
        if mid:
            logger.info(f"[{self.name}] Fetching via Fireflies API: {mid}")
            t_data = self.fireflies.get_transcript(mid)
            if t_data:
                return {
                    "transcript": t_data.get("conversation_text"),
                    "line_by_line": t_data.get("line_by_line"),
                    "audio_url": t_data.get("audio_url"),
                    "source": "fireflies_api"
                }

        # 2. Direct text (Manual)
        transcript = data.get("transcript", "").strip()
        if transcript and len(transcript) > 30:
            return {"transcript": transcript, "source": "manual_transcript"}

        # 3. Audio file (Fallback)
        audio = data.get("audio_path", "")
        if audio and os.path.exists(audio):
            logger.info(f"[{self.name}] Transcribing audio: {audio}")
            try:
                from app.meeting.transcriber import Transcriber
                result = Transcriber().transcribe(audio)
                return {
                    "transcript": result["text"], 
                    "segments": result.get("segments", []), 
                    "source": "audio_whisper"
                }
            except Exception as e:
                logger.error(f"[{self.name}] Audio transcription failed: {e}")

        return {}

    def _get_queries(self, data: dict) -> list:
        stage_2 = data.get("stage_2", {})
        if not stage_2:
            return []
        output = stage_2.get("output", stage_2)
        return output.get("queries") or output.get("queries_generated") or []

    def _store(self, tender_id: str, transcript: str, analysis: dict):
        """Store meeting data in ChromaDB."""
        try:
            from app.rag.vector_store import VectorStore
            vs = VectorStore()
            chunks = []

            # Chunk transcript
            for i in range(0, len(transcript), 1000):
                chunks.append(transcript[i:i+1000])

            # Add key findings
            chunks.append(f"EXECUTIVE SUMMARY: {analysis.get('executive_summary', '')}")
            
            for issue in analysis.get("unresolved_issues", []):
                chunks.append(f"UNRESOLVED ISSUE: {issue.get('issue')} | context: {issue.get('context')}")

            if chunks:
                vs.store_chunks(
                    tender_id = tender_id,
                    chunks    = chunks,
                    metadatas = [{"source": "firefly_enhanced", "tender_id": tender_id}] * len(chunks),
                )
                logger.info(f"[{self.name}] ✅ {len(chunks)} chunks stored.")
        except Exception as e:
            logger.warning(f"[{self.name}] ChromaDB store skipped: {e}")

    def _fail(self, msg: str) -> dict:
        logger.error(f"[{self.name}] FAILED: {msg}")
        return {"agent": self.name, "status": STATUS_FAILED, "message": msg}
