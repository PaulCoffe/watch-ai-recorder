"""Multi-speaker diarization (pyannote, zero-torch acoustic fallback, mock) and alignment."""

import asyncio
import importlib.util
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.fft import dct
from scipy.spatial.distance import pdist

from app.audio.mixer import SAMPLE_RATE_HZ, decode_to_mono_16k
from app.config import Settings
from app.db.schemas import SpeakerInfo, TranscriptUtterance
from app.pipeline.transcriber import WordTiming

logger = logging.getLogger(__name__)

WESPEAKER_REPO_ID = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
WESPEAKER_MODEL_FILE = "voxceleb_resnet34_LM.onnx"


@dataclass(slots=True)
class SpeakerTurn:
    speaker_id: str
    start_sec: float
    end_sec: float


@dataclass(slots=True)
class DiarizationResult:
    turns: list[SpeakerTurn]
    speakers: list[str]
    backend_used: str


class BaseDiarizer(ABC):
    """Abstract interface for multi-speaker diarization backends."""

    @abstractmethod
    async def diarize(
        self,
        audio_path: Path,
        words: list[WordTiming] | None = None,
    ) -> DiarizationResult:
        """Return chronological speaker turns (including overlapping turns)."""


class MockDiarizer(BaseDiarizer):
    """Deterministic multi-speaker diarizer with overlapping interruption for tests."""

    def __init__(self, turns: list[SpeakerTurn] | None = None) -> None:
        self._turns = turns

    async def diarize(
        self,
        audio_path: Path,
        words: list[WordTiming] | None = None,
    ) -> DiarizationResult:
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        turns = self._turns or [
            SpeakerTurn("SPEAKER_00", 0.0, 2.75),
            SpeakerTurn("SPEAKER_01", 2.40, 5.20),
            SpeakerTurn("SPEAKER_00", 5.25, 8.00),
        ]
        speakers = list(dict.fromkeys(t.speaker_id for t in turns))
        return DiarizationResult(turns=turns, speakers=speakers, backend_used="mock")


class PyannoteDiarizer(BaseDiarizer):
    """pyannote/speaker-diarization-3.1 backend with lazy pipeline loading."""

    def __init__(
        self,
        model_id: str = "pyannote/speaker-diarization-3.1",
        hf_token: str = "",
        min_speakers: int | None = None,
        max_speakers: int | None = None,
    ) -> None:
        self.model_id = model_id
        self.hf_token = hf_token.strip()
        self.min_speakers = min_speakers
        self.max_speakers = max_speakers
        self._pipeline: Any = None
        self._lock = asyncio.Lock()

    def _load_pipeline_sync(self) -> Any:
        if not self.hf_token:
            raise ValueError("HF_TOKEN is required when DIARIZATION_BACKEND=pyannote")
        from pyannote.audio import Pipeline

        try:
            return Pipeline.from_pretrained(self.model_id, token=self.hf_token)
        except TypeError:
            return Pipeline.from_pretrained(self.model_id, use_auth_token=self.hf_token)

    def _run_pipeline_sync(self, pipeline: Any, audio_path: Path) -> DiarizationResult:
        kwargs: dict[str, Any] = {}
        if self.min_speakers is not None:
            kwargs["min_speakers"] = self.min_speakers
        if self.max_speakers is not None:
            kwargs["max_speakers"] = self.max_speakers

        output = pipeline(str(audio_path), **kwargs)
        annotation = getattr(output, "speaker_diarization", output)

        raw_turns: list[SpeakerTurn] = []
        canonical_map: dict[str, str] = {}
        for turn, _, raw_label in annotation.itertracks(yield_label=True):
            label_str = str(raw_label)
            if label_str not in canonical_map:
                canonical_map[label_str] = f"SPEAKER_{len(canonical_map):02d}"
            raw_turns.append(
                SpeakerTurn(
                    speaker_id=canonical_map[label_str],
                    start_sec=round(max(0.0, float(turn.start)), 3),
                    end_sec=round(max(float(turn.start), float(turn.end)), 3),
                )
            )

        raw_turns.sort(key=lambda t: (t.start_sec, t.end_sec))
        speakers = list(dict.fromkeys(t.speaker_id for t in raw_turns))
        return DiarizationResult(turns=raw_turns, speakers=speakers, backend_used="pyannote")

    async def diarize(
        self,
        audio_path: Path,
        words: list[WordTiming] | None = None,
    ) -> DiarizationResult:
        async with self._lock:
            if self._pipeline is None:
                self._pipeline = await asyncio.to_thread(self._load_pipeline_sync)
        return await asyncio.to_thread(self._run_pipeline_sync, self._pipeline, audio_path)


def _hz_to_mel(hz: np.ndarray) -> np.ndarray:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _build_mel_filterbank(
    sample_rate: int = SAMPLE_RATE_HZ,
    n_fft: int = 512,
    n_mels: int = 24,
    f_min: float = 80.0,
    f_max: float = 7600.0,
) -> np.ndarray:
    mel_lo = _hz_to_mel(np.array([f_min]))[0]
    mel_hi = _hz_to_mel(np.array([f_max]))[0]
    mel_points = np.linspace(mel_lo, mel_hi, n_mels + 2)
    hz_points = _mel_to_hz(mel_points)
    bins = np.floor((n_fft + 1) * hz_points / sample_rate).astype(int)
    fbank = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float64)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            for k in range(left, center):
                fbank[m - 1, k] = (k - left) / (center - left)
        if right > center:
            for k in range(center, right):
                fbank[m - 1, k] = (right - k) / (right - center)
    return fbank


_MEL_FBANK = _build_mel_filterbank()


def _extract_segment_embedding(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
) -> np.ndarray:
    """Compute a mic-tilt-tolerant 15-D MFCC speaker embedding (c1..c15, c1 attenuated)."""
    frame_len = int(0.025 * sample_rate)
    hop_len = int(0.010 * sample_rate)
    if len(samples) < frame_len:
        padded = np.zeros(frame_len, dtype=np.float64)
        padded[: len(samples)] = samples
        frames = padded[None, :]
    else:
        n_frames = 1 + (len(samples) - frame_len) // hop_len
        idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop_len
        frames = samples[idx].astype(np.float64)

    window = np.hanning(frame_len)[None, :]
    spec = np.abs(np.fft.rfft(frames * window, n=512, axis=1)) ** 2
    mel_energies = np.maximum(spec @ _MEL_FBANK.T, 1e-10)
    log_mel = np.log(mel_energies)
    mfccs = dct(log_mel, type=2, axis=1, norm="ortho")[:, 1:16]  # skip c0 loudness
    # Attenuate c1 (overall spectral tilt) so watch-vs-phone mic EQ shifts don't split 1 speaker
    mfccs[:, 0] *= 0.30

    # Keep only active voiced frames so silence does not dilute vocal timbre.
    frame_rms = np.sqrt(np.mean(frames**2, axis=1))
    active_mask = frame_rms >= max(float(np.percentile(frame_rms, 30)), 1e-5)
    feats = mfccs
    if np.any(active_mask):
        feats = feats[active_mask]

    emb = np.mean(feats, axis=0)
    norm = float(np.linalg.norm(emb))
    return emb / norm if norm > 1e-8 else emb


def diarize_pcm_acoustic(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    min_speakers: int | None = None,
    max_speakers: int | None = None,
    distance_threshold: float = 0.28,
) -> DiarizationResult:
    """Zero-torch VAD + MFCC embedding + hierarchical cosine clustering diarizer."""
    if len(samples) < int(0.2 * sample_rate):
        return DiarizationResult(turns=[], speakers=[], backend_used="acoustic")

    frame_len = int(0.025 * sample_rate)
    hop_len = int(0.010 * sample_rate)
    n_frames = max(1, 1 + (len(samples) - frame_len) // hop_len)
    idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop_len
    frames = samples[idx]
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))

    noise_floor = float(np.percentile(rms, 5))
    peak_rms = float(np.percentile(rms, 95))
    if peak_rms < 1e-4:
        return DiarizationResult(turns=[], speakers=[], backend_used="acoustic")

    vad_thresh = min(max(noise_floor * 2.2, peak_rms * 0.14, 0.004), peak_rms * 0.35)
    voiced = rms >= vad_thresh

    # Smooth short <= 150 ms micro-pauses inside speech turns
    hangover = int(0.15 / 0.010)
    smoothed = voiced.copy()
    gap = 0
    in_speech = False
    for i, val in enumerate(voiced):
        if val:
            if in_speech and 0 < gap <= hangover:
                smoothed[i - gap : i] = True
            in_speech = True
            gap = 0
        elif in_speech:
            gap += 1

    # Extract contiguous voiced intervals >= 0.25s; chunk very long intervals into ~2.0s windows
    raw_spans: list[tuple[int, int]] = []
    start_idx: int | None = None
    for i, val in enumerate(smoothed):
        if val and start_idx is None:
            start_idx = i
        elif not val and start_idx is not None:
            if (i - start_idx) * hop_len >= int(0.25 * sample_rate):
                raw_spans.append((start_idx * hop_len, min(len(samples), i * hop_len + frame_len)))
            start_idx = None
    if start_idx is not None:
        if (len(smoothed) - start_idx) * hop_len >= int(0.25 * sample_rate):
            raw_spans.append((start_idx * hop_len, len(samples)))

    if not raw_spans:
        return DiarizationResult(turns=[], speakers=[], backend_used="acoustic")

    chunk_samples = int(3.5 * sample_rate)
    segments: list[tuple[int, int]] = []
    for s_idx, e_idx in raw_spans:
        if (e_idx - s_idx) <= int(4.5 * sample_rate):
            segments.append((s_idx, e_idx))
        else:
            pos = s_idx
            while pos < e_idx:
                end = min(e_idx, pos + chunk_samples)
                if (e_idx - end) < int(0.6 * sample_rate):
                    end = e_idx
                segments.append((pos, end))
                pos = end

    if len(segments) == 1:
        s0, e0 = segments[0]
        turn = SpeakerTurn("SPEAKER_00", round(s0 / sample_rate, 3), round(e0 / sample_rate, 3))
        return DiarizationResult(turns=[turn], speakers=["SPEAKER_00"], backend_used="acoustic")

    embeddings = np.vstack(
        [_extract_segment_embedding(samples[s:e], sample_rate) for s, e in segments]
    )
    dists = pdist(embeddings, metric="cosine")
    dists = np.nan_to_num(dists, nan=0.0, posinf=1.0, neginf=0.0)
    z_mat = linkage(dists, method="average")

    if max_speakers is not None and max_speakers >= 1:
        n_clust = min(max_speakers, len(segments))
        labels = fcluster(z_mat, t=n_clust, criterion="maxclust")
    else:
        labels = fcluster(z_mat, t=distance_threshold, criterion="distance")

    if min_speakers is not None and len(set(labels)) < min(min_speakers, len(segments)):
        labels = fcluster(z_mat, t=min(min_speakers, len(segments)), criterion="maxclust")

    # Canonicalize speaker labels in chronological order and merge adjacent same-speaker segments
    canonical: dict[int, str] = {}
    turns: list[SpeakerTurn] = []
    for (s_idx, e_idx), raw_lbl in zip(segments, labels, strict=True):
        lbl_int = int(raw_lbl)
        if lbl_int not in canonical:
            canonical[lbl_int] = f"SPEAKER_{len(canonical):02d}"
        sid = canonical[lbl_int]
        start_s = round(s_idx / sample_rate, 3)
        end_s = round(e_idx / sample_rate, 3)
        if turns and turns[-1].speaker_id == sid and (start_s - turns[-1].end_sec) <= 0.35:
            turns[-1].end_sec = max(turns[-1].end_sec, end_s)
        else:
            turns.append(SpeakerTurn(speaker_id=sid, start_sec=start_s, end_sec=end_s))

    speakers = list(dict.fromkeys(t.speaker_id for t in turns))
    return DiarizationResult(turns=turns, speakers=speakers, backend_used="acoustic")


class AcousticDiarizer(BaseDiarizer):
    """Lightweight zero-torch speaker diarizer using VAD + MFCC + scipy clustering."""

    def __init__(
        self,
        min_speakers: int | None = None,
        max_speakers: int | None = None,
    ) -> None:
        self.min_speakers = min_speakers
        self.max_speakers = max_speakers

    async def diarize(
        self,
        audio_path: Path,
        words: list[WordTiming] | None = None,
    ) -> DiarizationResult:
        pcm = await decode_to_mono_16k(audio_path)
        return await asyncio.to_thread(
            diarize_pcm_acoustic,
            pcm,
            SAMPLE_RATE_HZ,
            self.min_speakers,
            self.max_speakers,
        )


def _kaldi_hz_to_mel(hz: np.ndarray) -> np.ndarray:
    return 1127.0 * np.log(1.0 + hz / 700.0)


def _kaldi_mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (np.exp(mel / 1127.0) - 1.0)


def _build_kaldi_mel_filterbank(
    sample_rate: int = SAMPLE_RATE_HZ,
    n_fft: int = 512,
    n_mels: int = 80,
    f_min: float = 20.0,
    f_max: float = 7600.0,
) -> np.ndarray:
    mel_lo = _kaldi_hz_to_mel(np.array([f_min]))[0]
    mel_hi = _kaldi_hz_to_mel(np.array([f_max]))[0]
    mel_points = np.linspace(mel_lo, mel_hi, n_mels + 2)
    hz_points = _kaldi_mel_to_hz(mel_points)
    bins = np.floor(n_fft * hz_points / sample_rate).astype(int)
    fbank = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float64)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            for k in range(left, center):
                fbank[m - 1, k] = (k - left) / (center - left)
        if right > center:
            for k in range(center, right):
                fbank[m - 1, k] = (right - k) / (right - center)
    return fbank


_KALDI_MEL_FBANK = _build_kaldi_mel_filterbank()
_HAMMING_400 = np.hamming(400)[None, :]


def compute_kaldi_fbank(
    samples_16k: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    voiced_only: bool = False,
) -> np.ndarray:
    """Compute Kaldi-compatible 80-bin log-mel fbank with strictly per-window CMN."""
    sig = samples_16k.astype(np.float64) * 32768.0
    if len(sig) == 0:
        return np.zeros((1, 80), dtype=np.float32)

    pre = np.empty_like(sig)
    pre[0] = sig[0] * 0.03
    pre[1:] = sig[1:] - 0.97 * sig[:-1]

    frame_len = int(0.025 * sample_rate)  # 400
    hop_len = int(0.010 * sample_rate)  # 160
    if len(pre) < frame_len:
        padded = np.zeros(frame_len, dtype=np.float64)
        padded[: len(pre)] = pre
        frames = padded[None, :]
    else:
        n_frames = 1 + (len(pre) - frame_len) // hop_len
        idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop_len
        frames = pre[idx]

    if voiced_only and len(frames) >= 30:
        raw_frames = frames / 32768.0
        frame_rms = np.sqrt(np.mean(raw_frames**2, axis=1))
        peak_win_rms = float(np.max(frame_rms))
        voiced_mask = frame_rms >= max(0.002, 0.20 * peak_win_rms)
        if int(np.sum(voiced_mask)) >= 30:
            frames = frames[voiced_mask]

    frames = frames - np.mean(frames, axis=1, keepdims=True)
    window = _HAMMING_400 if frame_len == 400 else np.hamming(frame_len)[None, :]
    spec = np.abs(np.fft.rfft(frames * window, n=512, axis=1)) ** 2
    mel_energies = np.maximum(spec @ _KALDI_MEL_FBANK.T, 1e-10)
    log_mel = np.log(mel_energies)
    feats = log_mel - np.mean(log_mel, axis=0, keepdims=True)
    return feats.astype(np.float32)


def extract_word_guided_windows(
    words: list[WordTiming],
    total_samples: int,
    sample_rate: int = SAMPLE_RATE_HZ,
    gap_merge_sec: float = 0.8,
    window_sec: float = 2.6,
    hop_sec: float = 1.0,
    min_short_sec: float = 2.0,
) -> list[tuple[int, int]]:
    """Build 2.6s/1.0s windows strictly inside merged Whisper word spans."""
    if not words or total_samples <= 0:
        return []

    total_sec = total_samples / float(sample_rate)
    spans: list[list[float]] = []
    for w in sorted(words, key=lambda x: x.start_sec):
        w_s = max(0.0, float(w.start_sec))
        w_e = min(total_sec, max(w_s + 0.05, float(w.end_sec)))
        if spans and (w_s - spans[-1][1]) < gap_merge_sec:
            spans[-1][1] = max(spans[-1][1], w_e)
        else:
            spans.append([w_s, w_e])

    windows: list[tuple[int, int]] = []
    for s_sec, e_sec in spans:
        dur = e_sec - s_sec
        if dur < window_sec:
            if dur < min_short_sec:
                mid = 0.5 * (s_sec + e_sec)
                s_pad = max(0.0, mid - 0.5 * min_short_sec)
                e_pad = min(total_sec, s_pad + min_short_sec)
                s_pad = max(0.0, e_pad - min_short_sec)
            else:
                s_pad, e_pad = s_sec, e_sec
            s_idx = int(round(s_pad * sample_rate))
            e_idx = min(total_samples, int(round(e_pad * sample_rate)))
            if e_idx > s_idx:
                windows.append((s_idx, e_idx))
        else:
            pos = s_sec
            last_end = s_sec
            while pos + window_sec <= e_sec + 1e-6:
                s_idx = int(round(pos * sample_rate))
                e_idx = min(total_samples, int(round((pos + window_sec) * sample_rate)))
                windows.append((s_idx, e_idx))
                last_end = pos + window_sec
                pos += hop_sec
            if (e_sec - last_end) >= 0.4:
                s_idx = int(round(max(s_sec, e_sec - window_sec) * sample_rate))
                e_idx = min(total_samples, int(round(e_sec * sample_rate)))
                if e_idx > s_idx:
                    windows.append((s_idx, e_idx))

    return windows


def extract_voiced_sliding_windows(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE_HZ,
    window_sec: float = 1.5,
    hop_sec: float = 0.5,
) -> list[tuple[int, int]]:
    """Return `(start_sample, end_sample)` for voiced 1.5s windows stepped by 0.5s."""
    frame_len = int(0.025 * sample_rate)
    hop_len = int(0.010 * sample_rate)
    if len(samples) < frame_len:
        return []

    n_frames = 1 + (len(samples) - frame_len) // hop_len
    idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop_len
    rms = np.sqrt(np.mean(samples[idx].astype(np.float64) ** 2, axis=1))
    noise_floor = float(np.percentile(rms, 5))
    peak_rms = float(np.percentile(rms, 95))
    if peak_rms < 1e-4:
        return []

    vad_thresh = min(max(noise_floor * 2.2, peak_rms * 0.14, 0.004), peak_rms * 0.35)
    voiced = rms >= vad_thresh

    win_samples = int(window_sec * sample_rate)
    hop_samples = int(hop_sec * sample_rate)
    if len(samples) <= win_samples:
        return [(0, len(samples))] if float(np.mean(voiced)) >= 0.15 else []

    windows: list[tuple[int, int]] = []
    pos = 0
    while pos + win_samples <= len(samples):
        f_start = pos // hop_len
        f_end = min(len(voiced), (pos + win_samples) // hop_len)
        v_slice = voiced[f_start:f_end]
        if len(v_slice) > 0 and (float(np.mean(v_slice)) >= 0.30 or int(np.sum(v_slice)) >= 20):
            windows.append((pos, pos + win_samples))
        pos += hop_samples

    tail_start = len(samples) - win_samples
    if windows and (len(samples) - windows[-1][1]) >= int(0.4 * sample_rate) and tail_start > 0:
        f_start = tail_start // hop_len
        v_slice = voiced[f_start:]
        if len(v_slice) > 0 and float(np.mean(v_slice)) >= 0.30:
            windows.append((tail_start, len(samples)))

    return windows


def _merge_tiny_outlier_clusters(
    windows_sec: list[tuple[float, float]],
    embeddings: np.ndarray,
    labels: np.ndarray,
    min_cluster_sec: float = 2.2,
    max_merge_cosine_dist: float = 0.78,
) -> np.ndarray:
    """Merge tiny (< 2.2s) outlier clusters into nearest cluster when cosine dist < 0.78."""
    merged = labels.copy()
    unique_lbls = sorted(set(int(lbl) for lbl in merged))
    if len(unique_lbls) <= 1:
        return merged

    durations: dict[int, float] = {lbl: 0.0 for lbl in unique_lbls}
    centroids: dict[int, np.ndarray] = {}
    for lbl in unique_lbls:
        idxs = [i for i, x in enumerate(merged) if int(x) == lbl]
        durations[lbl] = sum(max(0.0, windows_sec[i][1] - windows_sec[i][0]) for i in idxs)
        c = np.mean(embeddings[idxs], axis=0)
        norm = float(np.linalg.norm(c))
        centroids[lbl] = c / norm if norm > 1e-8 else c

    large_lbls = [lbl for lbl, dur in durations.items() if dur >= min_cluster_sec]
    if not large_lbls:
        dominant = max(durations.items(), key=lambda kv: kv[1])[0]
        large_lbls = [dominant]

    for lbl in unique_lbls:
        if lbl in large_lbls:
            continue
        best_target: int | None = None
        best_dist = max_merge_cosine_dist
        for cand in large_lbls:
            cos_dist = 1.0 - float(np.dot(centroids[lbl], centroids[cand]))
            if cos_dist < best_dist:
                best_dist = cos_dist
                best_target = cand
        if best_target is not None:
            merged[merged == lbl] = best_target

    return merged


def cluster_speaker_windows(
    windows_sec: list[tuple[float, float]],
    embeddings: np.ndarray,
    min_speakers: int | None = None,
    max_speakers: int | None = None,
    distance_threshold: float = 0.68,
    backend_used: str = "wespeaker",
) -> DiarizationResult:
    """Cluster window embeddings via average-linkage cosine distance and merge turns."""
    if not windows_sec:
        return DiarizationResult(turns=[], speakers=[], backend_used=backend_used)
    if len(windows_sec) == 1:
        s0, e0 = windows_sec[0]
        turn = SpeakerTurn("SPEAKER_00", round(s0, 3), round(e0, 3))
        return DiarizationResult(turns=[turn], speakers=["SPEAKER_00"], backend_used=backend_used)

    dists = pdist(embeddings, metric="cosine")
    dists = np.nan_to_num(dists, nan=0.0, posinf=1.0, neginf=0.0)
    z_mat = linkage(dists, method="average")

    if max_speakers is not None and max_speakers >= 1:
        n_clust = min(max_speakers, len(windows_sec))
        labels = fcluster(z_mat, t=n_clust, criterion="maxclust")
    else:
        labels = fcluster(z_mat, t=distance_threshold, criterion="distance")

    if min_speakers is not None and len(set(labels)) < min(min_speakers, len(windows_sec)):
        labels = fcluster(z_mat, t=min(min_speakers, len(windows_sec)), criterion="maxclust")

    if min_speakers is None:
        labels = _merge_tiny_outlier_clusters(windows_sec, embeddings, labels)

    canonical: dict[int, str] = {}
    turns: list[SpeakerTurn] = []
    for (start_s, end_s), raw_lbl in zip(windows_sec, labels, strict=True):
        lbl_int = int(raw_lbl)
        if lbl_int not in canonical:
            canonical[lbl_int] = f"SPEAKER_{len(canonical):02d}"
        sid = canonical[lbl_int]
        s_r = round(start_s, 3)
        e_r = round(end_s, 3)
        if turns and turns[-1].speaker_id == sid and s_r <= (turns[-1].end_sec + 0.15):
            turns[-1].end_sec = max(turns[-1].end_sec, e_r)
        elif turns and turns[-1].speaker_id != sid and s_r < turns[-1].end_sec:
            mid = round(0.5 * (turns[-1].end_sec + s_r), 3)
            turns[-1].end_sec = max(turns[-1].start_sec, mid)
            s_clean = mid
            turns.append(
                SpeakerTurn(speaker_id=sid, start_sec=s_clean, end_sec=max(s_clean, e_r))
            )
        else:
            turns.append(SpeakerTurn(speaker_id=sid, start_sec=s_r, end_sec=e_r))

    speakers = list(dict.fromkeys(t.speaker_id for t in turns))
    return DiarizationResult(turns=turns, speakers=speakers, backend_used=backend_used)


class WeSpeakerOnnxDiarizer(BaseDiarizer):
    """Neural speaker diarizer using WeSpeaker ResNet34-LM ONNX embeddings."""

    def __init__(
        self,
        cache_dir: Path,
        min_speakers: int | None = None,
        max_speakers: int | None = None,
        fallback_to_acoustic: bool = False,
        session: Any = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.min_speakers = min_speakers
        self.max_speakers = max_speakers
        self.fallback_to_acoustic = fallback_to_acoustic
        self._session: Any = session
        self._lock = asyncio.Lock()

    def _load_session_sync(self) -> Any:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        model_path = hf_hub_download(
            repo_id=WESPEAKER_REPO_ID,
            filename=WESPEAKER_MODEL_FILE,
            cache_dir=str(self.cache_dir),
        )
        return ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])

    def _run_embeddings_sync(
        self,
        session: Any,
        pcm: np.ndarray,
        words: list[WordTiming] | None = None,
    ) -> DiarizationResult:
        if words:
            win_samples = extract_word_guided_windows(words, len(pcm), SAMPLE_RATE_HZ)
        else:
            short_clip = len(pcm) < int(5.0 * SAMPLE_RATE_HZ)
            win_samples = extract_voiced_sliding_windows(
                pcm,
                SAMPLE_RATE_HZ,
                window_sec=1.8 if short_clip else 2.4,
                hop_sec=0.6 if short_clip else 0.8,
            )
        if not win_samples:
            return DiarizationResult(turns=[], speakers=[], backend_used="wespeaker")

        input_name = session.get_inputs()[0].name
        embs: list[np.ndarray] = []
        windows_sec: list[tuple[float, float]] = []
        for s_idx, e_idx in win_samples:
            feats = compute_kaldi_fbank(pcm[s_idx:e_idx], SAMPLE_RATE_HZ, voiced_only=False)
            raw_out = session.run(None, {input_name: feats[None, :, :]})[0][0]
            vec = np.asarray(raw_out, dtype=np.float64)
            norm = float(np.linalg.norm(vec))
            embs.append(vec / norm if norm > 1e-8 else vec)
            windows_sec.append((s_idx / float(SAMPLE_RATE_HZ), e_idx / float(SAMPLE_RATE_HZ)))

        return cluster_speaker_windows(
            windows_sec=windows_sec,
            embeddings=np.vstack(embs),
            min_speakers=self.min_speakers,
            max_speakers=self.max_speakers,
            distance_threshold=0.68,
            backend_used="wespeaker",
        )

    async def diarize(
        self,
        audio_path: Path,
        words: list[WordTiming] | None = None,
    ) -> DiarizationResult:
        pcm = await decode_to_mono_16k(audio_path)
        try:
            async with self._lock:
                if self._session is None:
                    self._session = await asyncio.to_thread(self._load_session_sync)
            return await asyncio.to_thread(
                self._run_embeddings_sync, self._session, pcm, words
            )
        except Exception as exc:
            if not self.fallback_to_acoustic:
                raise
            logger.warning(
                "WeSpeaker ONNX unavailable (%s); falling back to acoustic diarizer.",
                exc,
            )
            return await asyncio.to_thread(
                diarize_pcm_acoustic,
                pcm,
                SAMPLE_RATE_HZ,
                self.min_speakers,
                self.max_speakers,
            )


def format_diarized_transcript(utterances: list[TranscriptUtterance]) -> str:
    """Format utterances chronologically as `[MM:SS] Display Name: text`."""
    lines: list[str] = []
    for utt in utterances:
        total_sec = max(0, int(utt.start_sec))
        mm, ss = divmod(total_sec, 60)
        label = utt.speaker_name or utt.speaker_id
        overlap_tag = " (overlap)" if utt.is_overlap else ""
        lines.append(f"[{mm:02d}:{ss:02d}] {label}{overlap_tag}: {utt.text}")
    return "\n".join(lines)


def recalculate_speakers_from_utterances(
    utterances: list[TranscriptUtterance],
    existing_names: dict[str, str] | None = None,
) -> list[SpeakerInfo]:
    """Aggregate total talk_time_sec per speaker in appearance order."""
    names = existing_names or {}
    totals: dict[str, float] = {}
    display_map: dict[str, str] = {}

    for utt in utterances:
        sid = utt.speaker_id
        totals[sid] = totals.get(sid, 0.0) + max(0.0, utt.end_sec - utt.start_sec)
        if sid not in display_map:
            display_map[sid] = (
                names.get(sid)
                or utt.speaker_name
                or f"Speaker {len(display_map) + 1}"
            )

    return [
        SpeakerInfo(
            speaker_id=sid,
            display_name=display_map[sid],
            talk_time_sec=round(totals[sid], 2),
        )
        for sid in totals
    ]


def align_words_with_turns(
    words: list[WordTiming],
    turns: list[SpeakerTurn],
    fallback_text: str = "",
    overlap_min_sec: float = 0.15,
    speaker_names: dict[str, str] | None = None,
) -> tuple[list[TranscriptUtterance], list[SpeakerInfo], str]:
    """Align Whisper word timings against diarization speaker turns and detect overlaps."""
    names_lookup = dict(speaker_names or {})

    if not words:
        cleaned = fallback_text.strip()
        if not cleaned:
            return [], [], ""
        sid = turns[0].speaker_id if turns else "SPEAKER_00"
        name = names_lookup.get(sid, "Speaker 1")
        end_s = turns[-1].end_sec if turns else 1.0
        utt = TranscriptUtterance(
            speaker_id=sid,
            speaker_name=name,
            start_sec=0.0,
            end_sec=round(max(0.0, end_s), 3),
            text=cleaned,
            is_overlap=False,
        )
        speakers = recalculate_speakers_from_utterances([utt], names_lookup)
        return [utt], speakers, format_diarized_transcript([utt])

    if not turns:
        utt = TranscriptUtterance(
            speaker_id="SPEAKER_00",
            speaker_name=names_lookup.get("SPEAKER_00", "Speaker 1"),
            start_sec=round(words[0].start_sec, 3),
            end_sec=round(max(words[-1].end_sec, words[0].start_sec), 3),
            text=" ".join(w.word for w in words).strip(),
            is_overlap=False,
        )
        speakers = recalculate_speakers_from_utterances([utt], names_lookup)
        return [utt], speakers, format_diarized_transcript([utt])

    # Precompute pairwise overlap windows between distinct speakers' turns
    overlap_windows: list[tuple[float, float]] = []
    for i, t1 in enumerate(turns):
        for t2 in turns[i + 1 :]:
            if t1.speaker_id == t2.speaker_id:
                continue
            ov_start = max(t1.start_sec, t2.start_sec)
            ov_end = min(t1.end_sec, t2.end_sec)
            if (ov_end - ov_start) >= overlap_min_sec:
                overlap_windows.append((ov_start, ov_end))

    assigned_words: list[tuple[WordTiming, str, bool]] = []
    prev_speaker = turns[0].speaker_id

    for w in words:
        w_start = max(0.0, w.start_sec)
        w_end = max(w_start + 0.02, w.end_sec)

        overlaps_by_speaker: dict[str, float] = {}
        for turn in turns:
            ov = min(w_end, turn.end_sec) - max(w_start, turn.start_sec)
            if ov > 0.0:
                overlaps_by_speaker[turn.speaker_id] = (
                    overlaps_by_speaker.get(turn.speaker_id, 0.0) + ov
                )

        if overlaps_by_speaker:
            best_speaker = max(overlaps_by_speaker.items(), key=lambda kv: kv[1])[0]
        else:
            # Nearest turn within 0.5s gap, else previous speaker
            nearest_sid: str | None = None
            nearest_gap = 0.5
            for turn in turns:
                gap = max(turn.start_sec - w_end, w_start - turn.end_sec, 0.0)
                if gap <= nearest_gap:
                    nearest_gap = gap
                    nearest_sid = turn.speaker_id
            best_speaker = nearest_sid or prev_speaker

        prev_speaker = best_speaker

        # Word is marked overlap if it intersects a multi-speaker overlap region
        word_is_overlap = any(
            min(w_end, ov_end) - max(w_start, ov_start) > 0.0
            for ov_start, ov_end in overlap_windows
        )
        assigned_words.append((w, best_speaker, word_is_overlap))

    # Group consecutive words with same speaker & overlap state and <= 1.2s pause
    utterances: list[TranscriptUtterance] = []
    speaker_order: dict[str, str] = {}

    def _display_for(sid: str) -> str:
        if sid not in speaker_order:
            speaker_order[sid] = names_lookup.get(sid) or f"Speaker {len(speaker_order) + 1}"
        return speaker_order[sid]

    for w, sid, is_ov in assigned_words:
        if (
            utterances
            and utterances[-1].speaker_id == sid
            and utterances[-1].is_overlap == is_ov
            and (w.start_sec - utterances[-1].end_sec) <= 1.2
        ):
            utterances[-1].end_sec = round(max(utterances[-1].end_sec, w.end_sec), 3)
            utterances[-1].text = f"{utterances[-1].text} {w.word}".strip()
        else:
            utterances.append(
                TranscriptUtterance(
                    speaker_id=sid,
                    speaker_name=_display_for(sid),
                    start_sec=round(max(0.0, w.start_sec), 3),
                    end_sec=round(max(w.start_sec, w.end_sec), 3),
                    text=w.word,
                    is_overlap=is_ov,
                )
            )

    speakers = recalculate_speakers_from_utterances(utterances, speaker_order)
    formatted = format_diarized_transcript(utterances)
    return utterances, speakers, formatted


def build_diarizer(settings: Settings) -> BaseDiarizer:
    """Resolve the configured diarization backend."""
    backend = settings.diarization_backend
    models_cache = settings.data_dir / "models"
    if backend == "mock":
        return MockDiarizer()

    if backend == "acoustic":
        return AcousticDiarizer(
            min_speakers=settings.diarization_min_speakers,
            max_speakers=settings.diarization_max_speakers,
        )

    if backend == "auto":
        try:
            pyannote_installed = importlib.util.find_spec("pyannote.audio") is not None
        except ModuleNotFoundError:
            pyannote_installed = False
        if pyannote_installed and settings.hf_token.strip():
            backend = "pyannote"
        else:
            return WeSpeakerOnnxDiarizer(
                cache_dir=models_cache,
                min_speakers=settings.diarization_min_speakers,
                max_speakers=settings.diarization_max_speakers,
                fallback_to_acoustic=True,
            )

    if backend == "pyannote":
        return PyannoteDiarizer(
            model_id=settings.pyannote_model,
            hf_token=settings.hf_token,
            min_speakers=settings.diarization_min_speakers,
            max_speakers=settings.diarization_max_speakers,
        )

    return WeSpeakerOnnxDiarizer(
        cache_dir=models_cache,
        min_speakers=settings.diarization_min_speakers,
        max_speakers=settings.diarization_max_speakers,
        fallback_to_acoustic=False,
    )
