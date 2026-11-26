"""Stage 4 adapter skeleton for Anker Soundcore Work D3200 ingestion."""

from pathlib import Path

from app.adapters.base import (
    AudioSourceAdapter,
    NormalizedAudioBundle,
    RawIngestPayload,
    normalize_audio_extension,
)


class SoundcoreWorkAdapter(AudioSourceAdapter):
    """Ingests BLE/SoftAP extracted audio from Anker Soundcore Work D3200."""

    source_types = ("soundcore_work",)

    async def ingest(self, payload: RawIngestPayload, session_dir: Path) -> NormalizedAudioBundle:
        session_dir.mkdir(parents=True, exist_ok=True)
        audio_bytes = payload.primary_bytes or payload.secondary_bytes
        filename = payload.primary_filename or payload.secondary_filename

        primary_path: Path | None = None
        if audio_bytes:
            ext = normalize_audio_extension(filename, default=".ogg")
            primary_path = session_dir / f"soundcore_work{ext}"
            primary_path.write_bytes(audio_bytes)

        bundle = NormalizedAudioBundle(
            session_id=payload.session_id,
            source_type=payload.source_type,
            started_at_ms=payload.started_at_ms,
            stopped_at_ms=payload.stopped_at_ms,
            primary_audio_path=primary_path,
            secondary_audio_path=None,
            telemetry=payload.telemetry,
            raw_metadata=payload.raw_metadata,
        )
        await self.validate(bundle)
        return bundle

    async def validate(self, bundle: NormalizedAudioBundle) -> None:
        if bundle.primary_audio_path is None or not bundle.primary_audio_path.exists():
            raise ValueError("SoundcoreWorkAdapter requires a non-empty audio file")
        if bundle.primary_audio_path.stat().st_size == 0:
            raise ValueError("SoundcoreWorkAdapter audio file is empty")
