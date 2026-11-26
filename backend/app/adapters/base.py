"""Base interfaces and data structures for AudioSourceAdapter implementations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALLOWED_AUDIO_EXTENSIONS = {".m4a", ".ogg", ".wav", ".mp3"}


@dataclass(slots=True)
class SensorTelemetry:
    in_pocket: bool = False
    is_flat_face_down: bool = False
    lux: float | None = None
    proximity_cm: float | None = None
    accel_z: float | None = None


@dataclass(slots=True)
class RawIngestPayload:
    session_id: str
    source_type: str
    started_at_ms: int
    stopped_at_ms: int | None
    primary_filename: str | None
    primary_bytes: bytes | None
    secondary_filename: str | None
    secondary_bytes: bytes | None
    telemetry: SensorTelemetry
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class NormalizedAudioBundle:
    session_id: str
    source_type: str
    started_at_ms: int
    stopped_at_ms: int | None
    primary_audio_path: Path | None
    secondary_audio_path: Path | None
    telemetry: SensorTelemetry
    raw_metadata: dict[str, Any] = field(default_factory=dict)


def normalize_audio_extension(filename: str | None, default: str = ".m4a") -> str:
    """Validate and return a safe lowercase audio file extension."""
    if not filename:
        return default
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        allowed = sorted(ALLOWED_AUDIO_EXTENSIONS)
        raise ValueError(f"Unsupported audio extension '{ext}'. Allowed: {allowed}")
    return ext


class AudioSourceAdapter(ABC):
    """Extensible ingestion adapter for Wear OS, Android, and Stage 4 BLE/Wi-Fi pins."""

    source_types: tuple[str, ...]

    def can_handle(self, source_type: str, metadata: dict[str, Any]) -> bool:
        return source_type in self.source_types

    @abstractmethod
    async def ingest(self, payload: RawIngestPayload, session_dir: Path) -> NormalizedAudioBundle:
        """Persist, decrypt (if required by hardware), and normalize raw source files."""

    @abstractmethod
    async def validate(self, bundle: NormalizedAudioBundle) -> None:
        """Validate normalized audio files; raise ValueError on invalid or empty input."""
