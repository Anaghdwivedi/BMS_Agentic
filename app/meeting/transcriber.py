import os
from groq import Groq
from app.core.logger import get_logger
from app.core.config import settings

logger = get_logger(__name__)

class Transcriber:
    """
    Handles audio-to-text conversion using Groq Whisper API.
    """

    def __init__(self):
        self.api_key = settings.GROQ_API_KEY
        self.client = Groq(api_key=self.api_key)

    def transcribe(self, audio_path: str) -> str:
        """
        Transcribes a local audio file (.mp3, .wav, .m4a).
        """
        if not os.path.exists(audio_path):
            logger.error(f"[Transcriber] Audio file not found: {audio_path}")
            return ""

        logger.info(f"[Transcriber] Transcribing audio: {audio_path}")
        try:
            with open(audio_path, "rb") as file:
                transcription = self.client.audio.transcriptions.create(
                    file=file,
                    model="whisper-large-v3",
                    response_format="text"
                )
                return transcription
        except Exception as e:
            logger.error(f"[Transcriber] Transcription failed: {e}")
            return ""

    def process_raw_transcript(self, raw_text: str) -> str:
        """
        Cleans and formats a manually provided transcript.
        (Future-proofing for speaker cleanup)
        """
        return raw_text.strip()
