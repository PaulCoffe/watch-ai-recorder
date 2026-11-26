"""Stage 4 adapter skeleton for Plaud NotePin S hardware ingestion."""

from pathlib import Path

from app.adapters.base import (
    AudioSourceAdapter,
    NormalizedAudioBundle,
    RawIngestPayload,
    normalize_audio_extension,
)


class PlaudNotePinAdapter(AudioSourceAdapter):
    """Ingests pre-decrypted or BLE-extracted audio from Plaud NotePin S."""

    source_types = ("plaud_notepin",)

    def decrypt_if_needed(self, raw_bytes: bytes, metadata: dict) -> bytes:
        """Hook for Stage 4 local hardware payload decryption using device pairing keys."""
        if metadata.get("encrypted", False):
            raise NotImplementedError(
                "Hardware decryption for encrypted Plaud NotePin blobs must run in BLE extractor"
            )
        return raw_bytes

    async def ingest(self, payload: RawIngestPayload, session_dir: Path) -> NormalizedAudioBundle:
        session_dir.mkdir(parents=True, exist_ok=True)
        audio_bytes = payload.primary_bytes or payload.secondary_bytes
        filename = payload.primary_filename or payload.secondary_filename

        primary_path: Path | None = None
        if audio_bytes:
            decrypted = self.decrypt_if_needed(audio_bytes, payload.raw_metadata)
            ext = normalize_audio_extension(filename, default=".ogg")
            primary_path = session_dir / f"plaud_notepin{ext}"
            primary_path.write_bytes(decrypted)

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
            raise ValueError("PlaudNotePinAdapter requires a non-empty audio file")
        if bundle.primary_audio_path.stat().st_size == 0:
            raise ValueError("PlaudNotePinAdapter audio file is empty")
