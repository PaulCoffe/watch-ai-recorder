"""Tests for acoustic cross-correlation alignment and pocket-vs-clean SNR decisions."""

import asyncio
import subprocess
from pathlib import Path

from app.audio.mixer import (
    AudioMixer,
    compute_track_metrics,
    estimate_sync_offset_ms,
    evaluate_phone_track,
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
