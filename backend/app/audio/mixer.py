"""Acoustic GCC-PHAT sync, speech-band SNR heuristics, and dominant-mic dynaudnorm mixing."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

SAMPLE_RATE_HZ = 16000
DYNAUDNORM_FILTER = "highpass=f=80,dynaudnorm=f=150:g=11:p=0.9:m=16:s=5"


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
    asr_audio_path: Path | None = None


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


def estimate_sync_offset_ms(
    watch_samples: np.ndarray,
    phone_samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    max_lag_sec: float = 4.0,
    window_sec: float = 60.0,
    min_peak_z: float = 6.0,
) -> tuple[float, float]:
    """Estimate lag (in ms) using pure GCC-PHAT on speech-band (150-4000 Hz) PCM.

    GCC-PHAT whitens the cross-power spectrum strictly inside the 150-4000 Hz
    passband with 1e-12 denominator so quiet speech bins contribute equally while
    stopband filter residuals cannot create a false lag=0 spike.
    """
    max_samples = int(window_sec * sample_rate)
    w = _bandpass(watch_samples[:max_samples], 150.0, 4000.0, sample_rate)
    p = _bandpass(phone_samples[:max_samples], 150.0, 4000.0, sample_rate)

    if len(w) < 32 or len(p) < 32:
        return 0.0, 0.0

    w = w - np.mean(w)
    p = p - np.mean(p)
    if float(np.linalg.norm(w)) < 1e-6 or float(np.linalg.norm(p)) < 1e-6:
        return 0.0, 0.0

    n_fft = 1 << (len(w) + len(p) - 1).bit_length()
    fft_w = np.fft.rfft(w, n=n_fft)
    fft_p = np.fft.rfft(p, n=n_fft)
    cross = fft_p * np.conj(fft_w)

    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sample_rate))
    band_mask = (freqs >= 150.0) & (freqs <= 4000.0)
    mag = np.abs(cross)
    if not np.any(band_mask) or float(np.max(mag[band_mask])) <= 0.0:
        return 0.0, 0.0
    cross_phat = np.zeros_like(cross)
    cross_phat[band_mask] = cross[band_mask] / (mag[band_mask] + 1e-12)
    cc = np.fft.irfft(cross_phat, n=n_fft)

    max_lag_samples = min(int(max_lag_sec * sample_rate), (n_fft // 2) - 1)
    if max_lag_samples < 1:
        return 0.0, 0.0

    cc_window = np.concatenate([cc[n_fft - max_lag_samples :], cc[: max_lag_samples + 1]])
    lags_window = np.arange(-max_lag_samples, max_lag_samples + 1)

    best_idx = int(np.argmax(cc_window))
    peak_val = float(cc_window[best_idx])
    peak_z = (peak_val - float(np.mean(cc_window))) / (float(np.std(cc_window)) + 1e-9)

    if peak_z < min_peak_z:
        return 0.0, round(peak_z, 4)

    best_lag_samples = int(lags_window[best_idx])
    offset_ms = (best_lag_samples / float(sample_rate)) * 1000.0
    return round(offset_ms, 2), round(peak_z, 4)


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


def _frame_noise_floor(speech_band: np.ndarray, frame_len: int) -> float:
    n_frames = len(speech_band) // frame_len
    if n_frames < 4:
        return 1e-4
    trimmed = speech_band[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1))
    return max(float(np.percentile(rms, 15)), 1e-4)


def _soft_clip(samples: np.ndarray, knee: float = 0.85, ceiling: float = 0.95) -> np.ndarray:
    """Softly limit peaks into [-ceiling, +ceiling] without distorting speech below knee."""
    abs_x = np.abs(samples)
    head = ceiling - knee
    return np.where(
        abs_x > knee,
        np.sign(samples) * (knee + head * np.tanh((abs_x - knee) / max(head, 1e-6))),
        samples,
    )


def _level_match_track(
    hp_samples: np.ndarray,
    frame_rms: np.ndarray,
    scores: np.ndarray,
    lo_rms: np.ndarray,
    target_rms: float = 0.06,
    max_gain: float = 12.0,
) -> np.ndarray:
    """Scale track so its p80 clean voiced RMS matches target_rms before crossfading."""
    clean_voiced = frame_rms[(scores > 2.0) & (lo_rms <= frame_rms * 1.8)]
    if len(clean_voiced) >= 2:
        ref_rms = float(np.percentile(clean_voiced, 80))
    else:
        voiced_rms = frame_rms[scores > 2.0]
        if len(voiced_rms) >= 2:
            ref_rms = float(np.percentile(voiced_rms, 80))
        elif len(frame_rms) > 0:
            ref_rms = float(np.percentile(frame_rms, 80))
        else:
            ref_rms = float(np.sqrt(np.mean(hp_samples * hp_samples))) if len(hp_samples) else 0.0
    gain = min(max_gain, target_rms / max(ref_rms, 1e-4))
    return _soft_clip(hp_samples * gain, knee=0.85, ceiling=0.95)


def switch_dominant_mic_pcm(
    watch_pcm: np.ndarray,
    phone_pcm: np.ndarray,
    sync_offset_ms: float,
    sample_rate: int = SAMPLE_RATE_HZ,
    default_phone: bool = True,
    watch_snr_db: float | None = None,
    phone_snr_db: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Combine aligned tracks by switching cleanly to ONLY ONE dominant mic at a time.

    Penalizes low-frequency button-tap/arm-rubbing rumble frames (`lo_rms > rms * 1.8`),
    favors `phone` by default when valid, attenuates violent watch tap frames before
    level-matching p80 clean voiced RMS to 0.06, and crossfades with 50 ms raised-cosine.
    """
    w_aln, p_aln = _align_tracks(watch_pcm, phone_pcm, sync_offset_ms, sample_rate)
    n_samples = len(w_aln)
    if n_samples == 0:
        return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int8)

    w_hp = _highpass(w_aln, 80.0, sample_rate)
    p_hp = _highpass(p_aln, 80.0, sample_rate)

    w_speech = _bandpass(w_hp, 300.0, 3400.0, sample_rate)
    p_speech = _bandpass(p_hp, 300.0, 3400.0, sample_rate)
    w_lo = _lowpass(w_aln, 220.0, sample_rate)
    p_lo = _lowpass(p_aln, 220.0, sample_rate)

    frame_len = int(0.040 * sample_rate)  # 40 ms
    w_noise = _frame_noise_floor(w_speech, frame_len)
    p_noise = _frame_noise_floor(p_speech, frame_len)

    n_frames = max(1, (n_samples + frame_len - 1) // frame_len)
    pad_len = n_frames * frame_len - n_samples

    def _frame_rms(arr: np.ndarray) -> np.ndarray:
        padded = np.pad(arr, (0, pad_len)) if pad_len else arr
        return np.sqrt(np.mean(padded.reshape(n_frames, frame_len) ** 2, axis=1))

    w_rms = _frame_rms(w_speech)
    p_rms = _frame_rms(p_speech)
    w_lo_rms = _frame_rms(w_lo)
    p_lo_rms = _frame_rms(p_lo)

    w_pen = np.where(w_lo_rms > w_rms * 1.8, w_rms / (w_lo_rms + 1e-6), 1.0)
    p_pen = np.where(p_lo_rms > p_rms * 1.8, p_rms / (p_lo_rms + 1e-6), 1.0)

    w_snr_weight = 1.0 + 0.03 * max(0.0, watch_snr_db or 0.0)
    p_snr_weight = 1.0 + 0.03 * max(0.0, phone_snr_db or 0.0)
    w_score = (w_rms / w_noise) * w_snr_weight * w_pen
    p_score = (p_rms / p_noise) * p_snr_weight * p_pen

    active = 1 if default_phone else 0
    if w_score[0] > 3.5 and p_score[0] < 1.2 and w_lo_rms[0] <= w_rms[0] * 1.8:
        active = 0
    elif p_score[0] > 2.0 and w_score[0] < 1.2 and p_lo_rms[0] <= p_rms[0] * 1.8:
        active = 1

    choices = np.empty(n_frames, dtype=np.int8)
    hold_count = 0
    watch_takeover_frames = 8  # ~320 ms
    phone_return_frames = 4  # ~160 ms
    symmetric_switch_frames = 8  # ~320 ms when default_phone=False

    for idx in range(n_frames):
        ws = float(w_score[idx])
        ps = float(p_score[idx])
        w_clean = float(w_lo_rms[idx]) <= float(w_rms[idx]) * 1.8
        if active == 1:
            if default_phone:
                want_switch = ws > ps * 2.0 and ws > 3.5 and w_clean
            else:
                want_switch = ws > ps * 1.5 and ws > 2.5 and w_clean
            needed = watch_takeover_frames
        elif default_phone:
            want_switch = (ps >= ws * 0.85 and ps > 1.5) or (
                float(w_lo_rms[idx]) > float(w_rms[idx]) * 2.0
            )
            needed = phone_return_frames
        else:
            want_switch = ps > ws * 1.5 and ps > 2.0
            needed = symmetric_switch_frames

        if want_switch:
            hold_count += 1
            if hold_count >= needed:
                active = 1 - active
                hold_count = 0
        else:
            hold_count = 0
        choices[idx] = active

    # Attenuate violent low-frequency tap frames on watch so they don't blind dynaudnorm
    tap_frames = (w_lo_rms > w_rms * 2.2) & (w_rms > 4.0 * w_noise)
    if np.any(tap_frames):
        tap_mask = np.ones(n_samples, dtype=np.float64)
        for idx in np.where(tap_frames)[0]:
            s = int(idx) * frame_len
            e = min(n_samples, s + frame_len)
            tap_mask[s:e] = 0.25
        w_hp = w_hp * tap_mask

    w_lvl = _level_match_track(w_hp, w_rms, w_score, w_lo_rms)
    p_lvl = _level_match_track(p_hp, p_rms, p_score, p_lo_rms)

    gain_phone = np.zeros(n_samples, dtype=np.float64)
    for idx, ch in enumerate(choices):
        s = idx * frame_len
        e = min(n_samples, s + frame_len)
        gain_phone[s:e] = float(ch)

    fade_samples = min(int(0.050 * sample_rate), n_samples)  # 50 ms raised-cosine crossfade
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
    mixed = _soft_clip(w_lvl * gain_watch + p_lvl * gain_phone, knee=0.85, ceiling=0.95)
    return mixed.astype(np.float32), choices


def build_asr_sum_pcm(
    watch_pcm: np.ndarray,
    phone_pcm: np.ndarray,
    sync_offset_ms: float,
    sample_rate: int = SAMPLE_RATE_HZ,
) -> np.ndarray:
    """Sum GCC-PHAT-aligned tracks after RMS normalization, for speech recognition only.

    Both mics hear the same voice at millisecond-level alignment, so coherent
    summation raises speech SNR for quiet arm's-length phrases that either mic
    alone would lose. The listening mix keeps single-mic switching (no echo).
    """
    w_aln, p_aln = _align_tracks(watch_pcm, phone_pcm, sync_offset_ms, sample_rate)

    def _norm(x: np.ndarray) -> np.ndarray:
        hp = _highpass(x, 80.0, sample_rate)
        rms = float(np.sqrt(np.mean(hp * hp))) if len(hp) else 0.0
        return hp / max(rms, 1e-6)

    summed = _norm(w_aln) + _norm(p_aln)
    peak = float(np.max(np.abs(summed))) if len(summed) else 0.0
    if peak > 0.0:
        summed = summed * (0.5 / peak)
    return summed.astype(np.float32)


class AudioMixer:
    """Orchestrates decoding, quality evaluation, GCC-PHAT sync, and dominant-mic mixing."""

    async def _encode_pcm_to_wav(self, pcm: np.ndarray, dst_path: Path) -> None:
        """Write the ASR-only signal as 16 kHz mono WAV with a single AGC pass."""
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
                "highpass=f=80,dynaudnorm=f=150:g=11:p=0.9:m=16:s=5",
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE_HZ),
                str(dst_path),
            ],
            stdin_bytes=pcm.astype(np.float32, copy=False).tobytes(),
        )

    def __init__(self, min_phone_snr_db: float = 6.0, sync_max_lag_sec: float = 4.0) -> None:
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
                await self._render_single(watch_path, mix_path)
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
            default_phone = not (
                watch_metrics.speech_snr_db > phone_metrics.speech_snr_db + 6.0
                and watch_metrics.low_freq_rustle_ratio <= phone_metrics.low_freq_rustle_ratio
            )
            mixed_pcm, _ = await asyncio.to_thread(
                switch_dominant_mic_pcm,
                watch_pcm,
                phone_pcm,
                sync_offset_ms,
                SAMPLE_RATE_HZ,
                default_phone,
                watch_metrics.speech_snr_db,
                phone_metrics.speech_snr_db,
            )
            await self._encode_pcm_to_m4a(mixed_pcm, mix_path)
            asr_pcm = await asyncio.to_thread(
                build_asr_sum_pcm, watch_pcm, phone_pcm, sync_offset_ms, SAMPLE_RATE_HZ
            )
            asr_path = session_dir / "asr.wav"
            await self._encode_pcm_to_wav(asr_pcm, asr_path)
            duration_sec = round(len(mixed_pcm) / float(SAMPLE_RATE_HZ), 3)
            return MixResult(
                selected_track="mix",
                mix_audio_path=mix_path,
                duration_sec=duration_sec,
                sync_offset_ms=sync_offset_ms,
                watch_snr_db=watch_metrics.speech_snr_db,
                phone_snr_db=phone_metrics.speech_snr_db,
                phone_discarded_reason=None,
                asr_audio_path=asr_path,
            )

        if watch_path is not None:
            assert watch_metrics is not None
            await self._render_single(watch_path, mix_path)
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
        await self._render_single(phone_path, mix_path)
        return MixResult(
            selected_track="phone",
            mix_audio_path=mix_path,
            duration_sec=phone_metrics.duration_sec,
            sync_offset_ms=None,
            watch_snr_db=None,
            phone_snr_db=phone_metrics.speech_snr_db,
            phone_discarded_reason="watch_missing",
        )

    async def _render_single(self, src_path: Path, dst_path: Path) -> None:
        await _run_ffmpeg(
            [
                "-i",
                str(src_path),
                "-af",
                DYNAUDNORM_FILTER,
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
                DYNAUDNORM_FILTER,
                "-ac",
                "1",
                "-ar",
                "48000",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(dst_path),
            ],
            stdin_bytes=raw_bytes,
        )
