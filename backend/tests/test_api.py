"""API endpoint, auth, idempotency, task toggle, and Web Admin UI tests."""

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_settings(
    tmp_path: Path,
    api_token: str = "",
    obsidian_dir: Path | None = None,
) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        api_token=api_token,
        whisper_backend="mock",
        llm_backend="disabled",
        obsidian_export_enabled=obsidian_dir is not None,
        obsidian_export_dir=str(obsidian_dir) if obsidian_dir else "",
    )


def test_health_endpoint_is_public(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, api_token="secret-token-123"))
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["whisper_backend"] == "mock"
        assert body["llm_backend"] == "disabled"
        assert body["obsidian_enabled"] is False
        assert body["auth_required"] is True


def test_bearer_auth_enforcement_and_audio_query_token(
    tmp_path: Path,
    sample_wav_bytes: bytes,
) -> None:
    app = create_app(_make_settings(tmp_path, api_token="my-secret-token"))
    with TestClient(app) as client:
        # Missing token -> 401
        assert client.get("/api/v1/sessions").status_code == 401
        # Wrong token -> 401
        assert (
            client.get(
                "/api/v1/sessions",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code
            == 401
        )
        # Valid token -> 200
        ok_resp = client.get(
            "/api/v1/sessions",
            headers={"Authorization": "Bearer my-secret-token"},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["total"] == 0

        # Upload with valid token
        meta = {
            "session_id": "11111111-1111-4111-8111-111111111111",
            "started_at_ms": 1764192000000,
            "stopped_at_ms": 1764192001500,
            "source_type": "watch_only",
            "in_pocket": False,
            "is_flat_face_down": False,
        }
        up = client.post(
            "/api/v1/recordings/upload",
            headers={"Authorization": "Bearer my-secret-token"},
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert up.status_code == 202

        # Audio route rejects unauthenticated access, allows ?token=...
        audio_url = f"/api/v1/sessions/{meta['session_id']}/audio/watch"
        assert client.get(audio_url).status_code == 401
        assert client.get(f"{audio_url}?token=my-secret-token").status_code == 200


def test_upload_idempotency_and_validation(
    tmp_path: Path,
    sample_wav_bytes: bytes,
) -> None:
    obsidian_dir = tmp_path / "vault"
    app = create_app(_make_settings(tmp_path, api_token="", obsidian_dir=obsidian_dir))

    with TestClient(app) as client:
        session_id = "22222222-2222-4222-8222-222222222222"
        meta = {
            "session_id": session_id,
            "started_at_ms": 1764192000000,
            "stopped_at_ms": 1764192001500,
            "source_type": "watch_only",
            "in_pocket": False,
            "is_flat_face_down": False,
            "lux": 120.0,
            "proximity_cm": 5.0,
            "accel_z": -9.8,
        }

        # Missing audio files -> 400
        no_audio = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
        )
        assert no_audio.status_code == 400

        # Invalid metadata -> 422
        bad_meta = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": "{not-valid-json"},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert bad_meta.status_code == 422

        # Path traversal in session_id -> 422
        traversal_meta = {**meta, "session_id": "../escape"}
        traversal_resp = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(traversal_meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert traversal_resp.status_code == 422

        # First upload -> 202 Accepted
        first = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert first.status_code == 202
        first_body = first.json()
        assert first_body["session_id"] == session_id
        assert first_body["duplicate"] is False

        # Second upload with same session_id -> 200 OK duplicate=True
        second = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert second.status_code == 200
        assert second.json()["duplicate"] is True

        # Only 1 session exists and background task completed it
        listing = client.get("/api/v1/sessions")
        assert listing.status_code == 200
        assert listing.json()["total"] == 1

        # Search and filter query params
        filtered = client.get("/api/v1/sessions", params={"q": "watch sync", "status": "completed"})
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1

        detail = client.get(f"/api/v1/sessions/{session_id}")
        assert detail.status_code == 200
        detail_body = detail.json()
        assert detail_body["status"] == "completed"
        assert detail_body["audio"]["selected_track"] == "watch"
        assert detail_body["obsidian_exported"] is True
        assert list(obsidian_dir.glob("*.md"))

        # Stream mixed m4a audio
        mix_stream = client.get(f"/api/v1/sessions/{session_id}/audio/mix")
        assert mix_stream.status_code == 200
        assert len(mix_stream.content) > 500

        # Reprocess endpoint returns 202
        reprocess = client.post(
            f"/api/v1/sessions/{session_id}/reprocess",
            json={"custom_prompt": "Summarize concisely."},
        )
        assert reprocess.status_code == 202
        assert reprocess.json()["status"] == "queued"

        # Web Admin UI renders at /
        ui_resp = client.get("/")
        assert ui_resp.status_code == 200
        assert "Watch AI Recorder" in ui_resp.text


def test_patch_task_status_and_bounds(tmp_path: Path) -> None:
    from app.db.models import SessionRecord

    app = create_app(_make_settings(tmp_path))
    session_id = "33333333-3333-4333-8333-333333333333"

    async def _seed() -> None:
        async with app.state.session_factory() as db:
            db.add(
                SessionRecord(
                    session_id=session_id,
                    status="completed",
                    source_type="duet",
                    started_at_ms=1764192000000,
                    action_items_json=json.dumps(
                        [
                            {"text": "Verify watch mic", "done": False},
                            {"text": "Check CI APK", "done": False},
                        ]
                    ),
                )
            )
            await db.commit()

    with TestClient(app) as client:
        asyncio.run(_seed())

        patch_ok = client.patch(
            f"/api/v1/sessions/{session_id}/tasks/1",
            json={"done": True},
        )
        assert patch_ok.status_code == 200
        tasks = patch_ok.json()
        assert tasks[0]["done"] is False
        assert tasks[1]["done"] is True

        # Out of bounds -> 404
        patch_oob = client.patch(
            f"/api/v1/sessions/{session_id}/tasks/5",
            json={"done": True},
        )
        assert patch_oob.status_code == 404
