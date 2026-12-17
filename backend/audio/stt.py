from __future__ import annotations

import asyncio
import gc
import io
import json
import re
import time
import wave
from typing import Any, Callable

import httpx
import numpy as np
from google import genai
from google.genai import types
from numpy.lib.stride_tricks import sliding_window_view

from config import SoonySettings, get_data_dir
from logging_hub import EventHub, trim_process_working_set

_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_SILENCE_BRACKET_TAG_RE = re.compile(
    r"[\[\(]\s*(?:silent|silence|noise|inaudible|unintelligible|unclear|static|music|applause|laughter|breathing|cough|blank_audio|unk|صمت|ضوضاء|غير واضح|غير مسموع|موسيقى|همهمة|نفس)\s*[\]\)]",
    flags=re.IGNORECASE,
)
_SYLLABLE_REPEAT_RE = re.compile(r"([a-z\u0621-\u064a]{1,4})\1{3,}")

EGYPTIAN_BILINGUAL_STT_PROMPT = (
    "يا سوني، Soony، اللهجة المصرية القاهرية المخلوطة بالإنجليزي: "
    "سوني، Soony، المصري، الإنجليزي، ويندوز، جيت هاب، بايثون، جوجل كروم، وورد، إكسيل، باورشيل، إنستابوكس، "
    "Windows, GitHub, Python, Chrome, PowerShell, VS Code, InstaBox."
)

HALLUCINATION_PHRASES = (
    "سوني، soony.",
    "سوني, soony.",
    "سوني soony",
    "ترجمة",
    "ترجمه",
    "تعديل الترجمة",
    "ترجمة نانسي قنقر",
    "اشتركوا",
    "اشترك بالقناة",
    "اشترك في القناة",
    "اشتركوا بالقناة",
    "اشتركوا في القناة",
    "لا تنسوا الاشتراك",
    "سبسكرايب",
    "لايك وشير",
    "فعلوا الجرس",
    "شكرا للمشاهدة",
    "شكراً للمشاهدة",
    "شكرا لمشاهدتكم",
    "شكراً لمشاهدتكم",
    "شكرا على المشاهدة",
    "شكراً على المشاهدة",
    "نراكم في الفيديو القادم",
    "للمزيد من الفيديوهات",
    "حقوق النشر محفوظة",
    "thank you for watching",
    "thanks for watching",
    "thanks for watching!",
    "thank you for watching!",
    "please subscribe",
    "subscribe to my channel",
    "subscribe to our channel",
    "like and subscribe",
    "subtitles by",
    "translated by",
    "captioning by",
    "amara.org",
    "[صمت]",
    "[ضوضاء]",
    "[موسيقى]",
    "[غير واضح]",
    "(صمت)",
    "(ضوضاء)",
    "[silent]",
    "[silence]",
    "[noise]",
    "[music]",
    "[inaudible]",
    "[blank_audio]",
    '""',
    "''",
)


def _normalize_stt_text(text: str) -> str:
    clean = _ARABIC_DIACRITICS_RE.sub("", text.strip().lower())
    return clean.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")


_NORMALIZED_HALLUCINATIONS: frozenset[str] = frozenset(
    filter(
        None,
        (
            " ".join(re.sub(r"[^\w\u0600-\u06FF\s]", " ", _normalize_stt_text(p)).split())
            for p in (
                *HALLUCINATION_PHRASES,
                "uh",
                "uhh",
                "um",
                "umm",
                "er",
                "erm",
                "ah",
                "ahh",
                "oh",
                "eh",
                "hmm",
                "hm",
                "mm",
                "mmm",
                "مم",
                "ممم",
                "هم",
                "همم",
                "هممم",
                "ام",
                "امم",
                "اممم",
                "ااا",
                "اه",
                "آه",
                "ااه",
                "يعني",
                "يعنى",
                "بس",
            )
        ),
    )
)

_HALLUCINATION_SUBSTRINGS: tuple[str, ...] = (
    "شكرا للمشاهده",
    "شكرا لمشاهدتكم",
    "شكرا علي المشاهده",
    "اشترك بالقناه",
    "اشترك في القناه",
    "اشتركوا بالقناه",
    "اشتركوا في القناه",
    "لا تنسوا الاشتراك",
    "سبسكرايب",
    "فعلوا الجرس",
    "نراكم في الفيديو",
    "thanks for watching",
    "thank you for watching",
    "subscribe to my channel",
    "subscribe to our channel",
    "like and subscribe",
    "subtitles by",
    "captioning by",
    "amara org",
    "اللهجه المصريه القاهريه المخلوطه بالانجليزي",
    "سوني soony المصري الانجليزي ويندوز جيت هاب بايثون",
)


def _highpass_80hz_vectorized(flat: np.ndarray, sample_rate: int) -> np.ndarray:
    """Vectorized 2-pass moving-average 80Hz high-pass filter eliminating Python per-sample loops."""
    k = max(15, int(round(0.475 * float(sample_rate) / 80.0)) | 1)
    if flat.size <= k:
        return flat
    half = k // 2

    def _moving_avg(sig: np.ndarray) -> np.ndarray:
        padded = np.pad(sig, (half, k - 1 - half), mode="reflect")
        csum = np.empty(padded.size + 1, dtype=np.float64)
        csum[0] = 0.0
        np.cumsum(padded, out=csum[1:])
        return ((csum[k:] - csum[:-k]) / float(k)).astype(np.float32)

    low = _moving_avg(_moving_avg(flat))
    return (flat - low).astype(np.float32)


def _soft_noise_attenuation(signal: np.ndarray, sample_rate: int, noisy_room: bool) -> np.ndarray:
    """
    Vectorized STFT soft spectral Wiener attenuation that suppresses stationary fan hum and
    background noise while preserving gentle whispers and weak consonants without zero-crossing chop.
    """
    n = signal.size
    win_len = 512 if sample_rate >= 12000 else 256
    hop = win_len // 2
    if n < max(1024, win_len):
        return signal

    rem = (n - win_len) % hop
    pad_right = (hop - rem) % hop
    padded = np.pad(signal, (0, pad_right), mode="constant")
    n_idx = np.arange(win_len, dtype=np.float32)
    win = np.sqrt(0.5 * (1.0 - np.cos(2.0 * np.pi * n_idx / float(win_len)))).astype(np.float32)
    frames = sliding_window_view(padded, win_len)[::hop]
    if frames.shape[0] < 4:
        return signal

    frame_rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    p15_rms = float(np.percentile(frame_rms, 15))
    p85_rms = float(np.percentile(frame_rms, 85))

    spec = np.fft.rfft(frames * win[None, :], axis=1)
    power = (spec.real * spec.real + spec.imag * spec.imag).astype(np.float32)
    p15_bin = np.percentile(power, 15, axis=0).astype(np.float32)
    p85_bin = np.percentile(power, 85, axis=0).astype(np.float32)
    dyn_ratio = float(np.sum(np.maximum(p85_bin - p15_bin, 0.0)) / (np.sum(p85_bin) + 1e-12))

    mean_pow = np.mean(power, axis=0) + 1e-12
    flatness = float(np.exp(np.mean(np.log(mean_pow))) / np.mean(mean_pow))
    has_dynamic_speech = (p15_rms < p85_rms * 0.88) or (dyn_ratio > 0.12)
    if not has_dynamic_speech and not (noisy_room and flatness > 0.25):
        return signal

    alpha_sub = 1.50 if noisy_room else 0.95
    min_gain = 0.22 if noisy_room else 0.36
    snr_post = power / (p15_bin[None, :] + 1e-12)
    gain = np.maximum(min_gain, 1.0 - alpha_sub / np.maximum(snr_post, 1e-6))
    if gain.shape[1] >= 3:
        g_smooth = gain.copy()
        g_smooth[:, 1:-1] = 0.25 * gain[:, :-2] + 0.50 * gain[:, 1:-1] + 0.25 * gain[:, 2:]
        gain = np.clip(g_smooth, min_gain, 1.0)

    clean_frames = np.fft.irfft(spec * gain, n=win_len, axis=1).astype(np.float32) * win[None, :]
    out = np.zeros(padded.size, dtype=np.float32)
    win_sq_sum = np.zeros(padded.size, dtype=np.float32)
    w_sq = win * win
    even = clean_frames[0::2]
    odd = clean_frames[1::2]
    e_len = even.shape[0] * win_len
    out[:e_len] += even.reshape(-1)
    win_sq_sum[:e_len] += np.tile(w_sq, even.shape[0])
    if odd.shape[0] > 0:
        o_len = odd.shape[0] * win_len
        out[hop : hop + o_len] += odd.reshape(-1)
        win_sq_sum[hop : hop + o_len] += np.tile(w_sq, odd.shape[0])
    return (out / np.maximum(win_sq_sum, 1e-6))[:n].astype(np.float32)


def preprocess_speech_audio(
    audio_f32: np.ndarray,
    sample_rate: int = 16000,
    noisy_room: bool = False,
) -> tuple[np.ndarray, bool]:
    """Removes DC hum & low fan rumble (<80Hz), softly attenuates background noise, and applies peak AGC."""
    flat = np.asarray(audio_f32, dtype=np.float32).flatten()
    if flat.size < int(sample_rate * 0.25):
        return flat, False
    if not np.all(np.isfinite(flat)):
        flat = np.nan_to_num(flat, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)

    # 1. Remove DC offset
    flat = flat - float(np.mean(flat))

    # 2. Vectorized 80Hz high-pass filter removing DC & fan/desk rumble
    filtered = _highpass_80hz_vectorized(flat, sample_rate)

    # 2b. Soft spectral noise attenuation preserving weak consonants and whispers
    filtered = _soft_noise_attenuation(filtered, sample_rate, noisy_room=noisy_room)

    rms = float(np.sqrt(float(np.mean(filtered * filtered)) + 1e-12))
    peak = float(np.max(np.abs(filtered)))
    if not np.isfinite(rms) or not np.isfinite(peak) or rms < 0.00035 or peak < 0.0015:
        return filtered, False

    # 3. High-dynamic peak AGC so even very quiet/distant speech reaches clear -2.5 dB
    if peak < 0.72:
        gain = min(40.0, 0.72 / max(peak, 1e-4))
        filtered = np.clip(filtered * gain, -1.0, 1.0)

    return filtered, True


def float32_to_wav_bytes(audio_f32: np.ndarray, sample_rate: int = 16000) -> bytes:
    """Encodes float32 [-1..1] mono audio into WAV bytes in memory without external ffmpeg."""
    clipped = np.clip(audio_f32.flatten(), -1.0, 1.0)
    int16_pcm = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16_pcm.tobytes())
    return buf.getvalue()


def _has_meaningful_repetition(tokens: list[str]) -> bool:
    """Detects Whisper/Gemini 4+ consecutive or dominant word/syllable loop hallucinations."""
    for tok in tokens:
        if _SYLLABLE_REPEAT_RE.search(tok):
            return True
    n = len(tokens)
    if n < 4:
        return False
    for k in (1, 2, 3):
        if n < 4 * k:
            continue
        for i in range(n - 4 * k + 1):
            unit = tokens[i : i + k]
            if all(tokens[i + m * k : i + (m + 1) * k] == unit for m in range(1, 4)):
                return True
    counts: dict[str, int] = {}
    for tok in tokens:
        counts[tok] = counts.get(tok, 0) + 1
    top_count = max(counts.values())
    return top_count >= 4 and (top_count / float(n)) >= 0.75


def _is_garbage_transcript(text: str) -> bool:
    if not isinstance(text, str):
        return True
    raw = text.strip()
    if len(raw) <= 1:
        return True
    stripped = _SILENCE_BRACKET_TAG_RE.sub("", raw).strip()
    if len(stripped) <= 1:
        return True
    real_letters = re.findall(r"[A-Za-z\u0621-\u064A]", stripped)
    if len(real_letters) < 2 and not stripped.isdigit():
        return True

    norm = re.sub(r"[^\w\u0600-\u06FF\s]", " ", _normalize_stt_text(stripped))
    norm = " ".join(norm.split())
    if not norm or norm in _NORMALIZED_HALLUCINATIONS:
        return True
    if any(sub in norm for sub in _HALLUCINATION_SUBSTRINGS):
        return True
    tokens = norm.split()
    return _has_meaningful_repetition(tokens)


def _extract_groq_transcript(payload: dict[str, Any]) -> str:
    """Filters verbose_json Groq Whisper segments by acoustic confidence and hallucination rules."""
    segs = payload.get("segments") or []
    if segs:
        kept: list[str] = []
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            seg_text = str(seg.get("text") or "").strip()
            if not seg_text or _is_garbage_transcript(seg_text):
                continue
            no_speech = float(seg.get("no_speech_prob", 0.0) or 0.0)
            avg_logprob = float(seg.get("avg_logprob", 0.0) or 0.0)
            compression = float(seg.get("compression_ratio", 1.0) or 1.0)
            if (
                (no_speech > 0.72 and avg_logprob < -1.15)
                or no_speech > 0.88
                or avg_logprob < -1.65
                or compression > 2.6
            ):
                continue
            kept.append(seg_text)
        joined = " ".join(kept).strip()
        return "" if _is_garbage_transcript(joined) else joined

    raw_text = str(payload.get("text") or "").strip()
    return "" if _is_garbage_transcript(raw_text) else raw_text


class STTEngine:
    """High-accuracy Egyptian Arabic + English STT via Gemini Transcribe, Groq Whisper, and offline Vosk fallback."""

    def __init__(self, hub: EventHub, local_model_provider: Callable[[], Any] | None = None) -> None:
        self.hub = hub
        self._local_model_provider = local_model_provider
        self._gemini_clients: dict[str, genai.Client] = {}
        self._whisper_model: Any = None
        self._whisper_model_name: str = ""
        self._whisper_last_used: float = 0.0

    def _get_gemini_client(self, api_key: str) -> genai.Client:
        key = api_key.strip()
        if key not in self._gemini_clients:
            self._gemini_clients[key] = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(api_version="v1beta"),
            )
        return self._gemini_clients[key]

    async def transcribe(
        self,
        audio_f32: np.ndarray,
        settings: SoonySettings,
        sample_rate: int = 16000,
    ) -> str:
        cleaned_audio, has_speech = preprocess_speech_audio(
            audio_f32,
            sample_rate=sample_rate,
            noisy_room=bool(getattr(settings, "noisy_room_mode", False)),
        )
        if not has_speech:
            return ""

        wav_bytes = float32_to_wav_bytes(cleaned_audio, sample_rate=sample_rate)

        # 1. Google Gemini Transcribe (highest Egyptian Arabic accuracy + natural English code-switching)
        if settings.gemini_api_key.strip():
            try:
                text = await self._transcribe_gemini(wav_bytes, settings)
                if not _is_garbage_transcript(text):
                    return text.strip()
            except Exception as exc:
                self.hub.log("warn", "stt", f"Gemini STT fallback trigger: {exc}")

        # 2. Groq Whisper Turbo (Arabic-pinned with strict no_speech_prob / logprob confidence check)
        if settings.groq_api_key.strip():
            try:
                text = await self._transcribe_groq(wav_bytes, settings)
                if not _is_garbage_transcript(text):
                    return text.strip()
            except Exception as exc:
                self.hub.log("warn", "stt", f"Groq STT failed: {exc}")

        # 3. Local Offline faster-whisper (Arabic + English code-switching int8, lazy loaded only on offline need)
        fw_txt = await asyncio.to_thread(self._transcribe_faster_whisper, cleaned_audio, settings, sample_rate)
        if fw_txt and not _is_garbage_transcript(fw_txt):
            self.hub.log("ai", "stt", f"تعرف صوتي محلي (Whisper أوفلاين): {fw_txt}")
            return fw_txt.strip()

        # 4. Local Offline Vosk Fallback (reuses already-loaded wake model with 0 extra RAM)
        local_txt = await asyncio.to_thread(self._transcribe_local_vosk, cleaned_audio, sample_rate)
        if local_txt and not _is_garbage_transcript(local_txt):
            self.hub.log("ai", "stt", f"تعرف صوتي محلي (أوفلاين): {local_txt}")
            return local_txt.strip()

        return ""

    def _whisper_root(self) -> str:
        root = get_data_dir() / "models" / "whisper"
        root.mkdir(parents=True, exist_ok=True)
        return str(root)

    def is_whisper_ready(self, model_id: str = "base") -> bool:
        clean = str(model_id or "base").strip()
        if clean.lower() in {"off", "none", "disabled"}:
            return False
        root = get_data_dir() / "models" / "whisper"
        return any(root.rglob("model.bin"))

    async def download_whisper_model(self, model_id: str = "base") -> dict[str, Any]:
        clean = str(model_id or "base").strip()
        if clean.lower() in {"off", "none", "disabled"}:
            return {"ok": False, "message": "نموذج Whisper معطّل في الإعدادات."}
        try:
            from faster_whisper import WhisperModel

            self.hub.log("system", "stt", f"جاري تنزيل نموذج Whisper المحلي ({clean})...")
            m = await asyncio.to_thread(
                WhisperModel,
                clean,
                device="cpu",
                compute_type="int8",
                cpu_threads=1,
                download_root=self._whisper_root(),
            )
            self._whisper_model = m
            self._whisper_model_name = clean
            self._whisper_last_used = time.monotonic()
            return {"ok": True, "message": f"تم تنزيل وتفعيل نموذج Whisper المحلي ({clean}) بنجاح!"}
        except Exception as exc:
            return {"ok": False, "message": f"تعذر تنزيل Whisper: {exc}"}

    def unload_idle_models(self, idle_sec: float = 60.0) -> bool:
        """Unloads faster-whisper model from RAM after idle_sec of inactivity (~350MB saved)."""
        if self._whisper_model is None:
            return False
        if self._whisper_last_used > 0.0 and (time.monotonic() - self._whisper_last_used) < max(0.0, float(idle_sec)):
            return False
        self._whisper_model = None
        self._whisper_model_name = ""
        self._whisper_last_used = 0.0
        gc.collect()
        trim_process_working_set()
        self.hub.log("system", "stt", "تم تفريغ نموذج Whisper المحلي من الذاكرة بعد الخمول لتوفير RAM")
        return True

    def _transcribe_faster_whisper(
        self, cleaned_audio: np.ndarray, settings: SoonySettings, sample_rate: int = 16000
    ) -> str:
        if sample_rate != 16000:
            return ""
        model_id = str(getattr(settings, "offline_stt_model", "base") or "base").strip()
        if model_id.lower() in {"off", "none", "disabled"}:
            return ""
        try:
            from faster_whisper import WhisperModel

            if self._whisper_model is None or self._whisper_model_name != model_id:
                # Never block voice turns downloading 145MB mid-conversation; load only if already cached
                self._whisper_model = WhisperModel(
                    model_id,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=1,
                    download_root=self._whisper_root(),
                    local_files_only=True,
                )
                self._whisper_model_name = model_id
            self._whisper_last_used = time.monotonic()
            segments, _ = self._whisper_model.transcribe(
                cleaned_audio.astype(np.float32),
                language=None,
                initial_prompt=EGYPTIAN_BILINGUAL_STT_PROMPT,
                vad_filter=False,
                beam_size=1,
            )
            self._whisper_last_used = time.monotonic()
            return " ".join(seg.text.strip() for seg in segments if getattr(seg, "text", "").strip()).strip()
        except Exception:
            return ""

    def _transcribe_local_vosk(self, cleaned_audio: np.ndarray, sample_rate: int = 16000) -> str:
        model = self._local_model_provider() if self._local_model_provider else None
        if model is None or sample_rate != 16000:
            return ""
        try:
            from vosk import KaldiRecognizer

            rec = KaldiRecognizer(model, 16000)
            pcm16 = (np.clip(cleaned_audio.flatten(), -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
            rec.AcceptWaveform(pcm16)
            res = json.loads(rec.FinalResult())
            return str(res.get("text", "")).strip()
        except Exception:
            return ""

    async def _transcribe_gemini(self, wav_bytes: bytes, settings: SoonySettings) -> str:
        client = self._get_gemini_client(settings.gemini_api_key)
        prompt = (
            "انسخ الكلام المسموع في هذا الملف الصوتي بدقة تامة وحرفية دون أي إضافات أو إجابة أو شرح. "
            "المتحدث قد يتكلم باللهجة المصرية القاهرية مخلوطة بمصطلحات إنجليزية وتقنية "
            "(مثل: سوني، Soony، المصري، الإنجليزي، ويندوز، جيت هاب، بايثون، جوجل كروم، وورد، إكسيل، باورشيل، إنستابوكس، Windows، GitHub، Python، API، VS Code) "
            "أو بأي لغة عالمية أخرى (العربية، الإنجليزية، الفرنسية، الإسبانية، الألمانية، التركية...). "
            "اكتب الكلمات الإنجليزية كما نُطقت بالإنجليزية والعربية كما نُطقت بدون ترجمة ولا تأليف ولا كتابة عبارات مثل «شكراً لمشاهدتكم» أو «اشترك بالقناة». "
            "إذا كان التسجيل صمتاً أو همهمة أو ضوضاء مروحة أو نقرة كيبورد بدون كلام بشري واضح، أعد نصاً فارغاً تماماً."
        )
        for model_id in (
            "gemini-3.5-transcribe",
            settings.gemini_fast_model,
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
        ):
            try:
                resp = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model_id,
                        contents=[
                            types.Part.from_text(text=prompt),
                            types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"),
                        ],
                        config=types.GenerateContentConfig(temperature=0.0),
                    ),
                    timeout=10.0,
                )
                return (resp.text or "").strip()
            except Exception:
                continue
        raise RuntimeError("All Gemini STT models unavailable")

    async def _transcribe_groq(self, wav_bytes: bytes, settings: SoonySettings) -> str:
        async with httpx.AsyncClient(timeout=18.0) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.groq_api_key.strip()}"},
                files={"file": ("speech.wav", wav_bytes, "audio/wav")},
                data={
                    "model": settings.groq_stt_model,
                    "prompt": EGYPTIAN_BILINGUAL_STT_PROMPT,
                    "response_format": "verbose_json",
                    "temperature": "0",
                },
            )
            resp.raise_for_status()
            return _extract_groq_transcript(resp.json())
