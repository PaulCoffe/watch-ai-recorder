"""Automatic audio retention cleanup to save disk space while keeping transcripts."""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import SessionRecord

logger = logging.getLogger(__name__)

_TERMINAL_CLEANUP_STATUSES = ("completed", "filtered_noise")


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _delete_session_audio_files(record: SessionRecord, recordings_dir: Path) -> bool:
    """Remove stored audio files and empty session directory; clear DB path fields."""
    deleted_any = False
    for raw_path in (record.watch_audio_path, record.phone_audio_path, record.mix_audio_path):
        if not raw_path:
            continue
        file_path = Path(raw_path)
        if file_path.exists() and file_path.is_file():
            file_path.unlink(missing_ok=True)
            deleted_any = True

    record.watch_audio_path = None
    record.phone_audio_path = None
    record.mix_audio_path = None

    session_dir = recordings_dir / record.session_id
    if session_dir.exists() and session_dir.is_dir() and not any(session_dir.iterdir()):
        session_dir.rmdir()

    return deleted_any


async def cleanup_expired_audio(
    session_factory: async_sessionmaker[AsyncSession],
    recordings_dir: Path,
    retention_hours: int,
    now: datetime | None = None,
) -> int:
    """Delete audio files for completed/noise sessions past AUDIO_RETENTION_HOURS.

    Returns the number of sessions whose audio references were purged.
    - `retention_hours < 0`: disabled (keep audio forever).
    - `retention_hours == 0`: purge audio immediately after processing completes.
    - `retention_hours > 0`: purge audio for sessions updated >= N hours ago.
    """
    if retention_hours < 0:
        return 0

    current_time = _as_utc(now or datetime.now(UTC))
    cutoff = current_time - timedelta(hours=retention_hours)

    purged_sessions = 0
    async with session_factory() as db:
        stmt = select(SessionRecord).where(
            SessionRecord.status.in_(_TERMINAL_CLEANUP_STATUSES),
            SessionRecord.keep_audio.is_(False),
            or_(
                SessionRecord.watch_audio_path.is_not(None),
                SessionRecord.phone_audio_path.is_not(None),
                SessionRecord.mix_audio_path.is_not(None),
            ),
        )
        records = (await db.scalars(stmt)).all()

        for record in records:
            if record.keep_audio:
                continue
            updated_utc = _as_utc(record.updated_at)
            if retention_hours == 0 or updated_utc <= cutoff:
                _delete_session_audio_files(record, recordings_dir)
                purged_sessions += 1

        if purged_sessions > 0:
            await db.commit()
            logger.info("Purged expired audio files for %d session(s)", purged_sessions)

    return purged_sessions
