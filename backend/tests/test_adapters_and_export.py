"""Tests for AudioSourceAdapters, LLM noise filtering, and Obsidian Markdown export."""

import asyncio
from pathlib import Path

import pytest

from app.adapters.base import RawIngestPayload, SensorTelemetry
from app.adapters.registry import get_default_registry
from app.config import Settings
from app.db.schemas import AudioInfo, SessionDetailResponse, TaskItem, TelemetryInfo
from app.pipeline.llm import LLMAnalyzer, _extract_json_object
from app.pipeline.obsidian import ObsidianExporter


def test_adapter_registry_and_stage4_skeletons(tmp_path: Path) -> None:
    async def _run() -> None:
        registry = get_default_registry()

        plaud = registry.get_adapter("plaud_notepin")
        soundcore = registry.get_adapter("soundcore_work")

        p_bundle = await plaud.ingest(
            RawIngestPayload(
                session_id="plaud-1",
                source_type="plaud_notepin",
                started_at_ms=1764192000000,
                stopped_at_ms=1764192010000,
                primary_filename="pin.ogg",
                primary_bytes=b"OggS-fake-audio-bytes",
                secondary_filename=None,
                secondary_bytes=None,
                telemetry=SensorTelemetry(),
            ),
            tmp_path / "plaud",
        )
        assert p_bundle.primary_audio_path is not None
        assert p_bundle.primary_audio_path.name == "plaud_notepin.ogg"

        s_bundle = await soundcore.ingest(
            RawIngestPayload(
                session_id="soundcore-1",
                source_type="soundcore_work",
                started_at_ms=1764192000000,
                stopped_at_ms=1764192010000,
                primary_filename="clip.m4a",
                primary_bytes=b"m4a-fake-audio-bytes",
                secondary_filename=None,
                secondary_bytes=None,
                telemetry=SensorTelemetry(),
            ),
            tmp_path / "soundcore",
        )
        assert s_bundle.primary_audio_path is not None
        assert s_bundle.primary_audio_path.name == "soundcore_work.m4a"

        with pytest.raises(NotImplementedError):
            await plaud.ingest(
                RawIngestPayload(
                    session_id="plaud-enc",
                    source_type="plaud_notepin",
                    started_at_ms=1764192000000,
                    stopped_at_ms=None,
                    primary_filename="pin.bin",
                    primary_bytes=b"cipher",
                    secondary_filename=None,
                    secondary_bytes=None,
                    telemetry=SensorTelemetry(),
                    raw_metadata={"encrypted": True},
                ),
                tmp_path / "plaud_enc",
            )

        with pytest.raises(ValueError):
            registry.get_adapter("unknown_device")

    asyncio.run(_run())


def test_llm_noise_filter_and_json_extraction(tmp_path: Path) -> None:
    async def _run() -> None:
        analyzer = LLMAnalyzer(Settings(data_dir=tmp_path, llm_backend="disabled"))

        for noisy in ("", "   ", "[Music]", "uh...", "one word"):
            res = await analyzer.analyze(noisy)
            assert res.is_noise is True
            assert res.category == "noise"

        fenced = """```json
        {"is_noise": false, "category": "idea", "title": "Watch Shortcut", "summary": "Add tile."}
        ```"""
        parsed = _extract_json_object(fenced)
        assert parsed["category"] == "idea"
        assert parsed["title"] == "Watch Shortcut"

    asyncio.run(_run())


def test_obsidian_markdown_export(tmp_path: Path) -> None:
    export_dir = tmp_path / "ObsidianRecordings"
    exporter = ObsidianExporter(export_dir)

    session = SessionDetailResponse(
        session_id="550e8400-e29b-41d4-a716-446655440000",
        status="completed",
        source_type="duet",
        started_at_ms=1764192000000,
        stopped_at_ms=1764192095000,
        duration_sec=95.0,
        title="Architecture Sync Notes",
        category="meeting",
        summary="Agreed on dual-track recording contracts and CI APK pipeline.",
        key_decisions=["Use shared applicationId dev.watchairecorder on watch and phone"],
        action_items=[
            TaskItem(text="Configure GitHub Actions APK signing", done=False),
            TaskItem(text="Verify DataLayer transfer on real watch", done=True),
        ],
        tags=["architecture", "wear-os"],
        transcript="Full transcribed text from watch and phone.",
        language="en",
        telemetry=TelemetryInfo(in_pocket=False, is_flat_face_down=True),
        audio=AudioInfo(selected_track="mix", sync_offset_ms=142.5),
        obsidian_exported=False,
        error_message=None,
        created_at="2026-11-26T20:01:36Z",
        updated_at="2026-11-26T20:01:48Z",
    )

    out_path = exporter.export(session)
    assert out_path.exists()
    content = out_path.read_text(encoding="utf-8")

    assert content.startswith("---\n")
    assert "type: meeting" in content
    assert "project: Watch AI Recorder" in content
    assert "status: completed" in content
    assert "source: duet" in content
    assert "tags: [architecture, wear-os]" in content
    assert "[[Watch AI Recorder]]" in content
    assert "[[Galaxy Watch]] and [[Galaxy S25]]" in content
    assert "> [!abstract] Summary" in content
    assert "- [ ] Configure GitHub Actions APK signing" in content
    assert "- [x] Verify DataLayer transfer on real watch" in content
    assert "Full transcribed text from watch and phone." in content
    assert "\u2014" not in content  # No em dashes
