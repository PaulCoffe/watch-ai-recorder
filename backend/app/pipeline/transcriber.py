"""Speech-to-text transcriber backends with lazy model loading and mock support."""

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings


@dataclass(slots=True)
class TranscriptResult:
    text: str
    language: str | None = None


class BaseTranscriber(ABC):
    """Abstract interface for speech-to-text backends."""

    @abstractmethod
    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        """Transcribe an audio file and return text + detected language."""


class MockTranscriber(BaseTranscriber):
    """Lightweight deterministic transcriber for local dev and automated tests."""

    def __init__(
        self,
        text: str = "We agreed to deploy the self-hosted backend and verify watch sync.",
        language: str = "en",
    ) -> None:
        self.text = text
        self.language = language

    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        return TranscriptResult(text=self.text, language=self.language)


class FasterWhisperTranscriber(BaseTranscriber):
    """Local faster-whisper transcriber with lazy model initialization."""

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str = "",
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.language = language.strip() or None
        self._model: Any = None
        self._lock = asyncio.Lock()

    def _load_model_sync(self) -> Any:
        from faster_whisper import WhisperModel

        return WhisperModel(
            self.model_size,
            device=self.device,
            compute_type=self.compute_type,
        )

    def _transcribe_sync(self, model: Any, audio_path: Path) -> TranscriptResult:
        segments, info = model.transcribe(
            str(audio_path),
            language=self.language,
            vad_filter=True,
            beam_size=5,
        )
        text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        detected_lang = getattr(info, "language", None) or self.language
        return TranscriptResult(text=text, language=detected_lang)

    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        async with self._lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load_model_sync)
        return await asyncio.to_thread(self._transcribe_sync, self._model, audio_path)


class OpenAIWhisperAPITranscriber(BaseTranscriber):
    """Remote OpenAI-compatible /audio/transcriptions STT client."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str = "whisper-1",
        language: str = "",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.language = language.strip() or None

    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        if not self.base_url:
            raise ValueError("STT_API_BASE_URL must be configured for openai-api backend")

        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        data: dict[str, str] = {"model": self.model, "response_format": "verbose_json"}
        if self.language:
            data["language"] = self.language

        audio_bytes = audio_path.read_bytes()
        files = {"file": (audio_path.name, audio_bytes, "audio/mp4")}

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{self.base_url}/audio/transcriptions",
                headers=headers,
                data=data,
                files=files,
            )
            resp.raise_for_status()
            payload = resp.json()

        return TranscriptResult(
            text=str(payload.get("text", "")).strip(),
            language=payload.get("language") or self.language,
        )


def build_transcriber(settings: Settings) -> BaseTranscriber:
    """Instantiate the configured STT backend."""
    if settings.whisper_backend == "mock":
        return MockTranscriber()
    if settings.whisper_backend == "openai-api":
        return OpenAIWhisperAPITranscriber(
            base_url=settings.stt_api_base_url,
            api_key=settings.stt_api_key,
            model=settings.stt_api_model,
            language=settings.whisper_language,
        )
    return FasterWhisperTranscriber(
        model_size=settings.whisper_model,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
        language=settings.whisper_language,
    )
