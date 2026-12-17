from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Iterable

import httpx
from vosk import KaldiRecognizer, Model, SetLogLevel

from logging_hub import EventHub, trim_process_working_set

SetLogLevel(-1)

VOSK_MODEL_NAME = "vosk-model-small-en-us-0.15"
VOSK_MODEL_URL = f"https://alphacephei.com/vosk/models/{VOSK_MODEL_NAME}.zip"


_AR_NORM_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def normalize_wake_text(text: str) -> str:
    clean = re.sub(r"[\u064B-\u065F\u0670]", "", text.lower().translate(_AR_NORM_MAP))
    return re.sub(r"[^\w\u0600-\u06FF\s]", " ", clean).strip()


_AMBIGUOUS_WAKE_WORDS = frozenset({
    "sunny",
    "sonny",
    "sue me",
    "show me",
    "saw me",
    "soon he",
    "saw knee",
    "so knee",
    "su ni",
    "tsunami",
    "samany",
    "sonia",
    "zooni",
    "sauni",
    "soney",
    "soni",
    "soon",
    "so",
    "knee",
    "ni",
    "su",
    "سون",
    "سني",
    "صني",
    "سنى",
    "ثوني",
    "زوني",
    "سو",
    "ني",
})

_STRICT_FULL_WAKE_WORDS = frozenset({
    "سوني",
    "ياسوني",
    "soony",
    "sooni",
    "soonie",
    "suni",
})

_STRICT_FULL_WAKE_PHRASES: tuple[str, ...] = (
    "يا سوني",
    "hey soony",
)

_SONY_CALL_PREFIXES = frozenset({"hey", "hi", "ok", "okay", "ya", "يا"})


def _matches_strict_sony(words: list[str]) -> bool:
    """Allows Vosk English 'sony' ONLY when isolated or preceded by hey/hi/ok/ya within <= 2 words."""
    if not words or len(words) > 2:
        return False
    if len(words) == 1:
        return words[0] == "sony"
    return words[0] in _SONY_CALL_PREFIXES and words[1] == "sony"


def matches_wake_phrase(transcript: str, variants: Iterable[str]) -> bool:
    """Detects ONLY full 'سوني / Soony' forms (never partial words or ambiguous lookalikes like 'sunny')."""
    norm = normalize_wake_text(transcript)
    if not norm:
        return False
    words = norm.split()
    if any(w in _STRICT_FULL_WAKE_WORDS for w in words):
        return True
    if any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", norm) for p in _STRICT_FULL_WAKE_PHRASES):
        return True
    if _matches_strict_sony(words):
        return True
    for variant in variants:
        v = normalize_wake_text(variant)
        if not v or v in _AMBIGUOUS_WAKE_WORDS or len(v) < 4:
            continue
        if v == "sony":
            if _matches_strict_sony(words):
                return True
            continue
        if " " in v:
            if re.search(rf"(?<!\w){re.escape(v)}(?!\w)", norm):
                return True
        elif v in words:
            return True
    return False


_ENGLISH_WAKE_PREFIX_RE = re.compile(r"^(?:hey|hi|hello|ok|okay)\s+(?:soony|sony|sunny|sonny|sooni|suni|soonie|sonia)\b")


def detect_wake_language(text: str) -> str:
    """Returns 'en' ONLY when explicitly woken in English (e.g. 'Hey Soony'); defaults to 'ar' for Arabic/phonetic 'سوني'."""
    norm = normalize_wake_text(text)
    if not norm:
        return "ar"
    if re.search(r"[\u0600-\u06FF]", norm):
        return "ar"
    if _ENGLISH_WAKE_PREFIX_RE.search(norm):
        return "en"
    return "ar"


def _matches_grammar_wake(text: str) -> bool:
    """Legacy helper kept for import compatibility; enforces strict full-name matching only."""
    norm = normalize_wake_text(text)
    if not norm or norm == "unk":
        return False
    clean_words = [w for w in norm.split() if w and w != "unk"]
    joined = " ".join(clean_words)
    if not joined:
        return False
    return matches_wake_phrase(joined, ())


class LocalWakeWordDetector:
    """Ultra-lightweight offline wake-word engine backed by a single Vosk small Kaldi recognizer (~60-90MB RAM)."""

    def __init__(self, models_dir: Path, hub: EventHub) -> None:
        self.models_dir = models_dir
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.hub = hub
        self._model: Model | None = None
        self._recognizer: KaldiRecognizer | None = None
        self._grammar_recognizer: KaldiRecognizer | None = None
        self._downloading = False
        self._active_frames_fed = 0
        self._last_partial_wake: str = ""
        self._partial_wake_streak: int = 0
        self.last_wake_language: str = "ar"

    @property
    def model_path(self) -> Path:
        return self.models_dir / VOSK_MODEL_NAME

    @property
    def is_ready(self) -> bool:
        return self._recognizer is not None

    @property
    def model(self) -> Model | None:
        return self._model

    @property
    def is_downloaded(self) -> bool:
        return self.model_path.exists() and (self.model_path / "am").exists()

    def load_if_available(self) -> bool:
        if self._recognizer is not None:
            return True
        if not self.is_downloaded:
            return False
        try:
            self._model = Model(str(self.model_path))
            self._recognizer = KaldiRecognizer(self._model, 16000)
            self._recognizer.SetWords(False)
            self._grammar_recognizer = None
            trim_process_working_set()
            self.hub.log("system", "wake", "تم تحميل محرك النداء الصوتي المحلي لـ Soony بنجاح")
            return True
        except Exception as exc:
            self.hub.log("warn", "wake", f"تعذر تحميل نموذج النداء المحلي: {exc}")
            return False

    def reset(self) -> None:
        self._active_frames_fed = 0
        self._last_partial_wake = ""
        self._partial_wake_streak = 0
        if self._recognizer is not None:
            try:
                self._recognizer.Reset()
            except Exception:
                pass

    def feed_int16(self, pcm_int16_bytes: bytes, variants: Iterable[str]) -> bool:
        """Feeds 16kHz mono PCM16 bytes through a single Kaldi decoder requiring full stable wake match."""
        if self._recognizer is None:
            return False
        try:
            self._active_frames_fed += 1
            if self._recognizer.AcceptWaveform(pcm_int16_bytes):
                self._last_partial_wake = ""
                self._partial_wake_streak = 0
                text = json.loads(self._recognizer.Result()).get("text", "")
                if text and self._active_frames_fed >= 8 and matches_wake_phrase(text, variants):
                    self.last_wake_language = detect_wake_language(text)
                    self.reset()
                    return True
            elif self._active_frames_fed >= 7 and (self._active_frames_fed % 3) == 0:
                partial = json.loads(self._recognizer.PartialResult()).get("partial", "")
                norm_p = normalize_wake_text(partial)
                p_words = norm_p.split() if norm_p else []
                if norm_p and len(p_words) <= 3 and matches_wake_phrase(partial, variants):
                    if norm_p == self._last_partial_wake:
                        self._partial_wake_streak += 1
                    else:
                        self._last_partial_wake = norm_p
                        self._partial_wake_streak = 1
                    if self._partial_wake_streak >= 2:
                        self.last_wake_language = detect_wake_language(partial)
                        self.reset()
                        return True
                else:
                    self._last_partial_wake = ""
                    self._partial_wake_streak = 0

            # Prevent unbounded Kaldi C++ FST lattice growth during continuous background audio
            if self._active_frames_fed >= 120:
                self.reset()
        except Exception:
            pass
        return False

    def flush_and_reset(self, variants: Iterable[str]) -> bool:
        """Evaluates buffered FinalResult on pause using the single recognizer and always resets clean."""
        if self._recognizer is None:
            self.reset()
            return False
        matched = False
        try:
            text = json.loads(self._recognizer.FinalResult()).get("text", "")
            if text and matches_wake_phrase(text, variants):
                self.last_wake_language = detect_wake_language(text)
                matched = True
        except Exception:
            pass
        self.reset()
        return matched

    async def download_and_load(self) -> dict[str, str | bool]:
        if self.is_downloaded:
            loaded = self.load_if_available()
            return {"ok": loaded, "message": "النموذج موجود ومفعّل بالفعل"}
        if self._downloading:
            return {"ok": False, "message": "جاري التنزيل حالياً..."}

        self._downloading = True
        zip_path = self.models_dir / f"{VOSK_MODEL_NAME}.zip"
        try:
            self.hub.log("system", "wake", "بدأ تنزيل نموذج النداء الصوتي الخفيف (~40 MB)...")
            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                async with client.stream("GET", VOSK_MODEL_URL) as resp:
                    resp.raise_for_status()
                    with zip_path.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(chunk_size=65536):
                            fh.write(chunk)

            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(self.models_dir)
            zip_path.unlink(missing_ok=True)
            loaded = self.load_if_available()
            return {
                "ok": loaded,
                "message": "تم تنزيل وتفعيل محرك النداء الصوتي «Soony» بنجاح!",
            }
        except Exception as exc:
            zip_path.unlink(missing_ok=True)
            self.hub.log("error", "wake", f"فشل تنزيل نموذج النداء الصوتي: {exc}")
            return {"ok": False, "message": f"فشل التنزيل: {exc}"}
        finally:
            self._downloading = False
