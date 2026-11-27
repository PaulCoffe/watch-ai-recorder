"""Secure runtime settings API (masked secret responses, 0o600 persistence, hot reload)."""

from fastapi import APIRouter, Depends, Request

from app.auth import verify_bearer_token
from app.config import Settings, get_settings
from app.db.schemas import RuntimeSettingsResponse, RuntimeSettingsUpdateRequest
from app.pipeline.processor import SessionProcessor
from app.runtime_settings import mask_secret, save_runtime_overrides

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

_NON_SECRET_UPDATE_FIELDS: tuple[str, ...] = (
    "whisper_backend",
    "whisper_model",
    "whisper_language",
    "whisper_initial_prompt",
    "diarization_backend",
    "llm_backend",
    "llm_api_base_url",
    "llm_model",
    "llm_system_prompt",
    "audio_retention_hours",
)


def _to_masked_response(settings: Settings) -> RuntimeSettingsResponse:
    llm_masked = mask_secret(settings.llm_api_key)
    hf_masked = mask_secret(settings.hf_token)
    stt_masked = mask_secret(settings.stt_api_key)
    return RuntimeSettingsResponse(
        whisper_backend=settings.whisper_backend,
        whisper_model=settings.whisper_model,
        whisper_language=settings.whisper_language,
        whisper_initial_prompt=settings.whisper_initial_prompt,
        diarization_backend=settings.diarization_backend,
        llm_backend=settings.llm_backend,
        llm_api_base_url=settings.llm_api_base_url,
        llm_model=settings.llm_model,
        llm_system_prompt=settings.llm_system_prompt,
        audio_retention_hours=settings.audio_retention_hours,
        has_llm_api_key=bool(llm_masked),
        llm_api_key_masked=llm_masked,
        has_hf_token=bool(hf_masked),
        hf_token_masked=hf_masked,
        has_stt_api_key=bool(stt_masked),
        stt_api_key_masked=stt_masked,
    )


@router.get(
    "",
    response_model=RuntimeSettingsResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def get_runtime_settings(
    settings: Settings = Depends(get_settings),
) -> RuntimeSettingsResponse:
    """Return runtime configuration with secrets strictly masked."""
    return _to_masked_response(settings)


@router.put(
    "",
    response_model=RuntimeSettingsResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def update_runtime_settings(
    payload: RuntimeSettingsUpdateRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> RuntimeSettingsResponse:
    """Update runtime config/secrets, save 0o600 overrides, and hot-reload processor."""
    for field_name in _NON_SECRET_UPDATE_FIELDS:
        val = getattr(payload, field_name)
        if val is not None:
            setattr(settings, field_name, val.strip() if isinstance(val, str) else val)

    secret_specs = (
        ("llm_api_key", payload.llm_api_key, payload.clear_llm_api_key),
        ("hf_token", payload.hf_token, payload.clear_hf_token),
        ("stt_api_key", payload.stt_api_key, payload.clear_stt_api_key),
    )
    for attr_name, raw_value, clear_flag in secret_specs:
        if clear_flag:
            setattr(settings, attr_name, "")
        elif raw_value is not None and raw_value.strip():
            setattr(settings, attr_name, raw_value.strip())

    save_runtime_overrides(settings)
    request.app.state.processor = SessionProcessor(
        settings=settings,
        session_factory=request.app.state.session_factory,
    )
    return _to_masked_response(settings)
