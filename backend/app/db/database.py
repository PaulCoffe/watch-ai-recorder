"""Async SQLite engine and session helpers."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings
from app.db.models import Base

_MIGRATION_COLUMNS: dict[str, str] = {
    "utterances_json": "TEXT NOT NULL DEFAULT '[]'",
    "speakers_json": "TEXT NOT NULL DEFAULT '[]'",
    "speakers_count": "INTEGER NOT NULL DEFAULT 0",
    "keep_audio": "BOOLEAN NOT NULL DEFAULT 0",
}


async def _ensure_schema_columns(engine: AsyncEngine) -> None:
    """Apply lightweight additive column migrations on existing SQLite databases."""
    async with engine.begin() as conn:
        result = await conn.execute(text("PRAGMA table_info(sessions)"))
        existing = {row[1] for row in result.fetchall()}
        for col_name, col_def in _MIGRATION_COLUMNS.items():
            if col_name not in existing:
                await conn.execute(
                    text(f"ALTER TABLE sessions ADD COLUMN {col_name} {col_def}")
                )


async def init_db(settings: Settings) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Ensure data directories exist, create tables, and return engine + session factory."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.recordings_dir.mkdir(parents=True, exist_ok=True)

    engine = create_async_engine(
        settings.database_url,
        echo=False,
        future=True,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _ensure_schema_columns(engine)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    return engine, session_factory


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an async database session from app state."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session
