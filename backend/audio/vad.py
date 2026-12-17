from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np


def _resolve_silero_path() -> Path:
    from config import get_assets_dir

    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "silero_vad.onnx")
    candidates.append(get_assets_dir() / "silero_vad.onnx")
    here = Path(__file__).resolve().parent.parent
    candidates.append(here / "assets" / "silero_vad.onnx")
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


class SileroVadONNX:
    """Lightweight neural Silero VAD v5 runner via onnxruntime (~12 MB RAM, 0 torch)."""

    def __init__(self, hub: Any = None, sample_rate: int = 16000) -> None:
        self.hub = hub
        self.sample_rate = sample_rate
        self.window_size = 512 if sample_rate == 16000 else 256
        self.context_size = 64 if sample_rate == 16000 else 32
        self._session: Any = None
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self.context_size), dtype=np.float32)
        self._ring = np.empty(0, dtype=np.float32)
        self._last_prob: float = 0.0
        self._load()

    def _load(self) -> None:
        onnx_path = _resolve_silero_path()
        if not onnx_path.exists():
            return
        try:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.inter_op_num_threads = 1
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
            self._session = ort.InferenceSession(
                str(onnx_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            if self.hub is not None:
                self.hub.log("system", "audio", "تم تفعيل محرك Silero VAD العصبي بنجاح (ONNX)")
        except Exception as exc:
            self._session = None
            if self.hub is not None:
                self.hub.log("warn", "audio", f"تعذر تحميل Silero VAD: {exc}")

    @property
    def is_ready(self) -> bool:
        return self._session is not None

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self.context_size), dtype=np.float32)
        self._ring = np.empty(0, dtype=np.float32)
        self._last_prob = 0.0

    def speech_prob(self, frame_f32: np.ndarray) -> float:
        """Evaluates 16kHz mono float32 frames and returns neural speech probability [0..1]."""
        if self._session is None:
            return 0.0
        flat = np.asarray(frame_f32, dtype=np.float32).flatten()
        if flat.size == 0:
            return self._last_prob
        self._ring = np.concatenate((self._ring, flat))
        sr_arr = np.array(self.sample_rate, dtype=np.int64)
        while self._ring.size >= self.window_size:
            chunk = self._ring[: self.window_size].reshape(1, -1)
            self._ring = self._ring[self.window_size :]
            x = np.concatenate((self._context, chunk), axis=1)
            self._context = x[:, -self.context_size :]
            out, next_state = self._session.run(
                None,
                {"input": x, "state": self._state, "sr": sr_arr},
            )
            self._state = next_state
            self._last_prob = float(out[0][0])
        return self._last_prob


def subtract_speaker_echo(mic_frame_f32: np.ndarray, speaker_ref_16k: np.ndarray) -> np.ndarray:
    """
    NumPy Delay-Aligned Normalized LMS Acoustic Echo Cancellation:
    Finds acoustic propagation lag via normalized cross-correlation and subtracts scaled TTS waveform
    with numerical stability guards so silence yields clean float32 without artificial spikes.
    """
    mic = np.asarray(mic_frame_f32, dtype=np.float32).flatten()
    if mic.size == 0:
        return np.empty(0, dtype=np.float32)
    if not np.all(np.isfinite(mic)):
        mic = np.nan_to_num(mic, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    ref = np.asarray(speaker_ref_16k, dtype=np.float32).flatten()
    if not np.all(np.isfinite(ref)):
        ref = np.nan_to_num(ref, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)

    n = mic.size
    if n < 32 or ref.size < n + 16:
        return mic.astype(np.float32, copy=False)

    mic64 = mic.astype(np.float64)
    ref64 = ref.astype(np.float64)
    mic_energy = float(np.dot(mic64, mic64))
    # Digital silence / ultra-quiet floor: return clean float32 directly with zero subtraction spikes
    if mic_energy < max(1e-7, float(n) * 4e-8):
        return mic.astype(np.float32, copy=False)

    ref_energy = float(np.dot(ref64, ref64))
    min_win_energy = max(1e-6, float(n) * 1e-7)
    if ref_energy < min_win_energy:
        return mic.astype(np.float32, copy=False)

    # Sliding window energy of ref so delay selection uses normalized correlation
    ref_sq = ref64 * ref64
    csum = np.empty(ref64.size + 1, dtype=np.float64)
    csum[0] = 0.0
    np.cumsum(ref_sq, out=csum[1:])
    win_energy = np.maximum(csum[n:] - csum[:-n], 0.0)
    valid_mask = win_energy > min_win_energy
    if not np.any(valid_mask):
        return mic.astype(np.float32, copy=False)

    corr = np.correlate(ref64, mic64, mode="valid")
    norm_denom = np.sqrt(win_energy * mic_energy) + 1e-12
    norm_corr = np.where(valid_mask, np.abs(corr) / norm_denom, 0.0)
    best_lag = int(np.argmax(norm_corr))
    best_score = float(norm_corr[best_lag])
    if not np.isfinite(best_score) or best_score < 0.15:
        return mic.astype(np.float32, copy=False)

    aligned = ref64[best_lag : best_lag + n]
    aligned_energy = float(win_energy[best_lag])
    if aligned_energy < min_win_energy:
        return mic.astype(np.float32, copy=False)

    alpha = float(np.dot(mic64, aligned)) / (aligned_energy + 1e-8)
    if not np.isfinite(alpha):
        return mic.astype(np.float32, copy=False)
    # Clamp coupling gain cleanly so genuine speech phase divergence isn't amplified
    alpha = max(-1.2, min(1.8, alpha))
    residual64 = mic64 - alpha * aligned
    res_energy = float(np.dot(residual64, residual64))
    if not np.isfinite(res_energy) or res_energy > mic_energy * 1.001:
        return mic.astype(np.float32, copy=False)
    residual = residual64.astype(np.float32)
    if not np.all(np.isfinite(residual)):
        return mic.astype(np.float32, copy=False)
    return residual


def compute_aec_human_speech(
    mic_rms: float,
    speaker_ref_rms: float,
    vad_prob: float,
    vad_ready: bool,
    noisy_room: bool = False,
    noise_floor: float = 0.002,
) -> bool:
    """Software Acoustic Echo Compensation check for natural speaker-active barge-in."""
    coupling = 0.88 if noisy_room else 0.62
    expected_echo = speaker_ref_rms * coupling
    residual_energy = max(0.0, mic_rms - expected_echo)
    min_human = max(0.015 if not noisy_room else 0.026, noise_floor * 2.6)
    if speaker_ref_rms > 0.02:
        # When TTS speaker is actively playing, demand clear residual energy above acoustic leakage
        if residual_energy < min_human:
            return False
        return (vad_prob >= 0.44) if vad_ready else (residual_energy >= min_human * 1.15)
    # Near silent playback gap: allow effortless quiet interruption
    if vad_ready:
        return mic_rms >= min_human and vad_prob >= 0.36
    return mic_rms >= min_human
