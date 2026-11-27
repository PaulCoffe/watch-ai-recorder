"""Tests for multi-speaker diarization, acoustic clustering, and word-level alignment."""

import asyncio
from pathlib import Path

import numpy as np

from app.config import Settings
from app.pipeline.diarizer import (
    AcousticDiarizer,
    SpeakerTurn,
    WeSpeakerOnnxDiarizer,
    align_words_with_turns,
    build_diarizer,
    cluster_speaker_windows,
    compute_kaldi_fbank,
    diarize_pcm_acoustic,
    extract_word_guided_windows,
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


def test_auto_diarizer_selects_wespeaker_with_acoustic_fallback(tmp_path: Path) -> None:
    diarizer = build_diarizer(
        Settings(data_dir=tmp_path, diarization_backend="auto", hf_token="")
    )
    assert isinstance(diarizer, WeSpeakerOnnxDiarizer)
    assert diarizer.fallback_to_acoustic is True

    # Simulate offline/missing ONNX runtime failure -> graceful fallback to AcousticDiarizer
    def _fail_load() -> None:
        raise RuntimeError("offline")

    diarizer._load_session_sync = _fail_load  # type: ignore[method-assign]
    sr = 16000
    pcm = _synth_voice(1.5, (150.0, 560.0, 1350.0), sr)
    wav_path = write_wav_file(tmp_path / "fallback.wav", pcm, sample_rate=sr)
    res = asyncio.run(diarizer.diarize(wav_path))
    assert res.backend_used == "acoustic"
    assert res.speakers == ["SPEAKER_00"]


def test_kaldi_fbank_and_wespeaker_onnx_clustering(tmp_path: Path) -> None:
    sr = 16000
    pcm = np.concatenate(
        [
            _synth_voice(2.2, (130.0, 480.0, 1100.0), sr),
            _synth_voice(2.2, (260.0, 980.0, 2400.0), sr),
        ]
    )
    feats = compute_kaldi_fbank(pcm[: int(1.5 * sr)], sample_rate=sr)
    assert feats.ndim == 2 and feats.shape[1] == 80
    assert feats.dtype == np.float32
    assert np.allclose(feats.mean(axis=0), 0.0, atol=1e-4)

    wav_path = write_wav_file(tmp_path / "two_speakers.wav", pcm, sample_rate=sr)

    # Mock ONNX session returning orthogonal 256-D embeddings for first vs second half
    rng = np.random.default_rng(7)
    emb_a = rng.normal(0.0, 1.0, size=256)
    emb_b = rng.normal(0.0, 1.0, size=256)
    emb_b = emb_b - (np.dot(emb_b, emb_a) / np.dot(emb_a, emb_a)) * emb_a
    call_counter = {"idx": 0}

    class _FakeInput:
        name = "feats"

    class _FakeOnnxSession:
        def get_inputs(self):
            return [_FakeInput()]

        def run(self, _outputs, feed_dict):
            arr = feed_dict["feats"]
            assert arr.ndim == 3 and arr.shape[2] == 80
            idx = call_counter["idx"]
            call_counter["idx"] += 1
            vec = emb_a if idx < 3 else emb_b
            return [vec[None, :].astype(np.float32)]

    diarizer = WeSpeakerOnnxDiarizer(
        cache_dir=tmp_path / "models",
        session=_FakeOnnxSession(),
    )
    res = asyncio.run(diarizer.diarize(wav_path))
    assert res.backend_used == "wespeaker"
    assert res.speakers == ["SPEAKER_00", "SPEAKER_01"]
    assert len(res.turns) == 2
    # Sequential sliding windows resolve at midpoint so no false overlap occurs
    assert res.turns[0].end_sec == res.turns[1].start_sec

    words = [
        WordTiming("First", 0.2, 0.6),
        WordTiming("speaker", 0.7, 1.1),
        WordTiming("Second", 3.1, 3.6),
    ]
    utterances, _, _ = align_words_with_turns(words, res.turns, overlap_min_sec=0.15)
    assert all(not u.is_overlap for u in utterances)
    assert [u.speaker_id for u in utterances] == ["SPEAKER_00", "SPEAKER_01"]


def test_word_guided_windows_skip_pauses_and_merge_tiny_outliers(tmp_path: Path) -> None:
    sr = 16000
    # Spoken [0.0..1.5s], noisy/rustle pause [1.5..3.5s] with NO words, spoken [3.5..5.5s]
    pcm = np.concatenate(
        [
            _synth_voice(1.5, (140.0, 500.0, 1200.0), sr),
            np.random.default_rng(1).normal(0.0, 0.08, size=int(2.0 * sr)).astype(np.float32),
            _synth_voice(2.0, (140.0, 500.0, 1200.0), sr),
        ]
    )
    words = [
        WordTiming("Hello", 0.1, 0.7),
        WordTiming("there", 0.8, 1.4),
        WordTiming("Yes", 3.6, 4.4),
        WordTiming("agreed", 4.5, 5.4),
    ]
    win_samples = extract_word_guided_windows(words, len(pcm), sr)
    assert len(win_samples) >= 2
    # Every extracted window must stay inside word spans, never inside [1.5s, 3.5s] pause
    for s_idx, e_idx in win_samples:
        s_sec, e_sec = s_idx / sr, e_idx / sr
        assert not (s_sec >= 1.5 and e_sec <= 3.5)

    # Tiny < 1.8s outlier cluster within cosine distance < 0.78 merges into dominant speaker
    base = np.zeros(256, dtype=np.float64)
    base[0] = 1.0
    outlier = np.zeros(256, dtype=np.float64)
    outlier[0] = 0.65
    outlier[1] = np.sqrt(1.0 - 0.65**2)  # cosine distance = 0.35 (< 0.78)
    embs = np.vstack([base, base, outlier])
    merged_res = cluster_speaker_windows(
        windows_sec=[(0.0, 1.8), (1.8, 3.6), (3.6, 4.5)],
        embeddings=embs,
        distance_threshold=0.25,  # forces outlier into separate cluster initially
    )
    assert merged_res.speakers == ["SPEAKER_00"]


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
