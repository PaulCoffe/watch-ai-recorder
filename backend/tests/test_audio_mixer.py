"""Tests for acoustic cross-correlation alignment and pocket-vs-clean SNR decisions."""

import asyncio
import subprocess
from pathlib import Path

import numpy as np

from app.audio.mixer import (
    AudioMixer,
    compute_track_metrics,
    estimate_sync_offset_ms,
    evaluate_phone_track,
    switch_dominant_mic_pcm,
)
from tests.conftest import (
    generate_pocket_rustle_signal,
    generate_speech_band_signal,
    write_wav_file,
)


def test_cross_correlation_recovers_positive_and_negative_lag() -> None:
    sr = 16000
    watch_sig = generate_speech_band_signal(duration_sec=4.0, sample_rate=sr, delay_sec=0.0, seed=1)
    # Phone delayed by +180 ms relative to watch
    phone_delayed = generate_speech_band_signal(
        duration_sec=4.0, sample_rate=sr, delay_sec=0.180, seed=2
    )

    offset_ms, peak_corr = estimate_sync_offset_ms(watch_sig, phone_delayed, sample_rate=sr)
    assert peak_corr > 0.7
    assert abs(offset_ms - 180.0) <= 5.0

    # Watch delayed by 220 ms relative to phone (so phone leads -> negative lag)
    watch_delayed = generate_speech_band_signal(
        duration_sec=4.0, sample_rate=sr, delay_sec=0.220, seed=3
    )
    offset_neg_ms, peak_neg = estimate_sync_offset_ms(watch_delayed, watch_sig, sample_rate=sr)
    assert peak_neg > 0.7
    assert abs(offset_neg_ms - (-220.0)) <= 5.0


def test_pocket_vs_clean_snr_decision() -> None:
    clean_watch = compute_track_metrics(
        generate_speech_band_signal(duration_sec=3.0, snr_db=22.0)
    )
    clean_phone = compute_track_metrics(
        generate_speech_band_signal(duration_sec=3.0, snr_db=24.0)
    )
    rustling_phone = compute_track_metrics(generate_pocket_rustle_signal(duration_sec=3.0))

    assert clean_watch.speech_snr_db > 12.0
    assert clean_phone.speech_snr_db > 12.0
    assert rustling_phone.rustle_score >= 0.75 or rustling_phone.speech_snr_db < 6.0

    # Clean phone on table -> accepted (None)
    assert evaluate_phone_track(clean_watch, clean_phone, in_pocket=False) is None

    # Telemetry in_pocket=True -> discarded
    assert (
        evaluate_phone_track(clean_watch, clean_phone, in_pocket=True)
        == "telemetry_in_pocket"
    )

    # Muffled/rustling phone audio -> discarded even if telemetry in_pocket=False
    reason = evaluate_phone_track(clean_watch, rustling_phone, in_pocket=False)
    assert reason is not None


def test_mixer_duet_vs_pocket_end_to_end(tmp_path: Path) -> None:
    async def _run() -> None:
        mixer = AudioMixer(min_phone_snr_db=6.0, sync_max_lag_sec=5.0)

        # Case 1: Clean duet -> mix.m4a produced with selected_track="mix"
        duet_dir = tmp_path / "duet"
        duet_dir.mkdir()
        watch_wav = write_wav_file(
            duet_dir / "watch.wav",
            generate_speech_band_signal(duration_sec=2.5, delay_sec=0.0, snr_db=20.0, seed=10),
        )
        phone_wav = write_wav_file(
            duet_dir / "phone.wav",
            generate_speech_band_signal(duration_sec=2.5, delay_sec=0.140, snr_db=22.0, seed=11),
        )
        duet_res = await mixer.process_session(duet_dir, watch_wav, phone_wav, in_pocket=False)
        assert duet_res.selected_track == "mix"
        assert duet_res.phone_discarded_reason is None
        assert duet_res.sync_offset_ms is not None
        assert abs(duet_res.sync_offset_ms - 140.0) <= 10.0
        assert duet_res.mix_audio_path.exists()
        assert duet_res.mix_audio_path.stat().st_size > 1000

        # Case 2: Rustling phone -> watch selected, phone backup preserved untouched
        pocket_dir = tmp_path / "pocket"
        pocket_dir.mkdir()
        watch_wav_2 = write_wav_file(
            pocket_dir / "watch.wav",
            generate_speech_band_signal(duration_sec=2.5, delay_sec=0.0, snr_db=20.0, seed=12),
        )
        phone_rustle_wav = write_wav_file(
            pocket_dir / "phone.wav",
            generate_pocket_rustle_signal(duration_sec=2.5, seed=13),
        )
        pocket_res = await mixer.process_session(
            pocket_dir, watch_wav_2, phone_rustle_wav, in_pocket=False
        )
        assert pocket_res.selected_track == "watch"
        assert pocket_res.phone_discarded_reason is not None
        assert phone_rustle_wav.exists()
        assert pocket_res.mix_audio_path.exists()

    asyncio.run(_run())


def _encode_m4a(wav_path: Path, m4a_path: Path, sample_rate: int) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(wav_path),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            str(m4a_path),
        ],
        check=True,
    )
    return m4a_path


def test_mixer_real_m4a_mismatched_sample_rates_duet(tmp_path: Path) -> None:
    """Verify ffmpeg 7.1+ mixes 16kHz mono watch.m4a + 48kHz mono phone.m4a cleanly."""

    async def _run() -> None:
        mixer = AudioMixer(min_phone_snr_db=6.0, sync_max_lag_sec=5.0)

        # Positive offset: phone lags behind watch (adelay on watch)
        pos_dir = tmp_path / "m4a_pos"
        pos_dir.mkdir()
        w_wav = write_wav_file(
            pos_dir / "w_tmp.wav",
            generate_speech_band_signal(
                duration_sec=2.5, sample_rate=16000, delay_sec=0.0, seed=21
            ),
            sample_rate=16000,
        )
        p_wav = write_wav_file(
            pos_dir / "p_tmp.wav",
            generate_speech_band_signal(
                duration_sec=2.5, sample_rate=48000, delay_sec=0.160, seed=22
            ),
            sample_rate=48000,
        )
        watch_m4a = _encode_m4a(w_wav, pos_dir / "watch.m4a", 16000)
        phone_m4a = _encode_m4a(p_wav, pos_dir / "phone.m4a", 48000)

        res_pos = await mixer.process_session(pos_dir, watch_m4a, phone_m4a, in_pocket=False)
        assert res_pos.selected_track == "mix"
        assert res_pos.sync_offset_ms is not None and res_pos.sync_offset_ms > 50.0
        assert res_pos.mix_audio_path.exists()
        assert res_pos.mix_audio_path.stat().st_size > 1000

        # Negative offset: watch lags behind phone (adelay on phone)
        neg_dir = tmp_path / "m4a_neg"
        neg_dir.mkdir()
        w_wav_neg = write_wav_file(
            neg_dir / "w_tmp.wav",
            generate_speech_band_signal(
                duration_sec=2.5, sample_rate=16000, delay_sec=0.180, seed=23
            ),
            sample_rate=16000,
        )
        p_wav_neg = write_wav_file(
            neg_dir / "p_tmp.wav",
            generate_speech_band_signal(
                duration_sec=2.5, sample_rate=48000, delay_sec=0.0, seed=24
            ),
            sample_rate=48000,
        )
        watch_m4a_neg = _encode_m4a(w_wav_neg, neg_dir / "watch.m4a", 16000)
        phone_m4a_neg = _encode_m4a(p_wav_neg, neg_dir / "phone.m4a", 48000)

        res_neg = await mixer.process_session(
            neg_dir, watch_m4a_neg, phone_m4a_neg, in_pocket=False
        )
        assert res_neg.selected_track == "mix"
        assert res_neg.sync_offset_ms is not None and res_neg.sync_offset_ms < -50.0
        assert res_neg.mix_audio_path.exists()
        assert res_neg.mix_audio_path.stat().st_size > 1000

    asyncio.run(_run())


def test_coarse_and_fine_alignment_large_offset() -> None:
    sr = 16000
    watch_sig = generate_speech_band_signal(
        duration_sec=5.0, sample_rate=sr, delay_sec=0.0, seed=31
    )
    phone_sig = generate_speech_band_signal(
        duration_sec=5.0, sample_rate=sr, delay_sec=1.500, seed=32
    )
    offset_ms, peak_corr = estimate_sync_offset_ms(
        watch_sig, phone_sig, sample_rate=sr, max_lag_sec=10.0
    )
    assert peak_corr > 0.65
    assert abs(offset_ms - 1500.0) <= 5.0


def test_dominant_mic_switching_prevents_echo_and_doubling() -> None:
    sr = 16000
    n_half = int(1.5 * sr)
    t_half = np.arange(n_half, dtype=np.float64) / sr
    tone_a = 0.5 * np.sin(2.0 * np.pi * 650.0 * t_half)
    tone_b = 0.5 * np.sin(2.0 * np.pi * 920.0 * t_half)

    # First 1.5s: speaker near watch (phone hears weak delayed bleed).
    # Next 1.5s: speaker near phone (watch hears weak 12ms-delayed bleed).
    rng = np.random.default_rng(7)
    bleed_delay = int(0.012 * sr)
    watch_track = np.concatenate(
        [
            tone_a + rng.normal(0.0, 0.005, n_half),
            0.12 * np.roll(tone_b, bleed_delay) + rng.normal(0.0, 0.005, n_half),
        ]
    ).astype(np.float32)
    phone_track = np.concatenate(
        [
            0.12 * np.roll(tone_a, bleed_delay) + rng.normal(0.0, 0.005, n_half),
            tone_b + rng.normal(0.0, 0.005, n_half),
        ]
    ).astype(np.float32)

    mixed, choices = switch_dominant_mic_pcm(
        watch_track,
        phone_track,
        sync_offset_ms=0.0,
        sample_rate=sr,
        default_phone=False,
    )
    assert len(mixed) == len(watch_track)
    # First half dominated by watch (0), second half switches cleanly to phone (1)
    assert np.mean(choices[: len(choices) // 3] == 0) > 0.9
    assert np.mean(choices[-len(choices) // 3 :] == 1) > 0.9
    # Dominant-mic switching outputs strictly {0, 1} per frame (never simultaneous amix)
    assert set(np.unique(choices)).issubset({0, 1})


def test_level_matching_prevents_volume_drop_between_watch_and_phone() -> None:
    sr = 16000
    n_half = int(1.5 * sr)
    t_half = np.arange(n_half, dtype=np.float64) / sr
    # Watch is 16x louder than phone (0.80 vs 0.05), each dominant in its half
    watch_loud = np.concatenate(
        [
            0.80 * np.sin(2.0 * np.pi * 600.0 * t_half),
            np.zeros(n_half),
        ]
    ).astype(np.float32)
    phone_quiet = np.concatenate(
        [
            np.zeros(n_half),
            0.05 * np.sin(2.0 * np.pi * 750.0 * t_half),
        ]
    ).astype(np.float32)

    mixed, _ = switch_dominant_mic_pcm(
        watch_loud,
        phone_quiet,
        sync_offset_ms=0.0,
        sample_rate=sr,
        default_phone=False,
    )
    rms_first = float(np.sqrt(np.mean(mixed[: int(1.0 * sr)] ** 2)))
    rms_second = float(np.sqrt(np.mean(mixed[-int(1.0 * sr) :] ** 2)))
    # After level-matching, watch half and phone half are within 2x (no 16x drop!)
    assert 0.5 < (rms_first / max(rms_second, 1e-6)) < 2.0


def test_gcc_phat_resilient_to_20x_amplitude_burst_and_uncorrelated_noise() -> None:
    sr = 16000
    base_watch = generate_speech_band_signal(
        duration_sec=5.0, sample_rate=sr, delay_sec=0.0, seed=41
    )
    # Add a 20x close-up burst at 0.2s..0.4s ONLY on watch
    burst_watch = base_watch.copy()
    t_b = np.arange(int(0.2 * sr), dtype=np.float64) / sr
    burst_watch[int(0.2 * sr) : int(0.4 * sr)] = (
        0.95 * np.sin(2.0 * np.pi * 700.0 * t_b)
    ).astype(np.float32)

    # Phone lags watch by -255 ms (phone started earlier -> watch shifted right by +255 ms)
    phone_early = generate_speech_band_signal(
        duration_sec=5.0, sample_rate=sr, delay_sec=0.0, seed=41
    ) * 0.05
    watch_delayed = np.concatenate(
        [np.zeros(int(0.255 * sr), dtype=np.float32), burst_watch[:-int(0.255 * sr)]]
    )

    offset_ms, peak_z = estimate_sync_offset_ms(
        watch_delayed, phone_early, sample_rate=sr, max_lag_sec=10.0
    )
    assert peak_z >= 6.0
    assert abs(offset_ms - (-255.0)) <= 5.0

    # Uncorrelated random noise tracks -> safe 0.0 ms fallback
    rng = np.random.default_rng(123)
    noise_a = rng.normal(0.0, 0.05, size=int(3.0 * sr)).astype(np.float32)
    noise_b = rng.normal(0.0, 0.05, size=int(3.0 * sr)).astype(np.float32)
    uncorr_offset, uncorr_z = estimate_sync_offset_ms(noise_a, noise_b, sample_rate=sr)
    assert uncorr_z < 6.0
    assert uncorr_offset == 0.0


def test_watch_button_tap_rumble_does_not_steal_focus_from_phone() -> None:
    sr = 16000
    dur_sec = 3.0
    t = np.arange(int(dur_sec * sr), dtype=np.float64) / sr
    # Clean phone speech on desk
    phone_clean = (0.12 * np.sin(2.0 * np.pi * 700.0 * t)).astype(np.float32)
    # Watch has quiet speech + violent 60 Hz button-tap/arm-rubbing thump at 1.0s..2.0s
    watch_taps = (0.04 * np.sin(2.0 * np.pi * 700.0 * t)).astype(np.float32)
    tap_slice = (t >= 1.0) & (t <= 2.0)
    watch_taps[tap_slice] += (0.85 * np.sin(2.0 * np.pi * 60.0 * t[tap_slice])).astype(np.float32)

    _, choices = switch_dominant_mic_pcm(
        watch_taps,
        phone_clean,
        sync_offset_ms=0.0,
        sample_rate=sr,
        default_phone=True,
    )
    # Phone (1) must stay dominant across the entire clip despite watch button-tap rumble
    assert np.mean(choices == 1) == 1.0


def test_asr_sum_is_aligned_and_normalized() -> None:
    from app.audio.mixer import build_asr_sum_pcm

    sr = 16000
    base = generate_speech_band_signal(duration_sec=3.0, sample_rate=sr, delay_sec=0.0, seed=51)
    quiet = (0.05 * base).astype(np.float32)
    summed = build_asr_sum_pcm(base, quiet, sync_offset_ms=0.0, sample_rate=sr)
    assert len(summed) == len(base)
    assert 0.45 <= float(np.max(np.abs(summed))) <= 0.5001
    # Coherent sum of the aligned quiet copy must correlate with the loud track
    corr = float(np.corrcoef(summed, base)[0, 1])
    assert corr > 0.95
