"""Acoustic cross-correlation sync, speech-band SNR heuristics, and dominant-mic mixing."""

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


async def _run_ffmpeg(args: list[str], stdin_bytes: bytes | None = None) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        "-v",
        "error",
        *args,
        stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate(input=stdin_bytes)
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


def _highpass(samples: np.ndarray, cutoff_hz: float, sample_rate: int) -> np.ndarray:
    if len(samples) < 32:
        return samples.astype(np.float64, copy=False)
    nyq = 0.5 * sample_rate
    wn = min(max(1.0, cutoff_hz) / nyq, 0.95)
    sos = signal.butter(4, wn, btype="highpass", output="sos")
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


def _rms_envelope_100hz(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """Compute 100 Hz (10 ms hop) RMS speech-energy envelope for coarse sync."""
    hop = max(1, int(0.010 * sample_rate))
    win = max(hop, int(0.020 * sample_rate))
    if len(samples) < win:
        return np.zeros(0, dtype=np.float64)
    n_frames = 1 + (len(samples) - win) // hop
    idx = np.arange(win)[None, :] + np.arange(n_frames)[:, None] * hop
    return np.sqrt(np.mean(samples[idx] ** 2, axis=1))


def estimate_sync_offset_ms(
    watch_samples: np.ndarray,
    phone_samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    max_lag_sec: float = 10.0,
    window_sec: float = 45.0,
) -> tuple[float, float]:
    """Two-stage (coarse 100 Hz envelope + fine 16 kHz PCM) lag estimation in ms.

    Positive offset means `phone` lags behind `watch` (pad watch start to align).
    Negative offset means `phone` leads `watch` (pad phone start to align).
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

    # Stage 1: Coarse alignment via 100 Hz energy envelope across full +/-max_lag_sec
    max_lag_samples = int(max_lag_sec * sample_rate)
    coarse_center_samples: int | None = None
    env_w = _rms_envelope_100hz(w, sample_rate)
    env_p = _rms_envelope_100hz(p, sample_rate)
    if len(env_w) >= 20 and len(env_p) >= 20:
        ew = env_w - np.mean(env_w)
        ep = env_p - np.mean(env_p)
        ew_n = float(np.linalg.norm(ew))
        ep_n = float(np.linalg.norm(ep))
        if ew_n > 1e-6 and ep_n > 1e-6:
            env_corr = signal.correlate(ep / ep_n, ew / ew_n, mode="full", method="fft")
            env_lags = signal.correlation_lags(len(ep), len(ew), mode="full")
            max_env_lag = int(max_lag_sec * 100.0)
            env_mask = np.abs(env_lags) <= max_env_lag
            if np.any(env_mask):
                best_env_idx = int(np.argmax(env_corr[env_mask]))
                coarse_lag_frames = int(env_lags[env_mask][best_env_idx])
                coarse_center_samples = int(coarse_lag_frames * round(0.010 * sample_rate))

    # Stage 2: Fine 16 kHz waveform cross-correlation within +/-80 ms of coarse lag
    w_unit = w / w_norm
    p_unit = p / p_norm
    corr = signal.correlate(p_unit, w_unit, mode="full", method="fft")
    lags = signal.correlation_lags(len(p_unit), len(w_unit), mode="full")

    if coarse_center_samples is not None:
        fine_radius = int(0.080 * sample_rate)
        mask = (np.abs(lags) <= max_lag_samples) & (
            np.abs(lags - coarse_center_samples) <= fine_radius
        )
    else:
        mask = np.abs(lags) <= max_lag_samples

    if not np.any(mask):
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


def _align_tracks(
    watch_pcm: np.ndarray,
    phone_pcm: np.ndarray,
    sync_offset_ms: float,
    sample_rate: int = SAMPLE_RATE_HZ,
) -> tuple[np.ndarray, np.ndarray]:
    """Align watch and phone PCM arrays to the same timeline by zero-padding start/end."""
    delay_samples = int(round(abs(sync_offset_ms) * sample_rate / 1000.0))
    if sync_offset_ms > 5.0 and delay_samples > 0:
        w = np.concatenate([np.zeros(delay_samples, dtype=np.float64), watch_pcm])
        p = phone_pcm.astype(np.float64, copy=True)
    elif sync_offset_ms < -5.0 and delay_samples > 0:
        w = watch_pcm.astype(np.float64, copy=True)
        p = np.concatenate([np.zeros(delay_samples, dtype=np.float64), phone_pcm])
    else:
        w = watch_pcm.astype(np.float64, copy=True)
        p = phone_pcm.astype(np.float64, copy=True)

    max_len = max(len(w), len(p))
    if len(w) < max_len:
        w = np.pad(w, (0, max_len - len(w)))
    if len(p) < max_len:
        p = np.pad(p, (0, max_len - len(p)))
    return w, p


def _normalize_speech_level(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    target_dbfs: float = -18.0,
) -> tuple[np.ndarray, float]:
    """Apply 80 Hz highpass and normalize active speech RMS to target dBFS."""
    hp = _highpass(samples, 80.0, sample_rate)
    speech = _bandpass(hp, 300.0, 3400.0, sample_rate)
    frame_len = int(0.020 * sample_rate)
    n_frames = len(speech) // frame_len
    if n_frames >= 4:
        trimmed = speech[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(trimmed * trimmed, axis=1))
        noise_floor = max(float(np.percentile(frame_rms, 15)), 1e-5)
        speech_rms = max(float(np.percentile(frame_rms, 90)), noise_floor)
    else:
        noise_floor = 1e-5
        speech_rms = max(float(np.sqrt(np.mean(speech * speech))), 1e-5)

    target_rms = 10.0 ** (target_dbfs / 20.0)
    gain = min(12.0, target_rms / max(speech_rms, 1e-4))
    normalized = np.clip(hp * gain, -0.98, 0.98)
    return normalized, noise_floor * gain


def switch_dominant_mic_pcm(
    watch_pcm: np.ndarray,
    phone_pcm: np.ndarray,
    sync_offset_ms: float,
    sample_rate: int = SAMPLE_RATE_HZ,
    default_phone: bool = True,
) -> tuple[np.ndarray, np.ndarray]:
    """Combine two aligned tracks by switching cleanly to only ONE dominant mic at a time.

    Uses 20 ms frames, ~240 ms hysteresis (80 ms fast-switch when active mic is silent),
    and 40 ms raised-cosine crossfades so echo and comb-filtering doubling cannot occur.
    Returns `(mixed_pcm_float32, active_track_per_frame)` where `0=watch`, `1=phone`.
    """
    w_aln, p_aln = _align_tracks(watch_pcm, phone_pcm, sync_offset_ms, sample_rate)
    n_samples = len(w_aln)
    if n_samples == 0:
        return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int8)

    w_norm, w_noise = _normalize_speech_level(w_aln, sample_rate)
    p_norm, p_noise = _normalize_speech_level(p_aln, sample_rate)

    w_speech = _bandpass(w_norm, 300.0, 3400.0, sample_rate)
    p_speech = _bandpass(p_norm, 300.0, 3400.0, sample_rate)

    frame_len = int(0.020 * sample_rate)  # 20 ms
    n_frames = max(1, (n_samples + frame_len - 1) // frame_len)
    pad_len = n_frames * frame_len - n_samples
    w_pad = np.pad(w_speech, (0, pad_len)) if pad_len else w_speech
    p_pad = np.pad(p_speech, (0, pad_len)) if pad_len else p_speech

    w_rms = np.sqrt(np.mean(w_pad.reshape(n_frames, frame_len) ** 2, axis=1))
    p_rms = np.sqrt(np.mean(p_pad.reshape(n_frames, frame_len) ** 2, axis=1))

    w_excess = w_rms / max(w_noise, 1e-5)
    p_excess = p_rms / max(p_noise, 1e-5)

    active = 1 if default_phone else 0
    # If one track starts with speech while the other is zero-padded silence, pick the live one
    if w_excess[0] > 2.5 and p_excess[0] < 1.2:
        active = 0
    elif p_excess[0] > 2.5 and w_excess[0] < 1.2:
        active = 1

    choices = np.empty(n_frames, dtype=np.int8)
    hold_count = 0
    hysteresis_frames = 12  # ~240 ms
    fast_switch_frames = 4  # ~80 ms when current mic is near silence

    for idx in range(n_frames):
        cur_ex = p_excess[idx] if active == 1 else w_excess[idx]
        oth_ex = w_excess[idx] if active == 1 else p_excess[idx]

        if oth_ex > cur_ex * 1.35 and oth_ex > 1.8:
            hold_count += 1
            needed = fast_switch_frames if cur_ex < 1.4 else hysteresis_frames
            if hold_count >= needed:
                active = 1 - active
                hold_count = 0
        else:
            hold_count = 0
        choices[idx] = active

    # Build sample-level gain masks with 40 ms raised-cosine crossfades only at transitions
    gain_phone = np.zeros(n_samples, dtype=np.float64)
    for idx, ch in enumerate(choices):
        s = idx * frame_len
        e = min(n_samples, s + frame_len)
        gain_phone[s:e] = float(ch)

    fade_samples = min(int(0.040 * sample_rate), n_samples)
    if fade_samples >= 4:
        transitions = np.where(np.diff(choices) != 0)[0]
        for tr_idx in transitions:
            center = (int(tr_idx) + 1) * frame_len
            start = max(0, center - fade_samples // 2)
            end = min(n_samples, start + fade_samples)
            span = end - start
            if span >= 2:
                target_val = float(choices[tr_idx + 1])
                start_val = float(choices[tr_idx])
                ramp = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, span)))
                gain_phone[start:end] = start_val + (target_val - start_val) * ramp

    gain_watch = 1.0 - gain_phone
    mixed = np.clip(w_norm * gain_watch + p_norm * gain_phone, -0.98, 0.98)
    return mixed.astype(np.float32), choices


class AudioMixer:
    """Orchestrates decoding, quality evaluation, sync alignment, and dominant-mic mixing."""

    def __init__(self, min_phone_snr_db: float = 6.0, sync_max_lag_sec: float = 10.0) -> None:
        self.min_phone_snr_db = min_phone_snr_db
        self.sync_max_lag_sec = sync_max_lag_sec

    async def process_session(
        self,
        session_dir: Path,
        watch_path: Path | None,
        phone_path: Path | None,
        in_pocket: bool,
    ) -> MixResult:
        """Analyze tracks, decide primary vs dominant-mic mix, and render mix.m4a."""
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
            default_phone = phone_metrics.speech_snr_db >= watch_metrics.speech_snr_db
            mixed_pcm, _ = await asyncio.to_thread(
                switch_dominant_mic_pcm,
                watch_pcm,
                phone_pcm,
                sync_offset_ms,
                SAMPLE_RATE_HZ,
                default_phone,
            )
            await self._encode_pcm_to_m4a(mixed_pcm, mix_path)
            duration_sec = round(len(mixed_pcm) / float(SAMPLE_RATE_HZ), 3)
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
                f"{norm_fmt},highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11,{norm_fmt}",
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

    async def _encode_pcm_to_m4a(self, pcm: np.ndarray, dst_path: Path) -> None:
        raw_bytes = pcm.astype(np.float32, copy=False).tobytes()
        await _run_ffmpeg(
            [
                "-f",
                "f32le",
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE_HZ),
                "-i",
                "pipe:0",
                "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-ac",
                "1",
                "-ar",
                "48000",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                str(dst_path),
            ],
            stdin_bytes=raw_bytes,
        )
