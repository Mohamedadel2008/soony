"""Hybrid ONNX + Acoustic Log-Mel wake-word detector for «سوني / Soony».

Combines:
1. Optional ONNX wake model (`data/models/soony.onnx`) via `onnxruntime`
   when present.
2. Zero-dependency NumPy Log-Mel DTW/cosine template matching against user-enrolled
   «سوني» recordings (`data/models/wake_templates.npz`), so the user can calibrate
   Arabic wake detection to their own voice and microphone in seconds.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from logging_hub import EventHub

_MODEL_NAME = "soony"
_MODEL_FILE = f"{_MODEL_NAME}.onnx"
_TEMPLATE_FILE = "wake_templates.npz"


def _compute_log_mel_frames(audio_f32: np.ndarray, sample_rate: int = 16000, n_mels: int = 20) -> np.ndarray:
    """Computes normalized 20-band Log-Mel spectrogram frames (T, 20) via pure NumPy rFFT."""
    flat = np.asarray(audio_f32, dtype=np.float32).flatten()
    win_len = int(sample_rate * 0.025)  # 25ms (400 samples)
    hop_len = int(sample_rate * 0.015)  # 15ms (240 samples)
    if flat.size < win_len:
        return np.empty((0, n_mels), dtype=np.float32)

    flat = flat - float(np.mean(flat))
    peak = float(np.max(np.abs(flat)))
    if peak < 1e-4:
        return np.empty((0, n_mels), dtype=np.float32)
    flat = flat / peak

    emph = np.empty_like(flat)
    emph[0] = flat[0]
    emph[1:] = flat[1:] - 0.97 * flat[:-1]
    window = np.hanning(win_len).astype(np.float32)
    n_fft = 512

    frames: list[np.ndarray] = []
    for start in range(0, len(emph) - win_len + 1, hop_len):
        frames.append(emph[start : start + win_len] * window)
    if not frames:
        return np.empty((0, n_mels), dtype=np.float32)

    mat = np.stack(frames, axis=0)
    pow_spec = (np.abs(np.fft.rfft(mat, n=n_fft)) ** 2).astype(np.float32)

    def _hz_to_mel(hz: float) -> float:
        return 2595.0 * float(np.log10(1.0 + hz / 700.0))

    def _mel_to_hz(mel: float) -> float:
        return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

    mel_pts = np.linspace(_hz_to_mel(120.0), _hz_to_mel(7600.0), n_mels + 2)
    hz_pts = np.array([_mel_to_hz(float(m)) for m in mel_pts], dtype=np.float32)
    bins = np.floor((n_fft + 1) * hz_pts / float(sample_rate)).astype(int)

    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        f_left, f_center, f_right = bins[m - 1], bins[m], bins[m + 1]
        if f_center > f_left:
            for k in range(f_left, min(f_center, fb.shape[1])):
                fb[m - 1, k] = (k - f_left) / float(f_center - f_left)
        if f_right > f_center:
            for k in range(max(0, f_center), min(f_right, fb.shape[1])):
                fb[m - 1, k] = (f_right - k) / float(f_right - f_center)

    mel_e = np.log(np.maximum(pow_spec @ fb.T, 1e-6))
    band_mean = np.mean(mel_e, axis=0, keepdims=True)
    global_mean = float(np.mean(mel_e))
    normed = mel_e - (0.35 * band_mean + 0.65 * global_mean)
    global_std = max(float(np.std(normed)), 1e-3)
    return (normed / global_std).astype(np.float32)


def _cosine_sequence_similarity(seq_a: np.ndarray, seq_b: np.ndarray) -> float:
    """Computes bounded DTW-aligned cosine similarity [0..1] between two feature matrices."""
    if seq_a.size == 0 or seq_b.size == 0:
        return 0.0

    def _resample(seq: np.ndarray, target: int = 24) -> np.ndarray:
        idx = np.linspace(0, len(seq) - 1, target).astype(int)
        sub = seq[idx]
        norms = np.maximum(np.linalg.norm(sub, axis=1, keepdims=True), 1e-6)
        return (sub / norms).astype(np.float32)

    a = _resample(seq_a)
    b = _resample(seq_b)
    sim_mat = a @ b.T
    best = []
    for i in range(len(a)):
        lo = max(0, i - 3)
        hi = min(len(b), i + 4)
        best.append(float(np.max(sim_mat[i, lo:hi])))
    raw = float(np.mean(best))
    return max(0.0, min(1.0, (raw + 1.0) * 0.5))


class OpenWakeWordDetector:
    """Hybrid ONNX + Personalized Acoustic Template wake detector for «سوني»."""

    def __init__(self, models_dir: Path, hub: EventHub) -> None:
        self.models_dir = models_dir
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.hub = hub
        self._onnx_session: Any = None
        self._templates: list[np.ndarray] = []
        self._ring: deque[np.ndarray] = deque(maxlen=42)  # ~1.26s @ 30ms frames
        self._frames_since_check = 0

    @property
    def model_path(self) -> Path:
        return self.models_dir / _MODEL_FILE

    @property
    def templates_path(self) -> Path:
        return self.models_dir / _TEMPLATE_FILE

    @property
    def is_ready(self) -> bool:
        return self._onnx_session is not None or len(self._templates) > 0

    @property
    def template_count(self) -> int:
        return len(self._templates)

    def load_if_available(self) -> bool:
        loaded_any = False
        if self.templates_path.exists():
            try:
                data = np.load(self.templates_path, allow_pickle=False)
                self._templates = [data[k] for k in sorted(data.files) if data[k].size > 0]
                if self._templates:
                    loaded_any = True
                    self.hub.log(
                        "system",
                        "wake",
                        f"تم تحميل {len(self._templates)} بصمات صوتية مخصصة لكلمة «سوني»",
                    )
            except Exception as exc:
                self.hub.log("warn", "wake", f"تعذر قراءة بصمات النداء المخصصة: {exc}")

        if self.model_path.exists() and self._onnx_session is None:
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 1
                self._onnx_session = ort.InferenceSession(
                    str(self.model_path), sess_options=opts, providers=["CPUExecutionProvider"]
                )
                loaded_any = True
                self.hub.log("system", "wake", "تم تحميل نموذج النداء المحلي (soony.onnx)")
            except Exception as exc:
                self.hub.log("warn", "wake", f"تعذر تحميل soony.onnx: {exc}")
        return loaded_any

    def enroll_audio(self, audio_f32: np.ndarray, sample_rate: int = 16000) -> dict[str, Any]:
        """Saves a personalized «سوني» voiceprint template for higher wake accuracy."""
        flat = np.asarray(audio_f32, dtype=np.float32).flatten()
        abs_a = np.abs(flat)
        thr = max(0.002, float(np.max(abs_a)) * 0.12)
        active = np.where(abs_a >= thr)[0]
        if active.size < int(sample_rate * 0.15):
            return {"ok": False, "count": len(self._templates), "message": "التسجيل قصير جداً أو هادي أوي."}
        trimmed = flat[max(0, int(active[0]) - 800) : min(len(flat), int(active[-1]) + 800)]
        feats = _compute_log_mel_frames(trimmed, sample_rate=sample_rate)
        if feats.shape[0] < 8:
            return {"ok": False, "count": len(self._templates), "message": "تعذر استخراج البصمة الصوتية."}
        self._templates.append(feats)
        if len(self._templates) > 5:
            self._templates = self._templates[-5:]
        np.savez(self.templates_path, **{f"t{i}": arr for i, arr in enumerate(self._templates)})
        return {
            "ok": True,
            "count": len(self._templates),
            "message": f"تم حفظ بصمة كلمة «سوني» بنجاح ({len(self._templates)} عينات).",
        }

    def clear_templates(self) -> None:
        self._templates.clear()
        self.templates_path.unlink(missing_ok=True)

    def reset(self) -> None:
        self._ring.clear()
        self._frames_since_check = 0

    def feed_int16(
        self, pcm_int16_bytes: bytes, variants: Iterable[str] = (), *, sensitivity: float = 0.78
    ) -> bool:
        """Evaluates 16kHz mono PCM16 frames against ONNX / personalized acoustic templates."""
        if not self.is_ready or not pcm_int16_bytes:
            return False
        audio = np.frombuffer(pcm_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        self._ring.append(audio)
        self._frames_since_check += 1
        if len(self._ring) < 12 or self._frames_since_check < 4:
            return False
        self._frames_since_check = 0

        merged = np.concatenate(list(self._ring)[-28:])

        if self._onnx_session is not None:
            try:
                in_name = self._onnx_session.get_inputs()[0].name
                in_shape = self._onnx_session.get_inputs()[0].shape
                if in_shape and len(in_shape) >= 2:
                    feats = _compute_log_mel_frames(merged)
                    if feats.shape[0] > 0:
                        res = self._onnx_session.run(None, {in_name: feats[np.newaxis, :, :]})
                        score = float(np.max(res[0]))
                        if score >= max(0.55, 0.92 - sensitivity * 0.3):
                            self.reset()
                            return True
            except Exception:
                pass

        if self._templates:
            abs_m = np.abs(merged)
            peak_m = float(np.max(abs_m)) if abs_m.size else 0.0
            thr_m = max(0.002, peak_m * 0.12)
            active = np.where(abs_m >= thr_m)[0]
            if active.size >= 2400:
                trimmed = merged[max(0, int(active[0]) - 800) : min(len(merged), int(active[-1]) + 800)]
                feats = _compute_log_mel_frames(trimmed)
                if feats.shape[0] >= 8:
                    thresh = max(0.74, min(0.90, 0.94 - sensitivity * 0.16))
                    for tpl in self._templates:
                        if _cosine_sequence_similarity(feats, tpl) >= thresh:
                            self.reset()
                            return True
        return False

    async def download_and_load(self) -> dict[str, str | bool]:
        if self.model_path.exists():
            loaded = self.load_if_available()
            return {"ok": loaded, "message": "نموذج النداء المخصص محمّل وجاهز."}
        if self._templates:
            return {"ok": True, "message": f"بصماتك الصوتية لـ «سوني» مفعّلة ({len(self._templates)} عينات)."}
        return {
            "ok": False,
            "message": "تقدر تسجل كلمة «سوني» بصوتك من زر تدريب النداء لتفعيل الكشف الصوتي المخصص فوراً.",
        }
