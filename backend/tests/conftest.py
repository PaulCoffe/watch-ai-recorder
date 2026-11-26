"""Shared pytest fixtures and synthetic WAV generators."""

import io
import wave
from pathlib import Path

import numpy as np
import pytest


def generate_speech_band_signal(
    duration_sec: float = 3.0,
    sample_rate: int = 16000,
    delay_sec: float = 0.0,
    snr_db: float = 24.0,
    seed: int = 42,
) -> np.ndarray:
    """Create a deterministic speech-band (400-2400 Hz) chirp + burst signal with controlled SNR."""
    rng = np.random.default_rng(seed)
    n_samples = int(duration_sec * sample_rate)
    t = np.arange(n_samples, dtype=np.float64) / sample_rate

    # Modulated chirp inside speech band (400 Hz -> 2200 Hz) active between 0.5s and duration-0.4s
    t_shifted = t - delay_sec
    active = (t_shifted >= 0.5) & (t_shifted <= (duration_sec - 0.5))
    chirp = np.zeros(n_samples, dtype=np.float64)
    if np.any(active):
        tau = t_shifted[active] - 0.5
        chirp[active] = 0.5 * np.sin(2.0 * np.pi * (420.0 * tau + 450.0 * (tau**2)))
        # Add harmonic syllable-like envelope
        envelope = 0.5 + 0.5 * np.sin(2.0 * np.pi * 4.0 * tau)
        chirp[active] *= envelope

    signal_rms = float(np.sqrt(np.mean(chirp[active] ** 2))) if np.any(active) else 0.1
    noise_rms = signal_rms / (10.0 ** (snr_db / 20.0))
    noise = rng.normal(0.0, noise_rms, size=n_samples)
    combined = np.clip(chirp + noise, -0.95, 0.95)
    return combined.astype(np.float32)


def generate_pocket_rustle_signal(
    duration_sec: float = 3.0,
    sample_rate: int = 16000,
    seed: int = 99,
) -> np.ndarray:
    """Create a muffled pocket-friction signal dominated by sub-200 Hz thumps."""
    rng = np.random.default_rng(seed)
    n_samples = int(duration_sec * sample_rate)
    t = np.arange(n_samples, dtype=np.float64) / sample_rate

    # Heavy low-frequency fabric rub (40 Hz + 95 Hz) and broadband friction
    thump = 0.45 * np.sin(2.0 * np.pi * 45.0 * t) + 0.30 * np.sin(2.0 * np.pi * 110.0 * t)
    burst = 0.5 + 0.5 * np.sin(2.0 * np.pi * 2.5 * t)
    noise = rng.normal(0.0, 0.04, size=n_samples)
    combined = np.clip(thump * burst + noise, -0.95, 0.95)
    return combined.astype(np.float32)


def pcm_to_wav_bytes(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    """Encode float32 [-1, 1] mono samples into WAV bytes."""
    int16 = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16.tobytes())
    return buf.getvalue()


def write_wav_file(path: Path, samples: np.ndarray, sample_rate: int = 16000) -> Path:
    path.write_bytes(pcm_to_wav_bytes(samples, sample_rate=sample_rate))
    return path


@pytest.fixture
def sample_wav_bytes() -> bytes:
    sig = generate_speech_band_signal(duration_sec=1.5, sample_rate=16000, snr_db=22.0)
    return pcm_to_wav_bytes(sig, sample_rate=16000)
