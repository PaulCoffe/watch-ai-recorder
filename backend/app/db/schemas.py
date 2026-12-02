"""Pydantic request and response schemas aligned with docs/CONTRACTS.md."""

import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.db.models import SessionRecord

SourceType = Literal["watch_only", "duet", "phone_only", "plaud_notepin", "soundcore_work"]
SessionStatus = Literal["queued", "processing", "completed", "filtered_noise", "failed"]
CategoryType = Literal["note", "idea", "meeting", "noise", "other"]
TrackType = Literal["mix", "watch", "phone"]


def format_utc_iso(dt: datetime) -> str:
    """Format a datetime as UTC ISO-8601 with trailing Z."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    whisper_backend: str
    diarization_backend: str
    llm_backend: str
    obsidian_enabled: bool
    auth_required: bool


class MetadataPayload(BaseModel):
    session_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    started_at_ms: int = Field(ge=0)
    stopped_at_ms: int | None = Field(default=None, ge=0)
    source_type: SourceType
    watch_sample_rate: int = 16000
    phone_sample_rate: int | None = None
    in_pocket: bool = False
    is_flat_face_down: bool = False
    lux: float | None = None
    proximity_cm: float | None = None
    accel_z: float | None = None
    recording_mode: str | None = None
    custom_prompt: str | None = None
    device_info: dict[str, Any] | None = None


class UploadResponse(BaseModel):
    session_id: str
    status: str
    duplicate: bool
    created_at: str


class TaskItem(BaseModel):
    text: str
    done: bool = False


class TranscriptUtterance(BaseModel):
    speaker_id: str
    speaker_name: str | None = None
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    text: str
    is_overlap: bool = False


class SpeakerInfo(BaseModel):
    speaker_id: str
    display_name: str
    talk_time_sec: float = Field(ge=0.0)


class SpeakerRenameRequest(BaseModel):
    speaker_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("speaker_id", "display_name")
    @classmethod
    def _must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Value must not be blank")
        return stripped


class TelemetryInfo(BaseModel):
    in_pocket: bool = False
    is_flat_face_down: bool = False
    lux: float | None = None
    proximity_cm: float | None = None
    accel_z: float | None = None


class AudioInfo(BaseModel):
    selected_track: str | None = None
    sync_offset_ms: float | None = None
    watch_snr_db: float | None = None
    phone_snr_db: float | None = None
    phone_discarded_reason: str | None = None
    mix_url: str | None = None
    watch_url: str | None = None
    phone_url: str | None = None


class SessionSummaryItem(BaseModel):
    session_id: str
    status: str
    source_type: str
    started_at_ms: int
    stopped_at_ms: int | None = None
    duration_sec: float | None = None
    title: str | None = None
    category: str | None = None
    summary: str | None = None
    tags: list[str] = Field(default_factory=list)
    selected_track: str | None = None
    speakers_count: int = 0
    action_items_count: int = 0
    obsidian_exported: bool = False
    keep_audio: bool = False
    created_at: str
    updated_at: str


class SessionListResponse(BaseModel):
    items: list[SessionSummaryItem]
    total: int
    limit: int
    offset: int


class SessionDetailResponse(BaseModel):
    session_id: str
    status: str
    source_type: str
    started_at_ms: int
    stopped_at_ms: int | None = None
    duration_sec: float | None = None
    title: str | None = None
    category: str | None = None
    summary: str | None = None
    key_decisions: list[str] = Field(default_factory=list)
    action_items: list[TaskItem] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    transcript: str | None = None
    utterances: list[TranscriptUtterance] = Field(default_factory=list)
    speakers: list[SpeakerInfo] = Field(default_factory=list)
    language: str | None = None
    telemetry: TelemetryInfo
    audio: AudioInfo
    obsidian_exported: bool = False
    keep_audio: bool = False
    error_message: str | None = None
    created_at: str
    updated_at: str


class ReprocessRequest(BaseModel):
    custom_prompt: str | None = None


class ReprocessResponse(BaseModel):
    session_id: str
    status: str


class TaskPatchRequest(BaseModel):
    done: bool


class KeepAudioPatchRequest(BaseModel):
    keep_audio: bool


class RuntimeSettingsResponse(BaseModel):
    whisper_backend: str
    whisper_model: str
    whisper_language: str
    whisper_initial_prompt: str
    diarization_backend: str
    llm_backend: str
    llm_api_base_url: str
    llm_model: str
    llm_system_prompt: str
    audio_retention_hours: int
    has_llm_api_key: bool
    llm_api_key_masked: str
    has_hf_token: bool
    hf_token_masked: str
    has_stt_api_key: bool
    stt_api_key_masked: str


class RuntimeSettingsUpdateRequest(BaseModel):
    whisper_backend: Literal["gigaam", "faster-whisper", "openai-api", "mock"] | None = None
    whisper_model: str | None = None
    whisper_language: str | None = None
    whisper_initial_prompt: str | None = None
    diarization_backend: Literal[
        "wespeaker", "pyannote", "acoustic", "auto", "mock"
    ] | None = None
    llm_backend: Literal["openai-compatible", "gemini", "disabled"] | None = None
    llm_api_base_url: str | None = None
    llm_model: str | None = None
    llm_system_prompt: str | None = None
    audio_retention_hours: int | None = None
    llm_api_key: str | None = None
    hf_token: str | None = None
    stt_api_key: str | None = None
    clear_llm_api_key: bool = False
    clear_hf_token: bool = False
    clear_stt_api_key: bool = False


def record_to_summary(record: SessionRecord) -> SessionSummaryItem:
    """Convert ORM SessionRecord to summary list item."""
    tags = [str(t) for t in _safe_json_list(record.tags_json)]
    action_items = _safe_json_list(record.action_items_json)
    return SessionSummaryItem(
        session_id=record.session_id,
        status=record.status,
        source_type=record.source_type,
        started_at_ms=record.started_at_ms,
        stopped_at_ms=record.stopped_at_ms,
        duration_sec=record.duration_sec,
        title=record.title,
        category=record.category,
        summary=record.summary,
        tags=tags,
        selected_track=record.selected_track,
        speakers_count=record.speakers_count or 0,
        action_items_count=len(action_items),
        obsidian_exported=record.obsidian_exported,
        keep_audio=bool(record.keep_audio),
        created_at=format_utc_iso(record.created_at),
        updated_at=format_utc_iso(record.updated_at),
    )


def record_to_detail(record: SessionRecord) -> SessionDetailResponse:
    """Convert ORM SessionRecord to full detail schema."""
    key_decisions = [str(d) for d in _safe_json_list(record.key_decisions_json)]
    raw_items = _safe_json_list(record.action_items_json)
    action_items = [
        TaskItem(text=str(item.get("text", "")), done=bool(item.get("done", False)))
        if isinstance(item, dict)
        else TaskItem(text=str(item), done=False)
        for item in raw_items
    ]
    tags = [str(t) for t in _safe_json_list(record.tags_json)]
    raw_utterances = _safe_json_list(record.utterances_json)
    utterances = [
        TranscriptUtterance.model_validate(u)
        for u in raw_utterances
        if isinstance(u, dict)
    ]
    raw_speakers = _safe_json_list(record.speakers_json)
    speakers = [
        SpeakerInfo.model_validate(sp)
        for sp in raw_speakers
        if isinstance(sp, dict)
    ]
    base_audio = f"/api/v1/sessions/{record.session_id}/audio"

    return SessionDetailResponse(
        session_id=record.session_id,
        status=record.status,
        source_type=record.source_type,
        started_at_ms=record.started_at_ms,
        stopped_at_ms=record.stopped_at_ms,
        duration_sec=record.duration_sec,
        title=record.title,
        category=record.category,
        summary=record.summary,
        key_decisions=key_decisions,
        action_items=action_items,
        tags=tags,
        transcript=record.transcript,
        utterances=utterances,
        speakers=speakers,
        language=record.language,
        telemetry=TelemetryInfo(
            in_pocket=record.in_pocket,
            is_flat_face_down=record.is_flat_face_down,
            lux=record.lux,
            proximity_cm=record.proximity_cm,
            accel_z=record.accel_z,
        ),
        audio=AudioInfo(
            selected_track=record.selected_track,
            sync_offset_ms=record.sync_offset_ms,
            watch_snr_db=record.watch_snr_db,
            phone_snr_db=record.phone_snr_db,
            phone_discarded_reason=record.phone_discarded_reason,
            mix_url=f"{base_audio}/mix" if record.mix_audio_path else None,
            watch_url=f"{base_audio}/watch" if record.watch_audio_path else None,
            phone_url=f"{base_audio}/phone" if record.phone_audio_path else None,
        ),
        obsidian_exported=record.obsidian_exported,
        keep_audio=bool(record.keep_audio),
        error_message=record.error_message,
        created_at=format_utc_iso(record.created_at),
        updated_at=format_utc_iso(record.updated_at),
    )
