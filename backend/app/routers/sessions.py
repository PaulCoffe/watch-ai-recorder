"""Sessions query, audio streaming, reprocessing, and task toggle endpoints."""

import json
import mimetypes
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import verify_audio_token, verify_bearer_token
from app.db.database import get_db_session
from app.db.models import SessionRecord, utc_now
from app.db.schemas import (
    ReprocessRequest,
    ReprocessResponse,
    SessionDetailResponse,
    SessionListResponse,
    TaskItem,
    TaskPatchRequest,
    TrackType,
    record_to_detail,
    record_to_summary,
)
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
    """Re-run mixing, transcription, and LLM analysis for an existing session."""
    record = await db.scalar(
        select(SessionRecord).where(SessionRecord.session_id == session_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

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
