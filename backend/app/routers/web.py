"""Web Admin UI router serving the Jinja2 dashboard."""

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app import __version__
from app.config import Settings, get_settings

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["web"])


@router.get("/", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """Render the self-hosted Watch AI Recorder Web Admin UI."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "version": __version__,
            "auth_required": settings.auth_required,
            "whisper_backend": settings.whisper_backend,
            "diarization_backend": settings.diarization_backend,
            "llm_backend": settings.llm_backend,
        },
    )
