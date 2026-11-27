"""API endpoint, auth, idempotency, speaker rename, task toggle, and Web Admin UI tests."""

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
        diarization_backend="mock",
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
        assert body["diarization_backend"] == "mock"
        assert body["llm_backend"] == "disabled"
        assert body["obsidian_enabled"] is False
        assert body["auth_required"] is True


def test_bearer_auth_enforcement_and_audio_query_token(
    tmp_path: Path,
    sample_wav_bytes: bytes,
) -> None:
    app = create_app(_make_settings(tmp_path, api_token="my-secret-token"))
    with TestClient(app) as client:
        assert client.get("/api/v1/sessions").status_code == 401
        assert (
            client.get(
                "/api/v1/sessions",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code
            == 401
        )
        ok_resp = client.get(
            "/api/v1/sessions",
            headers={"Authorization": "Bearer my-secret-token"},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["total"] == 0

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

        audio_url = f"/api/v1/sessions/{meta['session_id']}/audio/watch"
        assert client.get(audio_url).status_code == 401
        assert client.get(f"{audio_url}?token=my-secret-token").status_code == 200


def test_upload_idempotency_diarization_and_speaker_rename(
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

        assert (
            client.post(
                "/api/v1/recordings/upload",
                data={"metadata_json": json.dumps(meta)},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/v1/recordings/upload",
                data={"metadata_json": "{not-valid-json"},
                files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/recordings/upload",
                data={"metadata_json": json.dumps({**meta, "session_id": "../escape"})},
                files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
            ).status_code
            == 422
        )

        first = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert first.status_code == 202
        assert first.json()["duplicate"] is False

        second = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert second.status_code == 200
        assert second.json()["duplicate"] is True

        listing = client.get("/api/v1/sessions")
        assert listing.status_code == 200
        listing_body = listing.json()
        assert listing_body["total"] == 1
        assert listing_body["items"][0]["speakers_count"] == 2

        filtered = client.get("/api/v1/sessions", params={"q": "watch sync", "status": "completed"})
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1

        detail = client.get(f"/api/v1/sessions/{session_id}")
        assert detail.status_code == 200
        detail_body = detail.json()
        assert detail_body["status"] == "completed"
        assert detail_body["audio"]["selected_track"] == "watch"
        assert len(detail_body["speakers"]) == 2
        assert any(u["is_overlap"] for u in detail_body["utterances"])
        assert detail_body["obsidian_exported"] is True
        md_files = list(obsidian_dir.glob("*.md"))
        assert len(md_files) == 1

        # Speaker rename: blank -> 422, unknown -> 404, valid -> 200 + Obsidian re-export
        assert (
            client.patch(
                f"/api/v1/sessions/{session_id}/speakers",
                json={"speaker_id": "SPEAKER_00", "display_name": "   "},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/v1/sessions/{session_id}/speakers",
                json={"speaker_id": "SPEAKER_99", "display_name": "Bob"},
            ).status_code
            == 404
        )
        renamed = client.patch(
            f"/api/v1/sessions/{session_id}/speakers",
            json={"speaker_id": "SPEAKER_00", "display_name": "Pavel"},
        )
        assert renamed.status_code == 200
        renamed_body = renamed.json()
        assert any(
            sp["speaker_id"] == "SPEAKER_00" and sp["display_name"] == "Pavel"
            for sp in renamed_body["speakers"]
        )
        assert any(
            u["speaker_id"] == "SPEAKER_00" and u["speaker_name"] == "Pavel"
            for u in renamed_body["utterances"]
        )
        assert "Pavel:" in renamed_body["transcript"]
        assert "Pavel" in md_files[0].read_text(encoding="utf-8")

        mix_stream = client.get(f"/api/v1/sessions/{session_id}/audio/mix")
        assert mix_stream.status_code == 200
        assert len(mix_stream.content) > 500

        reprocess = client.post(
            f"/api/v1/sessions/{session_id}/reprocess",
            json={"custom_prompt": "Summarize concisely."},
        )
        assert reprocess.status_code == 202
        assert reprocess.json()["status"] == "queued"

        ui_resp = client.get("/")
        assert ui_resp.status_code == 200
        assert "Watch AI Recorder" in ui_resp.text
        assert 'lang="ru"' in ui_resp.text
        assert "Панель управления" in ui_resp.text

        # Delete session removes DB row and disk folder
        assert client.delete("/api/v1/sessions/missing-id").status_code == 404
        del_resp = client.delete(f"/api/v1/sessions/{session_id}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True
        assert client.get(f"/api/v1/sessions/{session_id}").status_code == 404
        assert not (tmp_path / "data" / "recordings" / session_id).exists()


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

        patch_oob = client.patch(
            f"/api/v1/sessions/{session_id}/tasks/5",
            json={"done": True},
        )
        assert patch_oob.status_code == 404
