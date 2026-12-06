from __future__ import annotations

import asyncio
import io
import json
import wave
from typing import Any, Callable

import httpx
import numpy as np
from google import genai
from google.genai import types

from config import SoonySettings, get_data_dir
from logging_hub import EventHub

HALLUCINATION_PHRASES = (
    "سوني، soony.",
    "ترجمة",
    "اشتركوا",
    "شكرا للمشاهدة",
    "شكراً للمشاهدة",
    "thank you for watching",
    "[صمت]",
    "[ضوضاء]",
    '""',
    "''",
)


def preprocess_speech_audio(
    audio_f32: np.ndarray,
    sample_rate: int = 16000,
    noisy_room: bool = False,
) -> tuple[np.ndarray, bool]:
    """Removes DC hum & low fan rumble (<80Hz), optionally softens room noise, and applies peak AGC."""
    flat = audio_f32.astype(np.float32).flatten()
    if flat.size < int(sample_rate * 0.25):
        return flat, False

    # 1. Remove DC offset
    flat = flat - float(np.mean(flat))

    # 2. First-order 80Hz high-pass filter (alpha ~= 0.968 @ 16kHz)
    alpha = 0.968
    filtered = np.empty_like(flat)
    prev_y = 0.0
    prev_x = float(flat[0])
    filtered[0] = prev_x
    for i in range(1, flat.size):
        x = float(flat[i])
        y = alpha * (prev_y + x - prev_x)
        filtered[i] = y
        prev_y = y
        prev_x = x

    # 2b. Optional crowded/noisy-room soft noise-floor attenuation preserving gentle consonants
    if noisy_room:
        noise_est = float(np.percentile(np.abs(filtered), 25))
        gate = noise_est * 1.12
        if gate > 1e-4:
            mag = np.abs(filtered)
            attenuation = np.where(mag < gate, 0.50, 1.0).astype(np.float32)
            filtered = filtered * attenuation

    rms = float(np.sqrt(float(np.mean(filtered * filtered)) + 1e-12))
    peak = float(np.max(np.abs(filtered)))
    if rms < 0.00035 or peak < 0.0015:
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


def _is_garbage_transcript(text: str) -> bool:
    clean = text.strip().lower()
    if not clean or len(clean) <= 1:
        return True
    return clean in HALLUCINATION_PHRASES or clean.startswith("[صمت") or clean.startswith("[ضوضاء")


class STTEngine:
    """High-accuracy Egyptian Arabic + English STT via Gemini Transcribe, Groq Whisper, and offline Vosk fallback."""

    def __init__(self, hub: EventHub, local_model_provider: Callable[[], Any] | None = None) -> None:
        self.hub = hub
        self._local_model_provider = local_model_provider
        self._gemini_clients: dict[str, genai.Client] = {}
        self._whisper_model: Any = None
        self._whisper_model_name: str = ""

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
                download_root=self._whisper_root(),
            )
            self._whisper_model = m
            self._whisper_model_name = clean
            return {"ok": True, "message": f"تم تنزيل وتفعيل نموذج Whisper المحلي ({clean}) بنجاح!"}
        except Exception as exc:
            return {"ok": False, "message": f"تعذر تنزيل Whisper: {exc}"}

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
                    download_root=self._whisper_root(),
                    local_files_only=True,
                )
                self._whisper_model_name = model_id
            segments, _ = self._whisper_model.transcribe(
                cleaned_audio.astype(np.float32),
                language=None,
                initial_prompt="سوني, Soony.",
                vad_filter=False,
                beam_size=1,
            )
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
            "انسخ الكلام المسموع في هذا الملف الصوتي بدقة تامة بأي لغة منطوقة (العربية/المصرية، الإنجليزية، الفرنسية، الإسبانية، الألمانية، أو أي لغة عالمية أخرى) حرفياً دون أي إضافات أو إجابة. "
            "اسم المساعدة لو ذُكر بالعربية هو «سوني» وبالإنجليزية Soony. "
            "إذا كان التسجيل صمتاً أو ضوضاء أو نقرة كيبورد بدون كلام واضح، أعد نصاً فارغاً تماماً."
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
                    "prompt": "سوني, Soony.",
                    "response_format": "verbose_json",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            segs = payload.get("segments") or []
            if segs:
                avg_no_speech = sum(float(s.get("no_speech_prob", 0.0)) for s in segs) / len(segs)
                avg_logprob = sum(float(s.get("avg_logprob", 0.0)) for s in segs) / len(segs)
                if avg_no_speech > 0.65 or avg_logprob < -1.15:
                    return ""
            return (payload.get("text") or "").strip()
