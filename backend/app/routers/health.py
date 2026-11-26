"""Public healthcheck router."""

from fastapi import APIRouter, Depends

from app import __version__
from app.config import Settings, get_settings
from app.db.schemas import HealthResponse

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Public liveness and capability probe."""
    obsidian_enabled = bool(
        settings.obsidian_export_enabled and settings.obsidian_export_dir.strip()
    )
    return HealthResponse(
        status="ok",
        version=__version__,
        whisper_backend=settings.whisper_backend,
        diarization_backend=settings.diarization_backend,
        llm_backend=settings.llm_backend,
        obsidian_enabled=obsidian_enabled,
        auth_required=settings.auth_required,
    )
