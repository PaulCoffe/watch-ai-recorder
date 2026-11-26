"""Adapter registry resolving ingestion adapters by source_type."""

from typing import Any

from app.adapters.base import AudioSourceAdapter
from app.adapters.plaud_notepin import PlaudNotePinAdapter
from app.adapters.soundcore_work import SoundcoreWorkAdapter
from app.adapters.watch_duet import WatchDuetAdapter


class AdapterRegistry:
    """Registry mapping source_type payloads to AudioSourceAdapter instances."""

    def __init__(self, adapters: list[AudioSourceAdapter] | None = None) -> None:
        self._adapters: list[AudioSourceAdapter] = adapters or []

    def register(self, adapter: AudioSourceAdapter) -> None:
        self._adapters.append(adapter)

    def get_adapter(
        self,
        source_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> AudioSourceAdapter:
        meta = metadata or {}
        for adapter in self._adapters:
            if adapter.can_handle(source_type, meta):
                return adapter
        raise ValueError(f"No AudioSourceAdapter registered for source_type='{source_type}'")


def get_default_registry() -> AdapterRegistry:
    """Build default registry with WatchDuet and Stage 4 pin adapters."""
    return AdapterRegistry(
        adapters=[
            WatchDuetAdapter(),
            PlaudNotePinAdapter(),
            SoundcoreWorkAdapter(),
        ]
    )
