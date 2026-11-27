"""Background orchestration pipeline for uploaded and reprocessed sessions."""

import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audio.mixer import AudioMixer
from app.config import Settings
from app.db.models import SessionRecord, utc_now
from app.db.schemas import record_to_detail
from app.pipeline.diarizer import (
    BaseDiarizer,
    align_words_with_turns,
    build_diarizer,
)
from app.pipeline.llm import LLMAnalyzer, is_trivial_noise
from app.pipeline.obsidian import ObsidianExporter
from app.pipeline.retention import cleanup_expired_audio
from app.pipeline.transcriber import BaseTranscriber, build_transcriber

logger = logging.getLogger(__name__)


class SessionProcessor:
    """Runs mixing, STT, multi-speaker diarization, LLM analysis, and Obsidian export."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        mixer: AudioMixer | None = None,
        transcriber: BaseTranscriber | None = None,
        diarizer: BaseDiarizer | None = None,
        analyzer: LLMAnalyzer | None = None,
        exporter: ObsidianExporter | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.mixer = mixer or AudioMixer(
            min_phone_snr_db=settings.min_phone_snr_db,
            sync_max_lag_sec=settings.sync_max_lag_sec,
        )
        self.transcriber = transcriber or build_transcriber(settings)
        self.diarizer = diarizer or build_diarizer(settings)
        self.analyzer = analyzer or LLMAnalyzer(settings)
        if exporter is not None:
            self.exporter: ObsidianExporter | None = exporter
        elif settings.obsidian_export_enabled and settings.obsidian_export_dir.strip():
            self.exporter = ObsidianExporter(settings.obsidian_export_dir.strip())
        else:
            self.exporter = None

    @property
    def llm(self) -> LLMAnalyzer:
        """Expose active LLM analyzer instance."""
        return self.analyzer

    async def process_session(
        self,
        session_id: str,
        override_prompt: str | None = None,
    ) -> None:
        """Execute full pipeline for session_id, updating SQLite state at each stage."""
        async with self.session_factory() as db:
            record = await db.scalar(
                select(SessionRecord).where(SessionRecord.session_id == session_id)
            )
            if record is None:
                logger.warning("Session %s not found for processing", session_id)
                return

            record.status = "processing"
            record.error_message = None
            record.updated_at = utc_now()
            await db.commit()

            session_dir = self.settings.recordings_dir / session_id
            session_dir.mkdir(parents=True, exist_ok=True)
            watch_path = Path(record.watch_audio_path) if record.watch_audio_path else None
            phone_path = Path(record.phone_audio_path) if record.phone_audio_path else None
            in_pocket = record.in_pocket
            prompt = override_prompt if override_prompt is not None else record.custom_prompt
            existing_speaker_names = _load_existing_speaker_names(record.speakers_json)

        try:
            mix_result = await self.mixer.process_session(
                session_dir=session_dir,
                watch_path=watch_path,
                phone_path=phone_path,
                in_pocket=in_pocket,
            )
            transcript_res = await self.transcriber.transcribe(
                mix_result.asr_audio_path or mix_result.mix_audio_path
            )

            if is_trivial_noise(transcript_res.text):
                utterances = []
                speakers = []
                formatted_transcript = transcript_res.text
            else:
                diarization = await self.diarizer.diarize(
                    mix_result.mix_audio_path,
                    words=transcript_res.words,
                )
                utterances, speakers, formatted_transcript = align_words_with_turns(
                    words=transcript_res.words,
                    turns=diarization.turns,
                    fallback_text=transcript_res.text,
                    overlap_min_sec=self.settings.diarization_overlap_min_sec,
                    speaker_names=existing_speaker_names,
                )

            analysis = await self.analyzer.analyze(
                formatted_transcript or transcript_res.text,
                custom_prompt=prompt,
            )

            async with self.session_factory() as db:
                record = await db.scalar(
                    select(SessionRecord).where(SessionRecord.session_id == session_id)
                )
                if record is None:
                    return

                record.selected_track = mix_result.selected_track
                record.mix_audio_path = str(mix_result.mix_audio_path)
                record.duration_sec = mix_result.duration_sec
                record.sync_offset_ms = mix_result.sync_offset_ms
                record.watch_snr_db = mix_result.watch_snr_db
                record.phone_snr_db = mix_result.phone_snr_db
                record.phone_discarded_reason = mix_result.phone_discarded_reason

                record.transcript = formatted_transcript or transcript_res.text
                record.utterances_json = json.dumps([u.model_dump() for u in utterances])
                record.speakers_json = json.dumps([sp.model_dump() for sp in speakers])
                record.speakers_count = len(speakers)
                record.language = transcript_res.language

                record.title = analysis.title
                record.category = analysis.category
                record.summary = analysis.summary
                record.key_decisions_json = json.dumps(analysis.key_decisions)
                record.action_items_json = json.dumps(
                    [{"text": item, "done": False} for item in analysis.action_items]
                )
                record.tags_json = json.dumps(analysis.tags)
                record.status = "filtered_noise" if analysis.is_noise else "completed"
                record.updated_at = utc_now()

                if not analysis.is_noise and self.exporter is not None:
                    detail = record_to_detail(record)
                    export_path = self.exporter.export(detail)
                    record.obsidian_exported = True
                    record.obsidian_file_path = str(export_path)

                await db.commit()

            await cleanup_expired_audio(
                session_factory=self.session_factory,
                recordings_dir=self.settings.recordings_dir,
                retention_hours=self.settings.audio_retention_hours,
            )
        except Exception as exc:
            logger.exception("Failed processing session %s", session_id)
            async with self.session_factory() as db:
                record = await db.scalar(
                    select(SessionRecord).where(SessionRecord.session_id == session_id)
                )
                if record is not None:
                    record.status = "failed"
                    record.error_message = str(exc)
                    record.updated_at = utc_now()
                    await db.commit()


def _load_existing_speaker_names(speakers_json: str | None) -> dict[str, str]:
    if not speakers_json:
        return {}
    try:
        parsed = json.loads(speakers_json)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, list):
        return {}
    names: dict[str, str] = {}
    for entry in parsed:
        if isinstance(entry, dict) and entry.get("speaker_id") and entry.get("display_name"):
            names[str(entry["speaker_id"])] = str(entry["display_name"])
    return names
