import requests
import json
from pathlib import Path
from typing import List, Dict, Any, Optional
from app.core.config import settings
from app.core.logger import get_logger

logger = get_logger(__name__)

class FirefliesService:
    """
    Service for interacting with Fireflies.ai GraphQL API.
    """
    ENDPOINT = "https://api.fireflies.ai/graphql"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or settings.FIREFLIES_API_KEY
        if not self.api_key:
            logger.error("[FirefliesService] No API key found in settings or provided.")

    def _query(self, query: str, variables: Dict[str, Any] = None, allow_http_errors: bool = False) -> Dict[str, Any]:
        """Generic GraphQL query executor."""
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {"query": query}
        if variables:
            payload["variables"] = variables

        try:
            response = requests.post(self.ENDPOINT, json=payload, headers=headers, timeout=30)
            if allow_http_errors and not response.ok:
                logger.info(f"[FirefliesService] API returned HTTP {response.status_code}")
                return {}

            response.raise_for_status()
            data = response.json()
            if "errors" in data:
                logger.error(f"[FirefliesService] API Error: {data['errors']}")
                raise RuntimeError(f"Fireflies API error: {data['errors']}")

            return data.get("data", {})
        except Exception as e:
            logger.error(f"[FirefliesService] Request failed: {e}")
            raise

    def list_meetings(self, limit: int = 50, skip: int = 0) -> List[Dict[str, Any]]:
        """Fetches a page of transcripts from Fireflies."""
        query = """
        query ListTranscripts($limit: Int, $skip: Int) {
            transcripts(limit: $limit, skip: $skip) {
                id
                title
                date
                duration
                participants
                organizer_email
            }
        }
        """
        data = self._query(query, {"limit": limit, "skip": skip})
        return data.get("transcripts", [])

    def get_all_meetings(self) -> List[Dict[str, Any]]:
        """Fetches ALL transcripts using pagination."""
        all_meetings = []
        limit = 50
        skip = 0
        logger.info("[FirefliesService] Fetching all meetings...")

        while True:
            batch = self.list_meetings(limit=limit, skip=skip)
            if not batch:
                break
            all_meetings.extend(batch)
            if len(batch) < limit:
                break
            skip += limit

        logger.info(f"[FirefliesService] Total meetings fetched: {len(all_meetings)}")
        return all_meetings

    def get_transcript(self, transcript_id: str) -> Dict[str, Any]:
        """Fetches full transcript details including sentences."""
        full_query = """
        query GetTranscript($id: String!) {
            transcript(id: $id) {
                id
                title
                date
                duration
                participants
                organizer_email
                transcript_text
                summary {
                    overview
                    short_summary
                    keywords
                    action_items
                    outline
                    bullet_gist
                    gist
                }
                sentences {
                    index
                    speaker_name
                    text
                    start_time
                    end_time
                }
                speakers {
                    id
                    name
                }
                audio_url
                video_url
            }
        }
        """
        try:
            data = self._query(full_query, {"id": transcript_id}, allow_http_errors=True)
            if not data:
                logger.info("[FirefliesService] Falling back to minimal transcript query...")
                minimal_query = """
                query GetTranscript($id: String!) {
                    transcript(id: $id) {
                        id
                        title
                        date
                        duration
                        sentences {
                            index
                            speaker_name
                            text
                            start_time
                            end_time
                        }
                    }
                }
                """
                data = self._query(minimal_query, {"id": transcript_id})

            transcript = data.get("transcript") or {}
            sentences = transcript.get("sentences") or []

            # Enhance transcript data
            transcript["total_sentences"] = len(sentences)
            transcript["conversation_text"] = "\n".join(
                f"{s.get('speaker_name', 'Unknown')}: {s.get('text', '')}"
                for s in sentences
            )
            transcript["line_by_line"] = [
                {
                    "line": line_num,
                    "speaker": s.get("speaker_name", "Unknown"),
                    "text": s.get("text", "").strip(),
                    "start_time": s.get("start_time"),
                    "end_time": s.get("end_time"),
                }
                for line_num, s in enumerate(sentences, start=1)
            ]

            return transcript
        except Exception as e:
            logger.error(f"[FirefliesService] Failed to fetch transcript {transcript_id}: {e}")
            return {}

    def download_audio(self, audio_url: str, output_path: str) -> Optional[str]:
        """Downloads audio file from Fireflies."""
        if not audio_url:
            return None

        logger.info(f"[FirefliesService] Downloading audio to {output_path} ...")
        try:
            with requests.get(audio_url, stream=True, timeout=120) as r:
                r.raise_for_status()
                
                # Check extension from content type if needed
                content_type = r.headers.get("Content-Type", "")
                final_path = Path(output_path)
                if "mp4" in content_type or "mpeg4" in content_type:
                    final_path = final_path.with_suffix(".mp4")
                elif "ogg" in content_type:
                    final_path = final_path.with_suffix(".ogg")
                elif "wav" in content_type:
                    final_path = final_path.with_suffix(".wav")
                else:
                    final_path = final_path.with_suffix(".mp3")

                with open(final_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)

            size_mb = final_path.stat().st_size / (1024 * 1024)
            logger.info(f"[FirefliesService] Audio saved: {final_path} ({size_mb:.1f} MB)")
            return str(final_path)
        except Exception as e:
            logger.error(f"[FirefliesService] Audio download failed: {e}")
            return None
