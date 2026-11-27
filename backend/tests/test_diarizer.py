"""Tests for multi-speaker diarization, acoustic clustering, and word-level alignment."""

import asyncio
from pathlib import Path

import numpy as np

from app.config import Settings
from app.pipeline.diarizer import (
    AcousticDiarizer,
    SpeakerTurn,
    align_words_with_turns,
    build_diarizer,
    diarize_pcm_acoustic,
)
from app.pipeline.transcriber import WordTiming
from tests.conftest import write_wav_file


def _synth_voice(
    duration_sec: float,
    formants_hz: tuple[float, float, float],
    sample_rate: int = 16000,
) -> np.ndarray:
    t = np.arange(int(duration_sec * sample_rate), dtype=np.float64) / sample_rate
    f1, f2, f3 = formants_hz
    sig = (
        0.5 * np.sin(2.0 * np.pi * f1 * t)
        + 0.35 * np.sin(2.0 * np.pi * f2 * t)
        + 0.25 * np.sin(2.0 * np.pi * f3 * t)
    )
    # Gentle amplitude modulation like speech syllables
    env = 0.65 + 0.35 * np.sin(2.0 * np.pi * 3.5 * t)
    return (0.4 * sig * env).astype(np.float32)


def test_word_alignment_and_overlap_detection() -> None:
    turns = [
        SpeakerTurn("SPEAKER_00", 0.0, 2.5),
        SpeakerTurn("SPEAKER_01", 2.1, 4.2),
        SpeakerTurn("SPEAKER_02", 4.4, 6.2),
    ]
    words = [
        WordTiming("Let's", 0.1, 0.5),
        WordTiming("review", 0.55, 1.0),
        WordTiming("contracts", 1.1, 2.05),
        WordTiming("Wait", 2.15, 2.45),
        WordTiming("I", 2.55, 2.8),
        WordTiming("agree", 2.9, 3.6),
        WordTiming("Ship", 4.5, 5.0),
        WordTiming("it", 5.05, 5.6),
    ]

    utterances, speakers, transcript = align_words_with_turns(
        words=words,
        turns=turns,
        overlap_min_sec=0.15,
    )

    assert len(speakers) == 3
    assert [sp.speaker_id for sp in speakers] == ["SPEAKER_00", "SPEAKER_01", "SPEAKER_02"]
    assert any(u.is_overlap and "Wait" in u.text for u in utterances)
    assert any(u.speaker_id == "SPEAKER_02" and "Ship it" in u.text for u in utterances)
    assert "[00:00] Speaker 1:" in transcript
    assert "(overlap)" in transcript


def test_acoustic_diarizer_separates_multiple_speakers(tmp_path: Path) -> None:
    sr = 16000
    pause = np.zeros(int(0.45 * sr), dtype=np.float32)

    # 3 distinct vocal formant profiles + repeat turn of speaker A
    spk_a1 = _synth_voice(1.2, (130.0, 480.0, 1100.0), sr)
    spk_b = _synth_voice(1.2, (260.0, 980.0, 2400.0), sr)
    spk_c = _synth_voice(1.2, (190.0, 1550.0, 3100.0), sr)
    spk_a2 = _synth_voice(1.2, (130.0, 480.0, 1100.0), sr)

    pcm = np.concatenate([spk_a1, pause, spk_b, pause, spk_c, pause, spk_a2])

    res = diarize_pcm_acoustic(pcm, sample_rate=sr)
    assert res.backend_used == "acoustic"
    assert len(res.speakers) >= 3
    # First and last turns share the same vocal profile -> same canonical cluster
    assert res.turns[0].speaker_id == res.turns[-1].speaker_id

    # Verify async WAV path via ffmpeg decode
    wav_path = write_wav_file(tmp_path / "multi.wav", pcm, sample_rate=sr)
    diarizer = AcousticDiarizer()
    async_res = asyncio.run(diarizer.diarize(wav_path))
    assert len(async_res.speakers) >= 3


def test_auto_diarizer_falls_back_to_acoustic_without_hf_token(tmp_path: Path) -> None:
    diarizer = build_diarizer(
        Settings(data_dir=tmp_path, diarization_backend="auto", hf_token="")
    )
    assert isinstance(diarizer, AcousticDiarizer)


def test_acoustic_diarizer_keeps_single_speaker_across_mic_tilt() -> None:
    from scipy import signal

    sr = 16000
    pause = np.zeros(int(0.45 * sr), dtype=np.float32)
    base_turn = _synth_voice(1.5, (150.0, 560.0, 1350.0), sr)
    # Simulate watch-vs-phone mic EQ tilt with a mild first-order high-shelf/pre-emphasis
    sos = signal.butter(1, 1000.0 / (0.5 * sr), btype="lowpass", output="sos")
    tilted_turn = signal.sosfiltfilt(sos, base_turn.astype(np.float64)).astype(np.float32) * 1.15

    pcm = np.concatenate([base_turn, pause, tilted_turn])
    res = diarize_pcm_acoustic(pcm, sample_rate=sr)
    assert len(res.speakers) == 1
    assert res.speakers == ["SPEAKER_00"]
