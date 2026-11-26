"""FastAPI application factory and lifespan initialization."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.adapters.registry import get_default_registry
from app.config import Settings, get_settings
from app.db.database import init_db
from app.pipeline.processor import SessionProcessor
from app.routers import health, recordings, sessions, web

logger = logging.getLogger(__name__)


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = custom_settings or get_settings()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        if not resolved_settings.auth_required:
            logger.warning(
                "API_TOKEN is empty: Bearer authentication is bypassed (development mode only)."
            )
        engine, session_factory = await init_db(resolved_settings)
        app_instance.state.engine = engine
        app_instance.state.session_factory = session_factory
        app_instance.state.adapter_registry = get_default_registry()
        app_instance.state.processor = SessionProcessor(
            settings=resolved_settings,
            session_factory=session_factory,
        )
        try:
            yield
        finally:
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
    application.include_router(web.router)
    return application


app = create_app()
