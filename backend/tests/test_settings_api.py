"""Tests for secure runtime settings API, secret masking, 0o600 file mode, and hot-reload."""

import stat
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_settings(tmp_path: Path, api_token: str = "admin-token-123") -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        api_token=api_token,
        whisper_backend="mock",
        diarization_backend="mock",
        llm_backend="disabled",
    )


def test_settings_requires_bearer_auth(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/v1/settings").status_code == 401
        assert (
            client.put("/api/v1/settings", json={"llm_model": "deepseek-chat"}).status_code
            == 401
        )
        assert (
            client.get(
                "/api/v1/settings",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code
            == 401
        )


def test_settings_masking_permissions_preservation_and_hot_reload(tmp_path: Path) -> None:
    headers = {"Authorization": "Bearer admin-token-123"}
    raw_llm_key = "sk-deepseek-super-secret-9876"
    raw_hf_token = "hf_live_secret_token_4321"
    raw_stt_key = "stt-secret-key-5555"

    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        initial = client.get("/api/v1/settings", headers=headers)
        assert initial.status_code == 200
        assert initial.json()["has_llm_api_key"] is False
        assert initial.json()["llm_api_key_masked"] == ""

        put_resp = client.put(
            "/api/v1/settings",
            headers=headers,
            json={
                "llm_backend": "openai-compatible",
                "llm_api_base_url": "https://api.deepseek.com/v1",
                "llm_model": "deepseek-chat",
                "llm_api_key": raw_llm_key,
                "hf_token": raw_hf_token,
                "stt_api_key": raw_stt_key,
                "whisper_model": "medium",
                "diarization_backend": "acoustic",
                "audio_retention_hours": 72,
            },
        )
        assert put_resp.status_code == 200
        # Raw secrets MUST NEVER appear in HTTP responses
        assert raw_llm_key not in put_resp.text
        assert raw_hf_token not in put_resp.text
        assert raw_stt_key not in put_resp.text

        body = put_resp.json()
        assert body["has_llm_api_key"] is True
        assert body["llm_api_key_masked"] == "sk-••••9876"
        assert body["has_hf_token"] is True
        assert body["hf_token_masked"] == "hf_••••4321"
        assert body["has_stt_api_key"] is True
        assert body["stt_api_key_masked"] == "••••5555"
        assert body["llm_model"] == "deepseek-chat"
        assert body["audio_retention_hours"] == 72

        # Verify file permissions are strictly 0o600
        cfg_file = tmp_path / "data" / "runtime_settings.json"
        assert cfg_file.exists()
        assert stat.S_IMODE(cfg_file.stat().st_mode) == 0o600

        # Verify hot-reloaded processor.llm
        assert app.state.processor.llm.backend == "openai-compatible"
        assert app.state.processor.llm.base_url == "https://api.deepseek.com/v1"
        assert app.state.processor.llm.model == "deepseek-chat"
        assert app.state.processor.llm.api_key == raw_llm_key

        # Subsequent PUT with empty llm_api_key preserves existing secret
        put_empty = client.put(
            "/api/v1/settings",
            headers=headers,
            json={
                "llm_model": "deepseek-reasoner",
                "llm_api_key": "",
            },
        )
        assert put_empty.status_code == 200
        assert raw_llm_key not in put_empty.text
        assert put_empty.json()["has_llm_api_key"] is True
        assert put_empty.json()["llm_api_key_masked"] == "sk-••••9876"
        assert app.state.processor.llm.api_key == raw_llm_key
        assert app.state.processor.llm.model == "deepseek-reasoner"

        # Subsequent GET still masks all secrets
        get_again = client.get("/api/v1/settings", headers=headers)
        assert get_again.status_code == 200
        assert raw_llm_key not in get_again.text
        assert raw_hf_token not in get_again.text
        assert get_again.json()["llm_api_key_masked"] == "sk-••••9876"

    # Restart app on same data_dir -> persisted runtime_settings.json overrides apply cleanly
    restarted_app = create_app(_make_settings(tmp_path))
    with TestClient(restarted_app) as client2:
        resp2 = client2.get("/api/v1/settings", headers=headers)
        assert resp2.status_code == 200
        assert resp2.json()["llm_model"] == "deepseek-reasoner"
        assert resp2.json()["has_llm_api_key"] is True
        assert restarted_app.state.processor.llm.api_key == raw_llm_key

        # Explicit clear flag wipes the secret
        cleared = client2.put(
            "/api/v1/settings",
            headers=headers,
            json={"clear_llm_api_key": True},
        )
        assert cleared.status_code == 200
        assert cleared.json()["has_llm_api_key"] is False
        assert cleared.json()["llm_api_key_masked"] == ""
        assert restarted_app.state.processor.llm.api_key == ""

        # Switching speech-to-text backend to gigaam hot-reloads GigaAMTranscriber
        from app.pipeline.transcriber import GigaAMTranscriber

        giga_resp = client2.put(
            "/api/v1/settings",
            headers=headers,
            json={"whisper_backend": "gigaam", "whisper_language": "ru"},
        )
        assert giga_resp.status_code == 200
        assert giga_resp.json()["whisper_backend"] == "gigaam"
        assert isinstance(restarted_app.state.processor.transcriber, GigaAMTranscriber)
