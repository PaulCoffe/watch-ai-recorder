"""Acoustic cross-correlation sync, speech-band SNR heuristics, and ffmpeg mixing."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

SAMPLE_RATE_HZ = 16000


@dataclass(slots=True)
class TrackAudioMetrics:
    duration_sec: float
    speech_snr_db: float
    low_freq_rustle_ratio: float
    rustle_score: float
    clipping_ratio: float


@dataclass(slots=True)
class MixResult:
    selected_track: str
    mix_audio_path: Path
    duration_sec: float
    sync_offset_ms: float | None
    watch_snr_db: float | None
    phone_snr_db: float | None
    phone_discarded_reason: str | None


async def _run_ffmpeg(args: list[str]) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        "-v",
        "error",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        err_msg = stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {err_msg}")
    return stdout


async def decode_to_mono_16k(audio_path: Path) -> np.ndarray:
    """Decode any supported audio file to 16 kHz mono float32 PCM via ffmpeg."""
    raw = await _run_ffmpeg(
        [
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE_HZ),
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.float32).copy()


def _bandpass(samples: np.ndarray, low_hz: float, high_hz: float, sample_rate: int) -> np.ndarray:
    if len(samples) < 32:
        return samples.astype(np.float64, copy=False)
    nyq = 0.5 * sample_rate
    low = max(1.0, low_hz) / nyq
    high = min(nyq - 10.0, high_hz) / nyq
    if low >= high:
        return samples.astype(np.float64, copy=False)
    sos = signal.butter(4, [low, high], btype="bandpass", output="sos")
    return signal.sosfiltfilt(sos, samples.astype(np.float64, copy=False))


def _lowpass(samples: np.ndarray, cutoff_hz: float, sample_rate: int) -> np.ndarray:
    if len(samples) < 32:
        return samples.astype(np.float64, copy=False)
    nyq = 0.5 * sample_rate
    wn = min(cutoff_hz / nyq, 0.95)
    sos = signal.butter(4, wn, btype="lowpass", output="sos")
    return signal.sosfiltfilt(sos, samples.astype(np.float64, copy=False))


def compute_track_metrics(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
) -> TrackAudioMetrics:
    """Compute speech-band SNR (300-3400 Hz), pocket rustle score, and clipping ratio."""
    if len(samples) == 0:
        return TrackAudioMetrics(
            duration_sec=0.0,
            speech_snr_db=0.0,
            low_freq_rustle_ratio=0.0,
            rustle_score=0.0,
            clipping_ratio=0.0,
        )

    duration_sec = len(samples) / float(sample_rate)
    clipping_ratio = float(np.mean(np.abs(samples) >= 0.98))

    speech = _bandpass(samples, 300.0, 3400.0, sample_rate)
    low_band = _lowpass(samples, 250.0, sample_rate)

    frame_len = max(1, int(0.025 * sample_rate))  # 25 ms frames
    n_frames = len(speech) // frame_len
    if n_frames >= 4:
        trimmed = speech[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(trimmed * trimmed, axis=1))
        noise_floor = max(float(np.percentile(frame_rms, 15)), 1e-6)
        speech_active = max(float(np.percentile(frame_rms, 90)), noise_floor)
        if speech_active < 1e-4:
            speech_snr_db = 0.0
        else:
            speech_snr_db = float(20.0 * np.log10(speech_active / noise_floor))
    else:
        rms = float(np.sqrt(np.mean(speech * speech)))
        speech_snr_db = 0.0 if rms < 1e-4 else 12.0

    speech_rms = float(np.sqrt(np.mean(speech * speech)))
    low_rms = float(np.sqrt(np.mean(low_band * low_band)))
    low_freq_rustle_ratio = low_rms / (speech_rms + 1e-6)

    # Fabric rustle in a pocket exhibits heavy sub-250 Hz thumps relative to intelligible speech.
    if speech_snr_db < 12.0 and low_freq_rustle_ratio > 2.0:
        rustle_score = float(min(1.0, (low_freq_rustle_ratio - 2.0) / 3.0))
    else:
        rustle_score = 0.0

    return TrackAudioMetrics(
        duration_sec=round(duration_sec, 3),
        speech_snr_db=round(speech_snr_db, 2),
        low_freq_rustle_ratio=round(low_freq_rustle_ratio, 3),
        rustle_score=round(rustle_score, 3),
        clipping_ratio=round(clipping_ratio, 4),
    )


def estimate_sync_offset_ms(
    watch_samples: np.ndarray,
    phone_samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    max_lag_sec: float = 5.0,
    window_sec: float = 30.0,
) -> tuple[float, float]:
    """Estimate lag (in ms) of phone relative to watch using speech-band FFT cross-correlation.

    Positive offset means `phone` lags behind `watch` (watch started earlier, so delay watch
    by `offset_ms` to align). Negative offset means `phone` leads `watch`.
    Returns `(sync_offset_ms, normalized_peak_correlation)`.
    """
    max_samples = int(window_sec * sample_rate)
    w = _bandpass(watch_samples[:max_samples], 300.0, 3400.0, sample_rate)
    p = _bandpass(phone_samples[:max_samples], 300.0, 3400.0, sample_rate)

    if len(w) < 32 or len(p) < 32:
        return 0.0, 0.0

    w = w - np.mean(w)
    p = p - np.mean(p)
    w_norm = float(np.linalg.norm(w))
    p_norm = float(np.linalg.norm(p))
    if w_norm < 1e-6 or p_norm < 1e-6:
        return 0.0, 0.0

    w_unit = w / w_norm
    p_unit = p / p_norm

    corr = signal.correlate(p_unit, w_unit, mode="full", method="fft")
    lags = signal.correlation_lags(len(p_unit), len(w_unit), mode="full")

    max_lag_samples = int(max_lag_sec * sample_rate)
    mask = np.abs(lags) <= max_lag_samples
    if not np.any(mask):
        return 0.0, 0.0

    corr_window = corr[mask]
    lags_window = lags[mask]
    best_idx = int(np.argmax(corr_window))
    best_lag_samples = int(lags_window[best_idx])
    peak_corr = float(corr_window[best_idx])

    offset_ms = (best_lag_samples / float(sample_rate)) * 1000.0
    return round(offset_ms, 2), round(peak_corr, 4)


def evaluate_phone_track(
    watch_metrics: TrackAudioMetrics | None,
    phone_metrics: TrackAudioMetrics,
    in_pocket: bool,
    min_phone_snr_db: float = 6.0,
) -> str | None:
    """Return a discard reason if phone track is muffled/rustling/in-pocket, else None."""
    if in_pocket:
        return "telemetry_in_pocket"
    if phone_metrics.clipping_ratio > 0.05:
        return "phone_clipping"
    if phone_metrics.rustle_score >= 0.75:
        return "pocket_rustle_detected"
    if phone_metrics.speech_snr_db < min_phone_snr_db:
        return "low_phone_snr"
    if (
        watch_metrics is not None
        and phone_metrics.speech_snr_db < (watch_metrics.speech_snr_db - 6.0)
    ):
        return "phone_snr_worse_than_watch"
    return None


class AudioMixer:
    """Orchestrates decoding, quality evaluation, sync alignment, and loudnorm mixing."""

    def __init__(self, min_phone_snr_db: float = 6.0, sync_max_lag_sec: float = 5.0) -> None:
        self.min_phone_snr_db = min_phone_snr_db
        self.sync_max_lag_sec = sync_max_lag_sec

    async def process_session(
        self,
        session_dir: Path,
        watch_path: Path | None,
        phone_path: Path | None,
        in_pocket: bool,
    ) -> MixResult:
        """Analyze tracks, decide primary vs duet mix, and render normalized mix.m4a."""
        if watch_path is None and phone_path is None:
            raise ValueError("Cannot mix session without any audio files")

        watch_pcm = await decode_to_mono_16k(watch_path) if watch_path else None
        phone_pcm = await decode_to_mono_16k(phone_path) if phone_path else None

        watch_metrics = compute_track_metrics(watch_pcm) if watch_pcm is not None else None
        phone_metrics = compute_track_metrics(phone_pcm) if phone_pcm is not None else None

        mix_path = session_dir / "mix.m4a"
        sync_offset_ms: float | None = None
        discarded_reason: str | None = None

        if watch_path is not None and phone_path is not None:
            assert watch_pcm is not None and phone_pcm is not None
            assert watch_metrics is not None and phone_metrics is not None

            discarded_reason = evaluate_phone_track(
                watch_metrics=watch_metrics,
                phone_metrics=phone_metrics,
                in_pocket=in_pocket,
                min_phone_snr_db=self.min_phone_snr_db,
            )

            if discarded_reason is not None:
                # Keep phone.m4a archived as backup; normalize clean watch track into mix.m4a.
                await self._render_single(watch_path, mix_path, sample_rate=16000)
                return MixResult(
                    selected_track="watch",
                    mix_audio_path=mix_path,
                    duration_sec=watch_metrics.duration_sec,
                    sync_offset_ms=None,
                    watch_snr_db=watch_metrics.speech_snr_db,
                    phone_snr_db=phone_metrics.speech_snr_db,
                    phone_discarded_reason=discarded_reason,
                )

            sync_offset_ms, _ = estimate_sync_offset_ms(
                watch_pcm,
                phone_pcm,
                sample_rate=SAMPLE_RATE_HZ,
                max_lag_sec=self.sync_max_lag_sec,
            )
            await self._render_duet_mix(watch_path, phone_path, mix_path, sync_offset_ms)
            duration_sec = max(watch_metrics.duration_sec, phone_metrics.duration_sec)
            return MixResult(
                selected_track="mix",
                mix_audio_path=mix_path,
                duration_sec=duration_sec,
                sync_offset_ms=sync_offset_ms,
                watch_snr_db=watch_metrics.speech_snr_db,
                phone_snr_db=phone_metrics.speech_snr_db,
                phone_discarded_reason=None,
            )

        if watch_path is not None:
            assert watch_metrics is not None
            await self._render_single(watch_path, mix_path, sample_rate=16000)
            return MixResult(
                selected_track="watch",
                mix_audio_path=mix_path,
                duration_sec=watch_metrics.duration_sec,
                sync_offset_ms=None,
                watch_snr_db=watch_metrics.speech_snr_db,
                phone_snr_db=None,
                phone_discarded_reason=None,
            )

        assert phone_path is not None and phone_metrics is not None
        await self._render_single(phone_path, mix_path, sample_rate=48000)
        return MixResult(
            selected_track="phone",
            mix_audio_path=mix_path,
            duration_sec=phone_metrics.duration_sec,
            sync_offset_ms=None,
            watch_snr_db=None,
            phone_snr_db=phone_metrics.speech_snr_db,
            phone_discarded_reason="watch_missing",
        )

    async def _render_single(self, src_path: Path, dst_path: Path, sample_rate: int) -> None:
        norm_fmt = (
            f"aresample={sample_rate},"
            f"aformat=sample_rates={sample_rate}:channel_layouts=mono"
        )
        await _run_ffmpeg(
            [
                "-i",
                str(src_path),
                "-af",
                f"{norm_fmt},loudnorm=I=-16:TP=-1.5:LRA=11,{norm_fmt}",
                "-ac",
                "1",
                "-ar",
                str(sample_rate),
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                str(dst_path),
            ]
        )

    async def _render_duet_mix(
        self,
        watch_path: Path,
        phone_path: Path,
        dst_path: Path,
        sync_offset_ms: float,
    ) -> None:
        norm_fmt = "aresample=48000,aformat=sample_rates=48000:channel_layouts=mono"
        loudnorm = "loudnorm=I=-16:TP=-1.5:LRA=11"
        delay_ms = int(round(abs(sync_offset_ms)))
        if sync_offset_ms > 5.0 and delay_ms > 0:
            # Phone lagged behind watch: delay watch so events align.
            w_chain = f"[0:a]{norm_fmt},adelay={delay_ms}:all=1,{loudnorm},{norm_fmt}[w]"
            p_chain = f"[1:a]{norm_fmt},{loudnorm},{norm_fmt}[p]"
        elif sync_offset_ms < -5.0 and delay_ms > 0:
            # Watch lagged behind phone: delay phone so events align.
            w_chain = f"[0:a]{norm_fmt},{loudnorm},{norm_fmt}[w]"
            p_chain = f"[1:a]{norm_fmt},adelay={delay_ms}:all=1,{loudnorm},{norm_fmt}[p]"
        else:
            w_chain = f"[0:a]{norm_fmt},{loudnorm},{norm_fmt}[w]"
            p_chain = f"[1:a]{norm_fmt},{loudnorm},{norm_fmt}[p]"

        filter_complex = (
            f"{w_chain};{p_chain};"
            "[w][p]amix=inputs=2:duration=longest:dropout_transition=2:normalize=0,"
            "alimiter=limit=0.95[out]"
        )

        await _run_ffmpeg(
            [
                "-i",
                str(watch_path),
                "-i",
                str(phone_path),
                "-filter_complex",
                filter_complex,
                "-map",
                "[out]",
                "-ac",
                "1",
                "-ar",
                "48000",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(dst_path),
            ]
        )
