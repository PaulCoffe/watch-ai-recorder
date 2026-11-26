"""Watch + Phone duet ingestion adapter."""

from pathlib import Path

from app.adapters.base import (
    AudioSourceAdapter,
    NormalizedAudioBundle,
    RawIngestPayload,
    normalize_audio_extension,
)


class WatchDuetAdapter(AudioSourceAdapter):
    """Ingests Watch-only, Phone-only, and Dual-track Watch+Phone recordings."""

    source_types = ("watch_only", "duet", "phone_only")

    async def ingest(self, payload: RawIngestPayload, session_dir: Path) -> NormalizedAudioBundle:
        session_dir.mkdir(parents=True, exist_ok=True)

        primary_path: Path | None = None
        secondary_path: Path | None = None

        if payload.primary_bytes:
            ext = normalize_audio_extension(payload.primary_filename)
            primary_path = session_dir / f"watch{ext}"
            primary_path.write_bytes(payload.primary_bytes)

        if payload.secondary_bytes:
            ext = normalize_audio_extension(payload.secondary_filename)
            secondary_path = session_dir / f"phone{ext}"
            secondary_path.write_bytes(payload.secondary_bytes)

        bundle = NormalizedAudioBundle(
            session_id=payload.session_id,
            source_type=payload.source_type,
            started_at_ms=payload.started_at_ms,
            stopped_at_ms=payload.stopped_at_ms,
            primary_audio_path=primary_path,
            secondary_audio_path=secondary_path,
            telemetry=payload.telemetry,
            raw_metadata=payload.raw_metadata,
        )
        await self.validate(bundle)
        return bundle

    async def validate(self, bundle: NormalizedAudioBundle) -> None:
        has_primary = (
            bundle.primary_audio_path is not None and bundle.primary_audio_path.exists()
        )
        has_secondary = (
            bundle.secondary_audio_path is not None and bundle.secondary_audio_path.exists()
        )

        if not has_primary and not has_secondary:
            raise ValueError(
                "At least one non-empty audio track (watch_audio or phone_audio) is required"
            )

        if bundle.source_type == "watch_only" and not has_primary:
            raise ValueError("source_type='watch_only' requires watch_audio")

        if bundle.source_type == "phone_only" and not has_secondary and not has_primary:
            raise ValueError("source_type='phone_only' requires phone_audio")

        for path in (bundle.primary_audio_path, bundle.secondary_audio_path):
            if path is not None and path.stat().st_size == 0:
                raise ValueError(f"Audio file '{path.name}' is empty")
