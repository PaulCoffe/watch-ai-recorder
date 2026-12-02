"""Speech-to-text transcriber backends with word timestamps and lazy model loading."""

import asyncio
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from app.config import Settings


@dataclass(slots=True)
class WordTiming:
    word: str
    start_sec: float
    end_sec: float


@dataclass(slots=True)
class TranscriptResult:
    text: str
    language: str | None = None
    words: list[WordTiming] = field(default_factory=list)


class BaseTranscriber(ABC):
    """Abstract interface for speech-to-text backends."""

    @abstractmethod
    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        """Transcribe an audio file and return text, language, and timed words."""


def _interpolate_segment_words(text: str, start_sec: float, end_sec: float) -> list[WordTiming]:
    tokens = [tok for tok in text.strip().split() if tok]
    if not tokens:
        return []
    span = max(end_sec - start_sec, 0.1 * len(tokens))
    step = span / len(tokens)
    return [
        WordTiming(
            word=tok,
            start_sec=round(start_sec + idx * step, 3),
            end_sec=round(start_sec + (idx + 1) * step, 3),
        )
        for idx, tok in enumerate(tokens)
    ]


class MockTranscriber(BaseTranscriber):
    """Lightweight deterministic transcriber emitting word timestamps for tests."""

    def __init__(
        self,
        text: str = (
            "We agreed to deploy the self-hosted backend and verify watch sync. "
            "Wait, let's also double check CI APK signing."
        ),
        language: str = "en",
        words: list[WordTiming] | None = None,
    ) -> None:
        self.text = text
        self.language = language
        self._words = words

    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        if self._words is not None:
            words = list(self._words)
        else:
            tokens = [tok for tok in self.text.split() if tok]
            step = 0.35
            words = [
                WordTiming(
                    word=tok,
                    start_sec=round(idx * step, 3),
                    end_sec=round((idx + 1) * step - 0.03, 3),
                )
                for idx, tok in enumerate(tokens)
            ]
        return TranscriptResult(text=self.text, language=self.language, words=words)


def _decode_pcm_16k_sync(audio_path: Path) -> np.ndarray:
    """Decode audio to 16 kHz mono float32 PCM with gentle scalar boost for very quiet clips."""
    res = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "f32le",
            "pipe:1",
        ],
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg decode failed ({res.returncode}): {err}")
    if not res.stdout:
        return np.zeros(0, dtype=np.float32)
    audio_np = np.frombuffer(res.stdout, dtype=np.float32).copy()
    if len(audio_np) > 0:
        abs_audio = np.abs(audio_np)
        if float(np.max(abs_audio)) > 1e-5:
            p95 = float(np.percentile(abs_audio, 95))
            if 0.0 < p95 < 0.02:
                gain = min(10.0, 0.05 / p95)
                audio_np = np.clip(audio_np * gain, -0.98, 0.98).astype(np.float32)
    return audio_np


class FasterWhisperTranscriber(BaseTranscriber):
    """Local faster-whisper transcriber with lazy init and word-level timestamps."""

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str = "",
        initial_prompt: str = "",
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.language = language.strip() or None
        self.initial_prompt = initial_prompt.strip() or None
        self._model: Any = None
        self._lock = asyncio.Lock()

    def _load_model_sync(self) -> Any:
        from faster_whisper import WhisperModel

        return WhisperModel(
            self.model_size,
            device=self.device,
            compute_type=self.compute_type,
        )

    def _decode_audio_sync(self, audio_path: Path) -> np.ndarray:
        """Decode audio to 16 kHz mono float32 PCM without duplicate dynaudnorm."""
        return _decode_pcm_16k_sync(audio_path)

    def _transcribe_sync(self, model: Any, audio_path: Path) -> TranscriptResult:
        audio_np = self._decode_audio_sync(audio_path)
        if len(audio_np) == 0:
            return TranscriptResult(text="", language=self.language, words=[])

        transcribe_kwargs: dict[str, Any] = {
            "language": self.language,
            "temperature": (0.0, 0.2),
            "vad_filter": True,
            "vad_parameters": {
                "threshold": 0.25,
                "min_silence_duration_ms": 500,
                "speech_pad_ms": 300,
            },
            "condition_on_previous_text": False,
            "beam_size": 5,
            "word_timestamps": True,
        }
        if self.initial_prompt:
            transcribe_kwargs["initial_prompt"] = self.initial_prompt

        segments, info = model.transcribe(audio_np, **transcribe_kwargs)
        texts: list[str] = []
        words: list[WordTiming] = []
        for seg in segments:
            seg_text = seg.text.strip()
            if seg_text:
                texts.append(seg_text)
            seg_words = getattr(seg, "words", None) or []
            if seg_words:
                for w in seg_words:
                    token = str(getattr(w, "word", "")).strip()
                    if token:
                        w_start = max(0.0, float(getattr(w, "start", seg.start)))
                        w_end = max(w_start + 0.02, float(getattr(w, "end", w_start + 0.05)))
                        words.append(
                            WordTiming(
                                word=token,
                                start_sec=round(w_start, 3),
                                end_sec=round(w_end, 3),
                            )
                        )
            elif seg_text:
                words.extend(
                    _interpolate_segment_words(seg_text, float(seg.start), float(seg.end))
                )

        detected_lang = getattr(info, "language", None) or self.language
        return TranscriptResult(
            text=" ".join(texts).strip(),
            language=detected_lang,
            words=words,
        )

    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        async with self._lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load_model_sync)
        return await asyncio.to_thread(self._transcribe_sync, self._model, audio_path)


class OpenAIWhisperAPITranscriber(BaseTranscriber):
    """Remote OpenAI-compatible /audio/transcriptions STT client with word timestamps."""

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

        form_fields: list[tuple[str, str]] = [
            ("model", self.model),
            ("response_format", "verbose_json"),
            ("timestamp_granularities[]", "word"),
            ("timestamp_granularities[]", "segment"),
        ]
        if self.language:
            form_fields.append(("language", self.language))

        audio_bytes = audio_path.read_bytes()
        files = {"file": (audio_path.name, audio_bytes, "audio/mp4")}

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{self.base_url}/audio/transcriptions",
                headers=headers,
                data=form_fields,
                files=files,
            )
            resp.raise_for_status()
            payload = resp.json()

        words: list[WordTiming] = []
        raw_words = payload.get("words") or []
        if isinstance(raw_words, list) and raw_words:
            for item in raw_words:
                token = str(item.get("word", "")).strip()
                if token:
                    w_start = max(0.0, float(item.get("start", 0.0)))
                    w_end = max(w_start + 0.02, float(item.get("end", w_start + 0.05)))
                    words.append(
                        WordTiming(
                            word=token,
                            start_sec=round(w_start, 3),
                            end_sec=round(w_end, 3),
                        )
                    )
        else:
            for seg in payload.get("segments") or []:
                seg_text = str(seg.get("text", "")).strip()
                if seg_text:
                    words.extend(
                        _interpolate_segment_words(
                            seg_text,
                            float(seg.get("start", 0.0)),
                            float(seg.get("end", 0.0)),
                        )
                    )

        return TranscriptResult(
            text=str(payload.get("text", "")).strip(),
            language=payload.get("language") or self.language,
            words=words,
        )


class GigaAMTranscriber(BaseTranscriber):
    """Lightweight ONNX GigaAM v3 E2E-RNN-T transcriber with Silero VAD timestamps."""

    def __init__(
        self,
        model_name: str = "gigaam-v3-e2e-rnnt",
        quantization: str = "int8",
        language: str = "ru",
    ) -> None:
        self.model_name = model_name.strip() or "gigaam-v3-e2e-rnnt"
        self.quantization = quantization.strip()
        self.language = language.strip() or "ru"
        self._model: Any = None
        self._vad: Any = None
        self._lock = asyncio.Lock()

    def _load_models_sync(self) -> tuple[Any, Any]:
        import onnx_asr

        quant: str | None = self.quantization or None
        model = onnx_asr.load_model(self.model_name, quantization=quant)
        vad = onnx_asr.load_vad("silero")
        return model, vad

    def _transcribe_sync(self, model: Any, vad: Any, audio_path: Path) -> TranscriptResult:
        pcm = _decode_pcm_16k_sync(audio_path)
        if len(pcm) == 0:
            return TranscriptResult(text="", language=self.language, words=[])

        vad_model = model.with_vad(
            vad,
            threshold=0.25,
            min_silence_duration_ms=700,
            speech_pad_ms=400,
            max_speech_duration_s=22.0,
        )
        texts: list[str] = []
        words: list[WordTiming] = []
        for seg in vad_model.recognize(pcm, sample_rate=16000):
            seg_text = str(getattr(seg, "text", "")).strip()
            if not seg_text:
                continue
            seg_start = max(0.0, float(getattr(seg, "start", 0.0)))
            seg_end = max(seg_start + 0.05, float(getattr(seg, "end", seg_start + 0.5)))
            texts.append(seg_text)
            words.extend(_interpolate_segment_words(seg_text, seg_start, seg_end))

        # Short or very quiet clips may miss VAD onset; fall back to direct pass when <= 24s
        if not texts and len(pcm) <= 24 * 16000:
            direct_text = str(model.recognize(pcm, sample_rate=16000)).strip()
            if direct_text:
                texts.append(direct_text)
                words.extend(
                    _interpolate_segment_words(direct_text, 0.0, round(len(pcm) / 16000.0, 3))
                )

        return TranscriptResult(
            text=" ".join(texts).strip(),
            language=self.language,
            words=words,
        )

    async def transcribe(self, audio_path: Path) -> TranscriptResult:
        async with self._lock:
            if self._model is None or self._vad is None:
                self._model, self._vad = await asyncio.to_thread(self._load_models_sync)
        return await asyncio.to_thread(self._transcribe_sync, self._model, self._vad, audio_path)


def build_transcriber(settings: Settings) -> BaseTranscriber:
    """Instantiate the configured STT backend."""
    if settings.whisper_backend == "mock":
        return MockTranscriber()
    if settings.whisper_backend == "gigaam":
        return GigaAMTranscriber(
            model_name=settings.gigaam_model,
            quantization=settings.gigaam_quantization,
            language=settings.whisper_language or "ru",
        )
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
        initial_prompt=settings.whisper_initial_prompt,
    )
