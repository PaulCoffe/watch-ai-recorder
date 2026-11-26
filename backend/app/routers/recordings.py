"""Recording upload endpoint with idempotency and AudioSourceAdapter dispatch."""

import json
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import RawIngestPayload, SensorTelemetry
from app.adapters.registry import AdapterRegistry
from app.auth import verify_bearer_token
from app.config import Settings, get_settings
from app.db.database import get_db_session
from app.db.models import SessionRecord
from app.db.schemas import MetadataPayload, UploadResponse, format_utc_iso
from app.pipeline.processor import SessionProcessor

router = APIRouter(prefix="/api/v1/recordings", tags=["recordings"])


async def _read_limited(
    upload: UploadFile | None,
    max_bytes: int,
) -> tuple[str | None, bytes | None]:
    if upload is None:
        return None, None
    data = await upload.read()
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Uploaded file '{upload.filename}' exceeds MAX_UPLOAD_MB limit",
        )
    return upload.filename, data


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_bearer_token)],
)
async def upload_recording(
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    metadata_json: str = Form(...),
    watch_audio: UploadFile | None = File(default=None),
    phone_audio: UploadFile | None = File(default=None),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> UploadResponse:
    """Ingest a recording session idempotently by session_id and queue background processing."""
    try:
        raw_meta: dict[str, Any] = json.loads(metadata_json)
        meta = MetadataPayload.model_validate(raw_meta)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid metadata_json: {exc}",
        ) from exc

    existing = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == meta.session_id)
    )
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return UploadResponse(
            session_id=existing.session_id,
            status=existing.status,
            duplicate=True,
            created_at=format_utc_iso(existing.created_at),
        )

    if watch_audio is None and phone_audio is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one audio file (watch_audio or phone_audio) is required",
        )

    watch_filename, watch_bytes = await _read_limited(watch_audio, settings.max_upload_bytes)
    phone_filename, phone_bytes = await _read_limited(phone_audio, settings.max_upload_bytes)

    registry: AdapterRegistry = request.app.state.adapter_registry
    try:
        adapter = registry.get_adapter(meta.source_type, raw_meta)
        payload = RawIngestPayload(
            session_id=meta.session_id,
            source_type=meta.source_type,
            started_at_ms=meta.started_at_ms,
            stopped_at_ms=meta.stopped_at_ms,
            primary_filename=watch_filename,
            primary_bytes=watch_bytes,
            secondary_filename=phone_filename,
            secondary_bytes=phone_bytes,
            telemetry=SensorTelemetry(
                in_pocket=meta.in_pocket,
                is_flat_face_down=meta.is_flat_face_down,
                lux=meta.lux,
                proximity_cm=meta.proximity_cm,
                accel_z=meta.accel_z,
            ),
            raw_metadata=raw_meta,
        )
        session_dir = settings.recordings_dir / meta.session_id
        bundle = await adapter.ingest(payload, session_dir)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    duration_sec: float | None = None
    if meta.stopped_at_ms is not None and meta.stopped_at_ms >= meta.started_at_ms:
        duration_sec = round((meta.stopped_at_ms - meta.started_at_ms) / 1000.0, 3)

    record = SessionRecord(
        session_id=meta.session_id,
        status="queued",
        source_type=meta.source_type,
        started_at_ms=meta.started_at_ms,
        stopped_at_ms=meta.stopped_at_ms,
        duration_sec=duration_sec,
        in_pocket=meta.in_pocket,
        is_flat_face_down=meta.is_flat_face_down,
        lux=meta.lux,
        proximity_cm=meta.proximity_cm,
        accel_z=meta.accel_z,
        recording_mode=meta.recording_mode,
        custom_prompt=meta.custom_prompt,
        device_info_json=json.dumps(meta.device_info) if meta.device_info else None,
        watch_audio_path=str(bundle.primary_audio_path) if bundle.primary_audio_path else None,
        phone_audio_path=str(bundle.secondary_audio_path) if bundle.secondary_audio_path else None,
    )

    db.add(record)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_race = await db.scalar(
            select(SessionRecord).where(SessionRecord.session_id == meta.session_id)
        )
        if existing_race is not None:
            response.status_code = status.HTTP_200_OK
            return UploadResponse(
                session_id=existing_race.session_id,
                status=existing_race.status,
                duplicate=True,
                created_at=format_utc_iso(existing_race.created_at),
            )
        raise

    await db.refresh(record)
    processor: SessionProcessor = request.app.state.processor
    background_tasks.add_task(processor.process_session, record.session_id)

    return UploadResponse(
        session_id=record.session_id,
        status=record.status,
        duplicate=False,
        created_at=format_utc_iso(record.created_at),
    )
