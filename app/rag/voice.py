"""Voice questions: speech in Urdu, English or a mix becomes text, which the person checks before sending.

The recording is sent to OpenAI for transcription and is not stored by TeamMind.
"""

from functools import lru_cache

from openai import OpenAI

from app.core.config import settings
from app.profiles.live import approved_profile
from app.profiles.store import load_approved
from app.retrieval.retriever import MAIN

MAX_AUDIO_BYTES = 5 * 1024 * 1024  # several minutes of speech as browsers record it
AUDIO_TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3",
               "audio/wav": "wav", "audio/x-wav": "wav", "audio/x-m4a": "m4a"}
PRODUCT_WORDS = ["Nimbleleaf", "ShelfSense", "Awaaz", "Khata"]  # the demo company's


@lru_cache
def _client() -> OpenAI:
    return OpenAI(api_key=settings.openai_api_key, timeout=60)


def transcribe(audio: bytes, extension: str, team_id: str, space: str = MAIN) -> str:
    """The spoken words as text. The team's own terms are given as hints, so names are spelled right."""
    profile = load_approved(team_id) if space == MAIN else approved_profile(space, team_id)
    words = ["TeamMind"] if settings.demo_login else ["TeamMind", *PRODUCT_WORDS]
    terms = [t.term for t in profile.key_terms] if profile else []
    result = _client().audio.transcriptions.create(
        model=settings.transcribe_model,
        file=(f"question.{extension}", audio),
        languages=["en", "ur"],
        keywords=[*words, *terms],
    )
    return result.text.strip()[:2000]
