"""Modular audio source adapters for Wear OS, Android, and Stage 4 devices."""

from app.adapters.base import (
    AudioSourceAdapter,
    NormalizedAudioBundle,
    RawIngestPayload,
    SensorTelemetry,
)
from app.adapters.plaud_notepin import PlaudNotePinAdapter
from app.adapters.registry import AdapterRegistry, get_default_registry
from app.adapters.soundcore_work import SoundcoreWorkAdapter
from app.adapters.watch_duet import WatchDuetAdapter

__all__ = [
    "AdapterRegistry",
    "AudioSourceAdapter",
    "NormalizedAudioBundle",
    "PlaudNotePinAdapter",
    "RawIngestPayload",
    "SensorTelemetry",
    "SoundcoreWorkAdapter",
    "WatchDuetAdapter",
    "get_default_registry",
]
