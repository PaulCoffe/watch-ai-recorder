"""Tests for automatic audio retention cleanup (immediate and age-based)."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db.models import SessionRecord
from app.main import create_app
from app.pipeline.retention import cleanup_expired_audio


def test_immediate_audio_deletion_when_retention_zero(
    tmp_path: Path,
    sample_wav_bytes: bytes,
) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        whisper_backend="mock",
        diarization_backend="mock",
        llm_backend="disabled",
        audio_retention_hours=0,
    )
    app = create_app(settings)
    session_id = "44444444-4444-4444-8444-444444444444"

    with TestClient(app) as client:
        meta = {
            "session_id": session_id,
            "started_at_ms": 1764192000000,
            "stopped_at_ms": 1764192001500,
            "source_type": "watch_only",
            "in_pocket": False,
            "is_flat_face_down": False,
        }
        up = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert up.status_code == 202

        # Audio directory & files should be purged while transcript/utterances/summary stay intact
        session_dir = settings.recordings_dir / session_id
        assert not session_dir.exists()

        detail = client.get(f"/api/v1/sessions/{session_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["status"] == "completed"
        assert body["audio"]["mix_url"] is None
        assert body["audio"]["watch_url"] is None
        assert body["audio"]["phone_url"] is None
        assert len(body["utterances"]) > 0
        assert len(body["speakers"]) == 2
        assert body["summary"]
        assert body["transcript"]

        assert client.get(f"/api/v1/sessions/{session_id}/audio/mix").status_code == 404
        assert client.post(f"/api/v1/sessions/{session_id}/reprocess").status_code == 409


def test_age_based_audio_retention_and_keep_forever(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        whisper_backend="mock",
        diarization_backend="mock",
        llm_backend="disabled",
        audio_retention_hours=-1,
    )
    app = create_app(settings)
    now = datetime.now(UTC)

    old_id = "old-session-1"
    fresh_id = "fresh-session-1"

    with TestClient(app):
        old_dir = settings.recordings_dir / old_id
        fresh_dir = settings.recordings_dir / fresh_id
        old_dir.mkdir(parents=True)
        fresh_dir.mkdir(parents=True)

        old_watch = old_dir / "watch.m4a"
        old_mix = old_dir / "mix.m4a"
        fresh_watch = fresh_dir / "watch.m4a"
        old_watch.write_bytes(b"old-watch-bytes")
        old_mix.write_bytes(b"old-mix-bytes")
        fresh_watch.write_bytes(b"fresh-watch-bytes")

        async def _seed() -> None:
            async with app.state.session_factory() as db:
                db.add(
                    SessionRecord(
                        session_id=old_id,
                        status="completed",
                        source_type="watch_only",
                        started_at_ms=1764000000000,
                        summary="Expired session summary",
                        transcript="[00:00] Speaker 1: Kept forever.",
                        utterances_json=json.dumps(
                            [
                                {
                                    "speaker_id": "SPEAKER_00",
                                    "speaker_name": "Speaker 1",
                                    "start_sec": 0.0,
                                    "end_sec": 2.0,
                                    "text": "Kept forever.",
                                    "is_overlap": False,
                                }
                            ]
                        ),
                        watch_audio_path=str(old_watch),
                        mix_audio_path=str(old_mix),
                        updated_at=now - timedelta(hours=25),
                    )
                )
                db.add(
                    SessionRecord(
                        session_id=fresh_id,
                        status="completed",
                        source_type="watch_only",
                        started_at_ms=1764100000000,
                        summary="Fresh session summary",
                        watch_audio_path=str(fresh_watch),
                        updated_at=now - timedelta(hours=2),
                    )
                )
                await db.commit()

        asyncio.run(_seed())

        # -1 keeps everything
        assert (
            asyncio.run(
                cleanup_expired_audio(
                    app.state.session_factory,
                    settings.recordings_dir,
                    retention_hours=-1,
                    now=now,
                )
            )
            == 0
        )
        assert old_watch.exists()

        # 24 hours deletes only expired session's audio, preserves transcript & fresh audio
        purged = asyncio.run(
            cleanup_expired_audio(
                app.state.session_factory,
                settings.recordings_dir,
                retention_hours=24,
                now=now,
            )
        )
        assert purged == 1
        assert not old_watch.exists()
        assert not old_mix.exists()
        assert not old_dir.exists()
        assert fresh_watch.exists()

        async def _verify_db() -> None:
            async with app.state.session_factory() as db:
                old_rec = await db.scalar(
                    select(SessionRecord).where(SessionRecord.session_id == old_id)
                )
                fresh_rec = await db.scalar(
                    select(SessionRecord).where(SessionRecord.session_id == fresh_id)
                )
                assert old_rec is not None
                assert old_rec.watch_audio_path is None
                assert old_rec.mix_audio_path is None
                assert old_rec.summary == "Expired session summary"
                assert old_rec.transcript == "[00:00] Speaker 1: Kept forever."
                assert "Kept forever." in old_rec.utterances_json

                assert fresh_rec is not None
                assert fresh_rec.watch_audio_path == str(fresh_watch)

        asyncio.run(_verify_db())


def test_pin_keep_audio_endpoint_and_retention_skip(
    tmp_path: Path,
    sample_wav_bytes: bytes,
) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        whisper_backend="mock",
        diarization_backend="mock",
        llm_backend="disabled",
        audio_retention_hours=24,
    )
    app = create_app(settings)
    session_id = "55555555-5555-4555-8555-555555555555"

    with TestClient(app) as client:
        meta = {
            "session_id": session_id,
            "started_at_ms": 1764192000000,
            "stopped_at_ms": 1764192001500,
            "source_type": "watch_only",
            "in_pocket": False,
            "is_flat_face_down": False,
        }
        up = client.post(
            "/api/v1/recordings/upload",
            data={"metadata_json": json.dumps(meta)},
            files={"watch_audio": ("watch.wav", sample_wav_bytes, "audio/wav")},
        )
        assert up.status_code == 202

        # Unknown session -> 404
        assert (
            client.patch(
                "/api/v1/sessions/unknown-session/pin",
                json={"keep_audio": True},
            ).status_code
            == 404
        )

        # Pin session audio
        pin_resp = client.patch(
            f"/api/v1/sessions/{session_id}/pin",
            json={"keep_audio": True},
        )
        assert pin_resp.status_code == 200
        assert pin_resp.json()["keep_audio"] is True

        listing = client.get("/api/v1/sessions")
        assert listing.status_code == 200
        assert listing.json()["items"][0]["keep_audio"] is True

        # Even with retention_hours=0 or far future timestamp, pinned session audio survives!
        purged = asyncio.run(
            cleanup_expired_audio(
                app.state.session_factory,
                settings.recordings_dir,
                retention_hours=0,
                now=datetime.now(UTC) + timedelta(days=30),
            )
        )
        assert purged == 0
        assert client.get(f"/api/v1/sessions/{session_id}/audio/mix").status_code == 200

        # Unpin -> retention now deletes it
        unpin_resp = client.patch(
            f"/api/v1/sessions/{session_id}/pin",
            json={"keep_audio": False},
        )
        assert unpin_resp.status_code == 200
        assert unpin_resp.json()["keep_audio"] is False

        purged_after_unpin = asyncio.run(
            cleanup_expired_audio(
                app.state.session_factory,
                settings.recordings_dir,
                retention_hours=0,
            )
        )
        assert purged_after_unpin == 1
        assert client.get(f"/api/v1/sessions/{session_id}/audio/mix").status_code == 404
