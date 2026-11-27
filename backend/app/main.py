"""FastAPI application factory, lifespan initialization, and retention sweep task."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.adapters.registry import get_default_registry
from app.config import Settings, get_settings
from app.db.database import init_db
from app.pipeline.processor import SessionProcessor
from app.pipeline.retention import cleanup_expired_audio
from app.routers import health, recordings, sessions, web
from app.routers import settings as settings_router
from app.runtime_settings import apply_runtime_overrides

logger = logging.getLogger(__name__)

RETENTION_SWEEP_INTERVAL_SEC = 900  # 15 minutes


async def _retention_sweep_loop(
    settings: Settings,
    app_instance: FastAPI,
) -> None:
    """Periodically delete audio files past AUDIO_RETENTION_HOURS."""
    while True:
        try:
            await cleanup_expired_audio(
                session_factory=app_instance.state.session_factory,
                recordings_dir=settings.recordings_dir,
                retention_hours=settings.audio_retention_hours,
            )
        except Exception:
            logger.exception("Audio retention sweep failed")
        await asyncio.sleep(RETENTION_SWEEP_INTERVAL_SEC)


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = custom_settings or get_settings()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        apply_runtime_overrides(resolved_settings)
        if not resolved_settings.auth_required:
            logger.warning(
                "API_TOKEN is empty: Bearer authentication is bypassed (development mode only)."
            )
        engine, session_factory = await init_db(resolved_settings)
        app_instance.state.settings = resolved_settings
        app_instance.state.engine = engine
        app_instance.state.session_factory = session_factory
        app_instance.state.adapter_registry = get_default_registry()
        app_instance.state.processor = SessionProcessor(
            settings=resolved_settings,
            session_factory=session_factory,
        )
        sweep_task = asyncio.create_task(
            _retention_sweep_loop(resolved_settings, app_instance)
        )
        try:
            yield
        finally:
            sweep_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweep_task
            await engine.dispose()

    application = FastAPI(
        title="Watch AI Recorder Backend",
        version=__version__,
        lifespan=lifespan,
    )

    if custom_settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved_settings

    application.include_router(health.router)
    application.include_router(recordings.router)
    application.include_router(sessions.router)
    application.include_router(settings_router.router)
    application.include_router(web.router)
    return application


app = create_app()
