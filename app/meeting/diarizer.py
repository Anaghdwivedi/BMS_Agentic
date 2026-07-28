import os
import json
from typing import List, Dict, Any
from app.services.llm_service import LLMService
from app.core.logger import get_logger

logger = get_logger(__name__)

DIARIZER_PROMPT = """
You are an expert at identifying speakers in a pre-bid meeting transcript.
Your task is to classify segments of the transcript into:
1. OFFICIAL (Tender Authority / Government Official)
2. BIDDER (Potential Bidder / Company Representative)
3. UNKNOWN

The transcript may use names or generic markers like "Speaker 1".
Based on the context (who is answering vs. asking about relaxations), assign the correct roles.

Return ONLY valid JSON in this shape:
{
  "segments": [
    {
      "speaker": "Name or Speaker ID",
      "role": "OFFICIAL/BIDDER/UNKNOWN",
      "text": "original text segment"
    }
  ]
}
"""

class Diarizer:
    """
    Identifies and classifies speakers in a transcript.
    """

    def __init__(self):
        self.llm = LLMService()

    def process(self, transcript: str) -> List[Dict[str, Any]]:
        """
        Uses LLM to identify speakers and their roles.
        """
        logger.info("[Diarizer] Identifying speakers from transcript...")
        try:
            # Use a slightly more concise prompt to save tokens
            prompt = f"Identify speakers and their dialogue in this transcript. Return ONLY JSON.\n\nTRANSCRIPT:\n{transcript[:10000]}"
            result = self.llm.generate_json(
                prompt=prompt,
                system=DIARIZER_PROMPT,
                max_tokens=4000
            )
            return result.get("segments", [])
        except Exception as e:
            logger.error(f"[Diarizer] Failed to identify speakers: {e}")
            # Fallback to a single speaker or basic regex if needed
            return [{"speaker": "Unknown", "role": "UNKNOWN", "text": transcript}]
