"""SQLAlchemy ORM models for recording sessions."""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for backend ORM models."""


class SessionRecord(Base):
    """Persistent state of a single recording session."""

    __tablename__ = "sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    source_type: Mapped[str] = mapped_column(String(32), index=True)

    started_at_ms: Mapped[int] = mapped_column(BigInteger, index=True)
    stopped_at_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)

    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_decisions_json: Mapped[str] = mapped_column(Text, default="[]")
    action_items_json: Mapped[str] = mapped_column(Text, default="[]")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    utterances_json: Mapped[str] = mapped_column(Text, default="[]")
    speakers_json: Mapped[str] = mapped_column(Text, default="[]")
    speakers_count: Mapped[int] = mapped_column(Integer, default=0)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)

    in_pocket: Mapped[bool] = mapped_column(Boolean, default=False)
    is_flat_face_down: Mapped[bool] = mapped_column(Boolean, default=False)
    lux: Mapped[float | None] = mapped_column(Float, nullable=True)
    proximity_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    accel_z: Mapped[float | None] = mapped_column(Float, nullable=True)
    recording_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    custom_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    device_info_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    selected_track: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sync_offset_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    watch_snr_db: Mapped[float | None] = mapped_column(Float, nullable=True)
    phone_snr_db: Mapped[float | None] = mapped_column(Float, nullable=True)
    phone_discarded_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)

    watch_audio_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    phone_audio_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mix_audio_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    obsidian_exported: Mapped[bool] = mapped_column(Boolean, default=False)
    obsidian_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    keep_audio: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )
