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
    "tsunami",
    "samany",
    "sonia",
    "zooni",
    "sauni",
    "soney",
})

_REAL_SOONY_PREFIXES = ("soony", "sooni", "soonie", "suni", "سوني", "صوني", "سونه", "سونة")


def _matches_strict_sony(words: list[str]) -> bool:
    """Allows Vosk English 'sony'/'sunny' when short/standalone or preceded by 'hey'/'ya', never buried in unrelated speech."""
    if "sony" in words:
        return len(words) <= 3 or words[0] in {"sony", "hey", "ya"}
    if "sunny" in words:
        return len(words) <= 2 or (len(words) <= 3 and words[0] in {"hey", "hi", "ok", "okay", "ya"})
    return False


def matches_wake_phrase(transcript: str, variants: Iterable[str]) -> bool:
    """Detects real 'سوني / Soony' forms and strict phonetic equivalents without ambiguous English lookalikes."""
    norm = normalize_wake_text(transcript)
    if not norm:
        return False
    words = norm.split()
    for variant in variants:
        v = normalize_wake_text(variant)
        if not v or v in _AMBIGUOUS_WAKE_WORDS:
            continue
        if v in {"sony", "sunny"}:
            if _matches_strict_sony(words):
                return True
            continue
        if v in words or re.search(rf"(?<!\w){re.escape(v)}(?!\w)", norm):
            return True
        for w in words:
            if len(w) >= 4 and w.startswith(_REAL_SOONY_PREFIXES):
                return True
    for phonetic_phrase in (
        "soony",
        "sooni",
        "soonie",
        "suni",
        "سوني",
        "صوني",
        "سونه",
        "سونة",
        "صونه",
    ):
        if re.search(rf"(?<!\w){re.escape(phonetic_phrase)}(?!\w)", norm):
            return True
    if _matches_strict_sony(words):
        return True
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", norm) for p in ("so knee", "su ni")) and len(words) <= 4


_WAKE_GRAMMAR_TOKENS: tuple[str, ...] = (
    "sony",
    "sunny",
    "so",
    "knee",
    "ni",
    "su",
)

_WAKE_GRAMMAR_DISTRACTORS: tuple[str, ...] = (
    "open",
    "google",
    "chrome",
    "hello",
    "how",
    "are",
    "you",
    "hey",
    "the",
    "a",
    "it",
    "is",
    "to",
    "do",
    "what",
    "why",
    "go",
    "play",
    "stop",
    "yes",
    "no",
    "i",
    "we",
    "they",
    "and",
    "in",
    "on",
    "for",
    "good",
    "okay",
    "ok",
    "today",
    "now",
    "music",
    "time",
    "laptop",
    "please",
    "thank",
    "thanks",
    "here",
    "there",
    "this",
    "that",
    "[unk]",
)

_GRAMMAR_POSITIVE_PHRASES: tuple[str, ...] = (
    "sony",
    "sunny",
    "so knee",
    "su ni",
)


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
    norm = normalize_wake_text(text)
    if not norm or norm == "unk":
        return False
    clean_words = [w for w in norm.split() if w and w != "unk"]
    joined = " ".join(clean_words)
    if not joined:
        return False
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", joined) for p in _GRAMMAR_POSITIVE_PHRASES)


class LocalWakeWordDetector:
    """Ultra-lightweight offline wake-word engine backed by Vosk small model (~60-90MB RAM)."""

    def __init__(self, models_dir: Path, hub: EventHub) -> None:
        self.models_dir = models_dir
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.hub = hub
        self._model: Model | None = None
        self._recognizer: KaldiRecognizer | None = None
        self._grammar_recognizer: KaldiRecognizer | None = None
        self._downloading = False
        self._active_frames_fed = 0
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
            try:
                grammar_json = json.dumps(list(_WAKE_GRAMMAR_TOKENS) + list(_WAKE_GRAMMAR_DISTRACTORS))
                self._grammar_recognizer = KaldiRecognizer(self._model, 16000, grammar_json)
            except Exception:
                self._grammar_recognizer = None
            trim_process_working_set()
            self.hub.log("system", "wake", "تم تحميل محرك النداء الصوتي المحلي لـ Soony بنجاح")
            return True
        except Exception as exc:
            self.hub.log("warn", "wake", f"تعذر تحميل نموذج النداء المحلي: {exc}")
            return False

    def reset(self) -> None:
        self._active_frames_fed = 0
        for rec in (self._recognizer, self._grammar_recognizer):
            if rec is not None:
                try:
                    rec.Reset()
                except Exception:
                    pass

    def _feed_single_recognizer(self, rec: KaldiRecognizer, pcm_bytes: bytes, *, check_partial: bool) -> str:
        if rec.AcceptWaveform(pcm_bytes):
            return json.loads(rec.Result()).get("text", "")
        if check_partial:
            return json.loads(rec.PartialResult()).get("partial", "")
        return ""

    def feed_int16(self, pcm_int16_bytes: bytes, variants: Iterable[str]) -> bool:
        """Feeds 16kHz mono PCM16 bytes through full + constrained phonetic Kaldi decoders."""
        if self._recognizer is None:
            return False
        try:
            self._active_frames_fed += 1
            # Check partial wake hits promptly (>=5 frames / ~150ms) for instant "سوني" response
            check_partial = self._active_frames_fed >= 5 and (self._active_frames_fed % 2) == 0
            text = self._feed_single_recognizer(self._recognizer, pcm_int16_bytes, check_partial=check_partial)
            gram_text = (
                self._feed_single_recognizer(self._grammar_recognizer, pcm_int16_bytes, check_partial=check_partial)
                if self._grammar_recognizer is not None
                else ""
            )

            if text and matches_wake_phrase(text, variants):
                self.last_wake_language = detect_wake_language(text)
                self.reset()
                return True
            if gram_text and _matches_grammar_wake(gram_text):
                self.last_wake_language = detect_wake_language(gram_text)
                self.reset()
                return True

            # Prevent unbounded Kaldi C++ FST lattice growth during continuous background audio
            if self._active_frames_fed >= 200:
                self.reset()
        except Exception:
            pass
        return False

    def flush_and_reset(self, variants: Iterable[str]) -> bool:
        """Evaluates buffered FinalResult on pause across both decoders and always resets clean."""
        self._active_frames_fed = 0
        if self._recognizer is None:
            return False
        matched = False
        try:
            text = json.loads(self._recognizer.FinalResult()).get("text", "")
            if text and matches_wake_phrase(text, variants):
                self.last_wake_language = detect_wake_language(text)
                matched = True
            if not matched and self._grammar_recognizer is not None:
                g_text = json.loads(self._grammar_recognizer.FinalResult()).get("text", "")
                if g_text and _matches_grammar_wake(g_text):
                    self.last_wake_language = detect_wake_language(g_text)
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
