"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for Watch AI Recorder backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_host: str = "0.0.0.0"
    app_port: int = 8000
    data_dir: Path = Path("./data")
    api_token: str = Field(
        default="",
        validation_alias=AliasChoices("API_TOKEN", "API_BEARER_TOKEN"),
    )
    max_upload_mb: int = 200

    whisper_backend: Literal["gigaam", "faster-whisper", "openai-api", "mock"] = "faster-whisper"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_language: str = ""
    whisper_initial_prompt: str = ""
    gigaam_model: str = "gigaam-v3-e2e-rnnt"
    gigaam_quantization: str = "int8"

    stt_api_base_url: str = ""
    stt_api_key: str = ""
    stt_api_model: str = "whisper-1"

    diarization_backend: Literal[
        "wespeaker", "pyannote", "acoustic", "auto", "mock"
    ] = "auto"
    pyannote_model: str = "pyannote/speaker-diarization-3.1"
    hf_token: str = ""
    diarization_min_speakers: int | None = None
    diarization_max_speakers: int | None = None
    diarization_overlap_min_sec: float = 0.15

    llm_backend: Literal["openai-compatible", "gemini", "disabled"] = "openai-compatible"
    llm_api_base_url: str = Field(
        default="https://api.openai.com/v1",
        validation_alias=AliasChoices("LLM_API_BASE_URL", "LLM_BASE_URL"),
    )
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_system_prompt: str = ""

    min_phone_snr_db: float = 6.0
    sync_max_lag_sec: float = 4.0
    audio_retention_hours: int = 24

    obsidian_export_enabled: bool = False
    obsidian_export_dir: str = ""

    @field_validator("diarization_min_speakers", "diarization_max_speakers", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "watch_ai.db"

    @property
    def database_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.db_path.resolve()}"

    @property
    def auth_required(self) -> bool:
        return bool(self.api_token.strip())

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
