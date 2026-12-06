from __future__ import annotations

from dataclasses import dataclass
import re


_MULTI_PAGE_OR_SLIDE_RE = re.compile(
    r"\b\d{1,3}\s*(?:صفحة|صفحه|صفحات|ورقة|ورقه|ورق|شرائح|شريحة|سلايد|سلايدات|pages?|slides?)\b",
    re.IGNORECASE,
)
_MULTI_STEP_CLAUSE_RE = re.compile(
    r"(?:وبعدين|بعد كده|\sثم\s|\band then\b|\bafter that\b)",
    re.IGNORECASE,
)
_ACTION_OR_RESEARCH_RE = re.compile(
    r"(?:^|[\s،,.!؟?])(?:حم[ّ]?ل(?:ي|لي|لنا)?|نز[ّ]?ل(?:ي|لي|لنا)?|ثب[ّ]?ت(?:ي|لي|لنا)?|سط[ّ]?ب(?:ي|لي|لنا)?|ارسم(?:ي|لي|لنا)?|ولّ?د(?:لي|لنا)|ولّدي|ولدي\s+(?:صورة|رسم)|ولد)(?=[\s،,.!؟?]|$)",
    re.IGNORECASE,
)
_MEDIA_OR_SYSTEM_ACTION_RE = re.compile(
    r"(?:\bvideo\b|\bram\b|\bweather\b|فيديو|فيلم\s+قصير|شيت\s+(?:اكسيل|إكسيل|اكسل|إكسل)|(?:ال)?(?:اكسيل|إكسيل)|كنترول\s+بيدج|الت\s+تاب|اضغط\s+انتر|ctrl\+page(?:down|up)|alt\+tab|وطي\s+الصوت|علي\s+الصوت|اقفل\s+الصوت|اكتم\s+الصوت|الرامات|سحب\s+الرام|درجة\s+الحرارة|الطقس)",
    re.IGNORECASE,
)


DEEP_KEYWORDS = (
    "حلل",
    "تحليل",
    "برمج",
    "كود",
    "صلح",
    "صلّح",
    "صمم",
    "خطط",
    "خطة",
    "قارن",
    "مقارنة",
    "افتح",
    "اكتب في",
    "اكتبي في",
    "شغل",
    "نظم",
    "رتب",
    "اعمل صورة",
    "اعملي صورة",
    "اعمل موقع",
    "اعملي موقع",
    "اعمل تطبيق",
    "اعملي تطبيق",
    "اعمل سكربت",
    "اعملي سكربت",
    "تقرير مفصل",
    "ورقة بحث",
    "بحث مفصل",
    "بحث شامل",
    "بحث عميق",
    "عرض تقديمي",
    "باوربوينت",
    "بوربوينت",
    "powerpoint",
    "create presentation",
    "generate image",
    "create image",
    "generate video",
    "create video",
    "deep research",
    "research report",
    "research paper",
    "fix bug",
    "fix the",
    "build a",
    "implement",
    "automate",
    "download",
    "install",
    "scrape",
    "word",
    "excel",
    "google sheets",
    "google docs",
    "powershell",
    "terminal",
    "script",
    "refactor",
    "debug",
    "architecture",
    "```",
    "traceback",
    "exception",
)

BALANCED_KEYWORDS = (
    "لخص",
    "تلخيص",
    "اشرح",
    "شرح",
    "ترجم",
    "ترجمة",
    "اكتب",
    "رد على",
    "ساعدني",
    "الشاشة",
    "مذكرة",
    "ملاحظة",
    "مهمة",
    "جدول",
    "summarize",
    "explain",
    "translate",
    "screen",
)


@dataclass
class SpeedDecision:
    tier: str  # fast | balanced | deep
    reason: str


def classify_complexity(
    prompt: str,
    has_image: bool = False,
    mode_override: str = "auto",
    history_len: int = 0,
) -> SpeedDecision:
    """Routes each query across 3 speeds (fast, balanced, deep) based on task complexity."""
    if mode_override in {"fast", "balanced", "deep"}:
        return SpeedDecision(tier=mode_override, reason=f"تم الاختيار يدوياً ({mode_override})")

    clean = prompt.strip()
    low = clean.lower()

    if (
        len(clean) > 260
        or any(k in low for k in DEEP_KEYWORDS)
        or _MULTI_PAGE_OR_SLIDE_RE.search(clean)
        or _ACTION_OR_RESEARCH_RE.search(clean)
        or _MEDIA_OR_SYSTEM_ACTION_RE.search(clean)
        or (len(clean) > 140 and _MULTI_STEP_CLAUSE_RE.search(clean))
    ):
        return SpeedDecision(tier="deep", reason="مهمة تحليلية/برمجية أو أمر معقد")

    if (
        len(clean) <= 135
        and history_len <= 10
        and not any(k in low for k in BALANCED_KEYWORDS)
    ):
        return SpeedDecision(
            tier="fast",
            reason="رد فوري ذكي بالصورة" if has_image else "سؤال سريع وخفيف",
        )

    return SpeedDecision(
        tier="balanced",
        reason="مهمة متوسطة أو تلخيص للشاشة" if has_image else "محادثة متوازنة",
    )
