from __future__ import annotations

import re
from dataclasses import dataclass

# Mirrors audio.manager._ARABIC_DIACRITICS_RE (backend/audio/manager.py).
# NOTE: this normalizer intentionally mirrors _normalize_ar; it does NOT import
# audio.manager because that module pulls heavy audio dependencies (sounddevice,
# silero onnx, etc.) and would risk an import cycle.
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")

def _normalize_ar(text: str) -> str:
    """Mirror of audio.manager._normalize_ar (see note above)."""
    clean = _ARABIC_DIACRITICS_RE.sub("", str(text or "").strip().lower())
    return clean.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")


# Arabic/English token sets (pre-normalized to match _tokens()).
EXPLICIT_SEARCH_TOKENS = {
    _normalize_ar(t)
    for t in (
        "ابحث", "ابحثي", "ابحثلي", "دور", "دوّر", "قوليلي", "اتأكد", "تأكد", "الاتصال",
        "search", "web", "google", "look", "up", "check",
    )
}
LIVE_CURRENT_TOKENS = {
    _normalize_ar(t)
    for t in (
        "دلوقتي", "الآن", "النهاردة", "اليوم", "بكرة", "أحدث", "ادر", "آخر", "الأخبار", "أخبار",
        "سعر", "الدولار", "الطقس", "نتيجة", "المباراة", "مباراة", "بورصة",
        "سهم", "weather", "news", "latest", "current", "right", "now", "today",
        "score", "stock", "exchange", "rate",
    )
}

# Bare interrogatives must never trigger on their own.
_BARE_INTERROGATIVES = {_normalize_ar(t) for t in ("مين", "إيه", "امتى", "فين", "كام", "كيف")}

# Local device/app/file/window/screen commands and other non-search categories.
_LOCAL_COMMAND_TOKENS = {
    _normalize_ar(t)
    for t in (
        "افتح", "اقفل", "الملف", "الفولدر", "الشاشة", "التطبيق", "الكيبورد",
        "الماوس", "كود", "معادلة", "ترجمة", "قصة",
    )
}


@dataclass(frozen=True)
class SearchDecision:
    allowed: bool
    fact_check: bool
    reason: str


def _tokens(text: str) -> list[str]:
    norm = _normalize_ar(text)
    return [t for t in re.split(r"[^0-9A-Za-z\u0621-\u064A]+", norm) if t]


def _is_checkable_assertion(text: str) -> bool:
    norm = _normalize_ar(text)
    if "هل ده صح" in norm:
        return True
    if norm.startswith("هو فعلاً") or norm.startswith("هو صح"):
        return True
    tokens = set(_tokens(text))
    if "هل" in tokens and "صح" in tokens:
        return True
    return False


def decide_search(text: str) -> SearchDecision:
    """Pure, deterministic, side-effect-free search decision."""
    tokens = _tokens(text)
    token_set = set(tokens)

    if _is_checkable_assertion(text):
        return SearchDecision(True, True, "checkable claim asserted")

    explicit = token_set & EXPLICIT_SEARCH_TOKENS
    live = token_set & LIVE_CURRENT_TOKENS

    if explicit or live:
        return SearchDecision(True, False, "explicit search intent or live factual signal")

    if token_set & _BARE_INTERROGATIVES:
        return SearchDecision(False, False, "bare interrogative without search intent")

    local = token_set & _LOCAL_COMMAND_TOKENS
    if local:
        return SearchDecision(False, False, "local command or other non-search category")

    return SearchDecision(False, False, "no search or live factual signal")
