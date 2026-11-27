"""Sessions query, audio streaming, reprocessing, task & speaker endpoints."""

import json
import mimetypes
import shutil
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import verify_audio_token, verify_bearer_token
from app.config import Settings, get_settings
from app.db.database import get_db_session
from app.db.models import SessionRecord, utc_now
from app.db.schemas import (
    KeepAudioPatchRequest,
    ReprocessRequest,
    ReprocessResponse,
    SessionDetailResponse,
    SessionListResponse,
    SpeakerInfo,
    SpeakerRenameRequest,
    TaskItem,
    TaskPatchRequest,
    TrackType,
    TranscriptUtterance,
    record_to_detail,
    record_to_summary,
)
from app.pipeline.diarizer import format_diarized_transcript
from app.pipeline.obsidian import ObsidianExporter
from app.pipeline.processor import SessionProcessor

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


@router.get(
    "",
    response_model=SessionListResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def list_sessions(
    q: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    source_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db_session),
) -> SessionListResponse:
    """List recording sessions ordered by started_at_ms DESC with search and filters."""
    filters = []
    if status_filter:
        filters.append(SessionRecord.status == status_filter)
    if source_type:
        filters.append(SessionRecord.source_type == source_type)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                SessionRecord.title.ilike(pattern),
                SessionRecord.summary.ilike(pattern),
                SessionRecord.transcript.ilike(pattern),
                SessionRecord.tags_json.ilike(pattern),
            )
        )

    count_stmt = select(func.count()).select_from(SessionRecord)
    items_stmt = select(SessionRecord).order_by(SessionRecord.started_at_ms.desc())
    if filters:
        count_stmt = count_stmt.where(*filters)
        items_stmt = items_stmt.where(*filters)

    total = int((await db.scalar(count_stmt)) or 0)
    rows = (await db.scalars(items_stmt.limit(limit).offset(offset))).all()

    return SessionListResponse(
        items=[record_to_summary(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{session_id}",
    response_model=SessionDetailResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def get_session(
    session_id: str,
    db: AsyncSession = Depends(get_db_session),
) -> SessionDetailResponse:
    """Return full details for a single recording session."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return record_to_detail(record)


@router.get(
    "/{session_id}/audio/{track}",
    dependencies=[Depends(verify_audio_token)],
)
async def stream_session_audio(
    session_id: str,
    track: TrackType,
    db: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    """Stream stored audio track (`mix`, `watch`, or `phone`) with range support."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    track_map = {
        "mix": record.mix_audio_path,
        "watch": record.watch_audio_path,
        "phone": record.phone_audio_path,
    }
    raw_path = track_map.get(track)
    if not raw_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Track not available")

    file_path = Path(raw_path)
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio file missing on disk",
        )

    media_type, _ = mimetypes.guess_type(file_path.name)
    if file_path.suffix.lower() == ".m4a":
        media_type = "audio/mp4"

    return FileResponse(
        path=file_path,
        media_type=media_type or "application/octet-stream",
        filename=file_path.name,
    )


@router.post(
    "/{session_id}/reprocess",
    response_model=ReprocessResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_bearer_token)],
)
async def reprocess_session(
    session_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    body: ReprocessRequest | None = None,
    db: AsyncSession = Depends(get_db_session),
) -> ReprocessResponse:
    """Re-run mixing, transcription, diarization, and LLM analysis for an existing session."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if not record.watch_audio_path and not record.phone_audio_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Audio files were purged by retention policy and cannot be reprocessed",
        )

    override_prompt = body.custom_prompt if body is not None else None
    if override_prompt is not None:
        record.custom_prompt = override_prompt
    record.status = "queued"
    record.error_message = None
    record.updated_at = utc_now()
    await db.commit()

    processor: SessionProcessor = request.app.state.processor
    background_tasks.add_task(processor.process_session, session_id, override_prompt)
    return ReprocessResponse(session_id=session_id, status="queued")


@router.patch(
    "/{session_id}/tasks/{task_index}",
    response_model=list[TaskItem],
    dependencies=[Depends(verify_bearer_token)],
)
async def update_task_status(
    session_id: str,
    task_index: int,
    payload: TaskPatchRequest,
    db: AsyncSession = Depends(get_db_session),
) -> list[TaskItem]:
    """Toggle `done` state for an action item by zero-based index."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    try:
        raw_items = json.loads(record.action_items_json or "[]")
    except json.JSONDecodeError:
        raw_items = []

    if not isinstance(raw_items, list) or task_index < 0 or task_index >= len(raw_items):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task index out of bounds",
        )

    item = raw_items[task_index]
    if isinstance(item, dict):
        item["done"] = payload.done
    else:
        raw_items[task_index] = {"text": str(item), "done": payload.done}

    record.action_items_json = json.dumps(raw_items)
    record.updated_at = utc_now()
    await db.commit()

    return [
        TaskItem(text=str(el.get("text", "")), done=bool(el.get("done", False)))
        if isinstance(el, dict)
        else TaskItem(text=str(el), done=False)
        for el in raw_items
    ]


@router.patch(
    "/{session_id}/speakers",
    response_model=SessionDetailResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def rename_session_speaker(
    session_id: str,
    payload: SpeakerRenameRequest,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SessionDetailResponse:
    """Rename a diarized speaker across utterances, transcript, and Obsidian export."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    raw_speakers = json.loads(record.speakers_json or "[]")
    raw_utterances = json.loads(record.utterances_json or "[]")
    speakers = [SpeakerInfo.model_validate(sp) for sp in raw_speakers if isinstance(sp, dict)]
    utterances = [
        TranscriptUtterance.model_validate(u) for u in raw_utterances if isinstance(u, dict)
    ]

    found_speaker = False
    for sp in speakers:
        if sp.speaker_id == payload.speaker_id:
            sp.display_name = payload.display_name
            found_speaker = True

    for utt in utterances:
        if utt.speaker_id == payload.speaker_id:
            utt.speaker_name = payload.display_name
            found_speaker = True

    if not found_speaker:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Speaker '{payload.speaker_id}' not found in session",
        )

    record.speakers_json = json.dumps([sp.model_dump() for sp in speakers])
    record.utterances_json = json.dumps([u.model_dump() for u in utterances])
    record.speakers_count = len(speakers)
    if utterances:
        record.transcript = format_diarized_transcript(utterances)
    record.updated_at = utc_now()

    detail = record_to_detail(record)
    if (
        settings.obsidian_export_enabled
        and settings.obsidian_export_dir.strip()
        and record.status != "filtered_noise"
    ):
        exporter = ObsidianExporter(settings.obsidian_export_dir.strip())
        export_path = exporter.export(detail)
        record.obsidian_exported = True
        record.obsidian_file_path = str(export_path)
        detail = record_to_detail(record)

    await db.commit()
    return detail


@router.patch(
    "/{session_id}/pin",
    response_model=SessionDetailResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def set_keep_audio(
    session_id: str,
    payload: KeepAudioPatchRequest,
    db: AsyncSession = Depends(get_db_session),
) -> SessionDetailResponse:
    """Pin or unpin session audio so retention cleanup skips or includes it."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    record.keep_audio = payload.keep_audio
    record.updated_at = utc_now()
    await db.commit()
    await db.refresh(record)
    return record_to_detail(record)


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_bearer_token)],
)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Delete a recording session from SQLite and remove its audio directory from disk."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    for raw_path in (record.watch_audio_path, record.phone_audio_path, record.mix_audio_path):
        if raw_path:
            Path(raw_path).unlink(missing_ok=True)

    session_dir = settings.recordings_dir / session_id
    if session_dir.exists() and session_dir.is_dir():
        shutil.rmtree(session_dir, ignore_errors=True)

    await db.delete(record)
    await db.commit()
    return {"deleted": True, "session_id": session_id}
