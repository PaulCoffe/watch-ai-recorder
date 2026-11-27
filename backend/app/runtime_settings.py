"""Runtime settings persistence (0o600 JSON in data_dir) and secret masking."""

import json
import os
from pathlib import Path
from typing import Any

from app.config import Settings

RUNTIME_SETTINGS_FILENAME = "runtime_settings.json"

RUNTIME_OVERRIDE_FIELDS: tuple[str, ...] = (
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
    "llm_api_key",
    "hf_token",
    "stt_api_key",
)


def mask_secret(value: str | None) -> str:
    """Return a non-reversible masked representation of a secret string."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 6:
        return "••••"
    prefix = cleaned[:3] if cleaned.startswith(("sk-", "hf_")) else ""
    return f"{prefix}••••{cleaned[-4:]}"


def runtime_settings_path(settings: Settings) -> Path:
    return settings.data_dir / RUNTIME_SETTINGS_FILENAME


def apply_runtime_overrides(settings: Settings) -> Settings:
    """Load persisted runtime overrides from data_dir/runtime_settings.json if present."""
    path = runtime_settings_path(settings)
    if not path.exists() or not path.is_file():
        return settings

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return settings

    if not isinstance(raw, dict):
        return settings

    for field_name in RUNTIME_OVERRIDE_FIELDS:
        if field_name not in raw or raw[field_name] is None:
            continue
        setattr(settings, field_name, raw[field_name])

    return settings


def save_runtime_overrides(settings: Settings) -> Path:
    """Persist current runtime overridable fields to runtime_settings.json with mode 0o600."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    path = runtime_settings_path(settings)

    payload: dict[str, Any] = {
        field_name: getattr(settings, field_name)
        for field_name in RUNTIME_OVERRIDE_FIELDS
    }
    encoded = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, encoded)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)
    return path
