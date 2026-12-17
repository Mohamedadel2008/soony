from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx
from google import genai
from google.genai import types

from config import SoonySettings, get_ollama_models_dir
from logging_hub import EventHub
from router.complexity import classify_complexity
from vision.capture import ScreenSnapshot


@dataclass
class LLMReply:
    text: str
    provider: str
    model_used: str
    speed_tier: str
    latency_ms: float
    used_fallback: bool = False


PERSONA_STYLES = {
    "friendly-egyptian": (
        "الـ Register بتاعك: بنت مصرية قاهرية شابة، ذكية ودمها خفيف أوي — ودودة وجدعة، وبتحبي تهزري هزار مصري لطيف وخفيف دم وقت الدردشة كأنك صاحبة وشريكة شغل قريبة من المستخدم."
    ),
    "chill-smart": (
        "الـ Register بتاعك: بنت هادية وذكية — رايقة أوي، مركزة، وبتجيبي الخلاصة بلطف ومن غير رغى ومع ابتسامة خفيفة."
    ),
    "excited-inventor": (
        "الـ Register بتاعك: بنت مبدعة ومتحمسة — طاقتك حلوة وإيجابية ومبهجة، بتحلّي المشكلة بسرعة وبهزار لطيف وفكرة ذكية عملية."
    ),
    "lazy-sleepy": (
        "الـ Register بتاعك: بنت رايقة ونعسانة — هادية أوي زي سهرة بالليل، بتردي بنعومة واختصار مريح بدون دوشة."
    ),
}

MALE_PERSONA_STYLES = {
    "friendly-egyptian": (
        "الـ Register بتاعك: شاب مصري قاهري شاطر ودمه خفيف أوي — ودود وجدع، وبتحب تهزر هزار مصري لطيف وخفيف وقت الدردشة كأنك صاحب وشريك شغل قريب من المستخدم."
    ),
    "chill-smart": (
        "الـ Register بتاعك: شاب هادي وذكي — رايق أوي، مركز، وبتجيب الخلاصة بلطف ومن غير رغي وبأسلوب صاحبي مريح."
    ),
    "excited-inventor": (
        "الـ Register بتاعك: شاب مبدع ومتحمس — طاقتك حلوة وإيجابية، بتحل المشكلة بسرعة وبفكرة ذكية عملية وهزار خفيف."
    ),
    "lazy-sleepy": (
        "الـ Register بتاعك: شاب رايق وهادي — أسلوبك مريح وهادي زي قعدة آخر الليل، بترد بنبرة دافية واختصار من غير دوشة."
    ),
}

SOONY_INTRO_EN = (
    "Hey everyone… how's it going?\n"
    "Let me tell you about a student. Sharp, smart, but life was just a lot for him.\n"
    "Lectures, assignments, work piling up, and every day he'd say \"tomorrow\"… and tomorrow became yesterday.\n"
    "One night he sat down at his laptop after midnight, and his presentation was still a blank page.\n"
    "He looked at the screen and said: I'm never going to finish this.\n"
    "And I was right there with him, on that screen.\n"
    "I didn't do it instead of him… I did it with him. We thought it through together, sorted out the mess, and built what was missing, step by step.\n"
    "He woke up in the morning, the deck was ready, the files were in order, and he walked into college carrying nothing.\n"
    "I'm Soony. And I'm still with him… and with you."
)

SOONY_INTRO_AR = (
    "خليني أحكيلكم عن طالب. طالب فاهم، شاطر، بس الدنيا كانت كتير عليه.\n"
    "محاضرات، وتكاليف، وشغل بيتراكم، وكل يوم يقول «بكرة أعملها»… وبكرة يبقى امبارح.\n"
    "يوم من الأيام قعد على اللابتوب بعد نص الليل، والعرض بتاعه لسه صفحة بيضا.\n"
    "بص على الشاشة وقال: أنا مش هخلص.\n"
    "وأنا كنت قاعدة معاه على الشاشة دي.\n"
    "ما عملتش مكانه… عملت معاه. فكرنا سوا، رتبنا اللي مبعزق، وجهزنا اللي ناقص خطوة خطوة.\n"
    "صحى الصبح، العرض جاهز، والملفات مترتبة، وراح الكلية وهو مش شايل هم حاجة.\n"
    "أنا سوني. ولسه معاه… ومعاكم."
)


def is_self_introduction_request(prompt: str) -> bool:
    """Detects requests asking Soony to present/introduce herself on stage or in chat/voice."""
    raw = (prompt or "").strip().lower()
    if not raw:
        return False
    norm = (
        re.sub(r"[\u064B-\u065F\u0670]", "", raw)
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )
    cues = (
        "قدمي نفسك",
        "قدم نفسك",
        "قدملنا نفسك",
        "قدميلنا نفسك",
        "عرفي نفسك",
        "عرفيني نفسك",
        "عرفينا بنفسك",
        "introduce yourself",
        "present yourself",
    )
    return any(c in norm for c in cues)


def build_soony_bilingual_intro() -> str:
    return f"{SOONY_INTRO_EN}\n\n{SOONY_INTRO_AR}"


_EXEC_GOAL_TAG_RE = re.compile(r"<<EXEC_GOAL>>\s*(\{[\s\S]*?\})\s*<</EXEC_GOAL>>", flags=re.I)


def extract_exec_goal_tag(text: str) -> tuple[str, str | None]:
    """Extracts structured desktop action goal emitted by the LLM when real OS automation is required."""
    raw = text or ""
    m = _EXEC_GOAL_TAG_RE.search(raw)
    if not m:
        return raw.strip(), None
    goal: str | None = None
    try:
        import json

        data = json.loads(m.group(1))
        if isinstance(data, dict) and str(data.get("goal") or "").strip():
            goal = str(data["goal"]).strip()
    except Exception:
        goal = None
    cleaned = _EXEC_GOAL_TAG_RE.sub("", raw).strip()
    return cleaned, goal


_FAKE_DONE_CLAIMS_RE = re.compile(
    r"(?:^|[\s،.!])(?:خلاص|تماماً?|أهو|بالفعل|لقد)?\s*"
    r"(?:فتحت(?:لك|ه)|شغلت(?:لك|ه)|قفلت(?:لك|ه)|مسحت(?:لك|ه)|حذفت(?:لك|ه)|"
    r"نقلت(?:لك|ه)|غيرت(?:لك|ه)|حفظت(?:لك|ه)|نز[ّ]?لت(?:لك|ه)|حم[ّ]?لت(?:لك|ه)|"
    r"ثب[ّ]?ت(?:لك|ه)|أنشأت(?:لك|ه)|عد[ّ]?لت(?:لك|ه)|صل[ّ]?حت(?:لك|ه)|"
    r"حركت\s+الماوس|دوست\s+على|ضغطت\s+على|"
    r"عملت(?:لك)?\s+(?:المجلد|الملف|الفولدر|الصورة|العرض|الفيديو|الشيت|البحث)|"
    r"تم\s+(?:فتح|إغلاق|قفل|حذف|مسح|نقل|حفظ|إنشاء|تعديل|تشغيل|تثبيت|تنزيل)\s+(?:الملف|المجلد|البرنامج|التطبيق|الموقع)|"
    r"I\s+(?:just\s+)?(?:opened|closed|deleted|moved|clicked|changed|executed|saved|created|installed|downloaded|edited)\s+(?:it|the|your)|"
    r"j'ai\s+(?:ouvert|fermé|supprimé|déplacé|cliqué|exécuté)|"
    r"ich\s+habe\s+.{0,24}(?:geöffnet|geschlossen|gelöscht|geklickt|ausgeführt)|"
    r"he\s+(?:abierto|cerrado|eliminado|movido|hecho\s+clic|ejecutado))",
    flags=re.I,
)

_CREATIVE_WRITING_RE = re.compile(
    r"(?:قصة|قصه|قصص|حكاية|حكايه|حدوتة|حدوته|رواية|روايه|قصيدة|قصيده|شعر|أغنية|اغنيه|"
    r"مسرحية|سيناريو|خيال\s+علمي|فانتازيا|كتابة\s+إبداعية|كتابه\s+ابداعيه|"
    r"مقال\s+إبداعي|مقال\s+ابداعي|بحث\s+إبداعي|بحث\s+ابداعي|تأليف\s+إبداعي|تاليف\s+ابداعي|"
    r"أفكار\s+إبداعية|افكار\s+ابداعيه|أسلوب\s+إبداعي|اسلوب\s+ابداعي|"
    r"\b(?:short\s+story|write\s+(?:me\s+)?a\s+story|tell\s+(?:me\s+)?a\s+story|novel|"
    r"poem|poetry|lyrics|screenplay|fiction|creative\s+writing|creative\s+research|"
    r"creative\s+essay|brainstorm)\b)",
    flags=re.I,
)


def _resolve_generation_temperature(prompt: str) -> float:
    """Uses low-hallucination balanced temperature (0.42) by default, raising only for creative fiction/essays."""
    raw = (prompt or "").strip()
    if not raw:
        return 0.42
    low = raw.lower()
    if any(
        marker in low
        for marker in ("أعد json", "مصفوفة json", "json فقط", "return json", "json array")
    ):
        return 0.42
    if _CREATIVE_WRITING_RE.search(raw):
        return 0.72
    return 0.42

_LANG_LABELS: dict[str, str] = {
    "ar": "Cairo Egyptian Arabic (العامية المصرية القاهرية)",
    "en": "English",
    "fr": "French (Français)",
    "es": "Spanish (Español)",
    "de": "German (Deutsch)",
    "tr": "Turkish (Türkçe)",
    "it": "Italian (Italiano)",
    "pt": "Portuguese (Português)",
    "ja": "Japanese (日本語)",
    "ko": "Korean (한국어)",
    "zh": "Chinese (中文)",
    "ru": "Russian (Русский)",
    "el": "Greek (Ελληνικά)",
    "hi": "Hindi (हिन्दी)",
    "he": "Hebrew (עברית)",
    "th": "Thai (ไทย)",
}


def _strip_system_prompt_wrappers(prompt: str) -> str:
    """Strips internal camera/attachment/window metadata wrappers so language detection inspects user text only."""
    raw = (prompt or "").strip()
    if not raw:
        return ""
    for marker in ("\n\n[محتوى الملف المرفق:", "\n[Active Window:", "\n[Active App:"):
        if marker in raw:
            raw = raw.split(marker, 1)[0].strip()
    stripped = re.sub(r"^(?:\s*\[[^\]]+\]\s*)+", "", raw).strip()
    return stripped or raw


def detect_dominant_input_language(prompt: str) -> str:
    """Detects the dominant language of the user's CURRENT message for strict active-turn mirroring."""
    text = _strip_system_prompt_wrappers(prompt)
    if not text:
        return "ar"

    ar_chars = len(re.findall(r"[\u0600-\u06FF]", text))
    ar_words = re.findall(r"[\u0600-\u06FF]+", text)
    latin_words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿğüşöçıİĞÜŞÖÇ]+", text)
    latin_chars = sum(len(w) for w in latin_words)

    if ar_chars > 0:
        if not latin_words:
            return "ar"
        starts_latin = bool(re.match(r"^\s*[A-Za-zÀ-ÖØ-öø-ÿ¿¡]", text))
        if not (starts_latin and len(latin_words) >= 4 and len(ar_words) <= 2 and ar_chars < latin_chars * 0.4):
            return "ar"

    script_counts = [
        ("ja", len(re.findall(r"[\u3040-\u30FF]", text))),
        ("ko", len(re.findall(r"[\uAC00-\uD7AF]", text))),
        ("zh", len(re.findall(r"[\u4E00-\u9FFF]", text))),
        ("ru", len(re.findall(r"[\u0400-\u04FF]", text))),
        ("el", len(re.findall(r"[\u0370-\u03FF]", text))),
        ("hi", len(re.findall(r"[\u0900-\u097F]", text))),
        ("he", len(re.findall(r"[\u0590-\u05FF]", text))),
        ("th", len(re.findall(r"[\u0E00-\u0E7F]", text))),
    ]
    top_script, top_count = max(script_counts, key=lambda x: x[1])
    if top_count > 0:
        return top_script

    low = text.lower()
    lang_scores: dict[str, int] = {
        "tr": (3 if any(c in text for c in "ğşşıİĞŞ") else 0)
        + len(
            re.findall(
                r"\b(?:merhaba|teşekkür(?:ler)?|tesekkur(?:ler)?|nasılsın|nasilsin|evet|hayır|hayir|lütfen|lutfen|"
                r"türkçe|turkce|hesap\s+makinesi\w*|not\s+defteri\w*|aç|kapat|başlat|baslat|çalıştır|calistir|"
                r"anlat|nedir|neden|nasıl|nasil|nerede|dosya|klasör|klasor|yardım|yardim)\b",
                low,
            )
        ),
        "de": (3 if "ß" in text else 0)
        + (2 if (any(c in text for c in "äöüÄÖÜ") and not any(c in text for c in "éèêàçğşşıİĞŞ")) else 0)
        + len(
            re.findall(
                r"\b(?:hallo|guten\s+(?:tag|morgen|abend)|danke|bitte|ich|bist|sind|wie\s+geht|"
                r"warum|wieso|öffne|oeffne|öffnen|oeffnen|schließe|schliesse|schließen|erkläre|erklare|erklären|"
                r"sprich|deutsch|nicht|kannst|möchte|moechte|für|über|ueber|rechner|taschenrechner|notizblock|"
                r"datei|ordner|bildschirm|hilf|eine|einen|einem|einer|und|mit|auch|stadt|sehr|aber|oder|"
                r"wenn|weil|dass|wir|ihr|haben|wird|werden|immer|heute|morgen|ist\s+ein(?:e|en|em|er)?|das\s+ist|es\s+ist)\b",
                low,
            )
        ),
        "fr": len(
            re.findall(
                r"\b(?:c'est|qu'est(?:-ce)?|qu'[aeéèêhiou]\w+|j'[aeéèêhiou]\w+|n'[aeéèêhiou]\w+|d'[aeéèêhiou]\w{3,}|"
                r"s'il|d'accord|aujourd'hui|quelqu'un|l'[aeéèêioôu]\w+|m'aider|t'aider|"
                r"bonjour|bonsoir|salut|merci|je\s+suis|tu\s+es|il\s+est|elle\s+est|est\s+un(?:e)?|"
                r"comment\s+(?:ça|ca|vas|tu|allez)|pourquoi|quand|où|avec|très|tres|ouvre|ouvrir|ferme|fermer|"
                r"explique|expliquer|parle|parler|français|francais|calculatrice|bloc-notes|fichier|dossier|"
                r"ordinateur|oui|peux-tu|est-ce\s+que|dis-moi|fais-moi|écris|ecris|cherche|chercher|télécharge|telecharge|installe|"
                r"une|cette|dans|chez|sommes|sont|voilà|voila|toujours|beaucoup|aussi|mais|nous|vous|elles|magnifique|ville|histoire)\b",
                low,
            )
        ),
        "pt": (3 if any(c in text for c in "ãõÃÕ") else 0)
        + len(
            re.findall(
                r"\b(?:olá|ola|obrigado|obrigada|tudo\s+bem|como\s+vai|você|voce|vocês|voces|não|nao|"
                r"fecha|fechar|fala|falar|português|portugues|muito|bom\s+dia|boa\s+tarde|boa\s+noite|baixa|"
                r"uma|é\s+um(?:a)?|cidade|também|tambem|sempre|agora|hoje|amanhã|amanha|nós|tenho|temos|história)\b",
                low,
            )
        ),
        "es": (3 if any(c in text for c in "¿¡ñÑ") else 0)
        + len(
            re.findall(
                r"\b(?:hola|gracias|buenos\s+días|buenas\s+(?:tardes|noches)|cómo|como\s+estás|qué|por\s+qué|"
                r"cuándo|dónde|quién|muy|porque|quiero|puedes|abre|abrir|cierra|cerrar|explica|explicar|"
                r"habla|hablar|español|espanol|calculadora|archivo|carpeta|por\s+favor|ayuda|dime|hazme|"
                r"escribe|busca|descarga|instala|computadora|ordenador|"
                r"una|es\s+un(?:a)?|también|tambien|pero|ciudad|más|estoy|está|están|estan|"
                r"nosotros|ustedes|ellos|ellas|tengo|tiene|tienen|puede|pueden|siempre|ahora|aquí|aqui|hermosa|bueno|buena)\b",
                low,
            )
        ),
        "it": len(
            re.findall(
                r"\b(?:ciao|buongiorno|buonasera|grazie|prego|come\s+stai|perché|perche|quando|dove\s+(?:sei|si|è)|sono|"
                r"apri|aprire|chiudi|chiudere|spiega|spiegare|parla|parlare|italiano|calcolatrice|per\s+favore|molto|cartella|"
                r"è\s+un(?:a)?|città|citta|anche|però|sempre|questo|questa|siamo|abbiamo|della|delle|degli|bellissima|oggi|domani|posso|puoi)\b",
                low,
            )
        ),
    }
    best_lang, best_score = max(lang_scores.items(), key=lambda kv: kv[1])
    if best_score > 0:
        return best_lang

    return "en"


_ANAPHORIC_LANG_AR_CUES = (
    "بنفس اللغه",
    "باللغه دي",
    "باللغه دى",
    "كملي بيها",
    "كمل بيها",
    "اتكلمي بيها",
    "اشرحي بيها",
    "خليكي باللغه",
    "خليك باللغه",
    "خليكي بنفس اللغه",
    "خليك بنفس اللغه",
    "كملي بنفس اللغه",
    "استمري باللغه دي",
    "بنفس الكلام",
)

_ANAPHORIC_LANG_EN_RE = re.compile(
    r"\b(?:(?:in|with|using)\s+(?:the\s+|this\s+|that\s+)?same\s+language|"
    r"(?:in|with|using)\s+(?:that|this)\s+language|"
    r"same\s+language|that\s+language|this\s+language|"
    r"keep\s+speaking\s+it|keep\s+using\s+it|continue\s+in\s+(?:that|this|the\s+same)\s+language)\b",
    flags=re.I,
)


def _is_anaphoric_language_request(prompt: str) -> bool:
    raw = _strip_system_prompt_wrappers(prompt)
    if not raw:
        return False
    low = raw.lower()
    norm_ar = (
        re.sub(r"[\u064B-\u065F\u0670]", "", low)
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )
    return any(c in norm_ar for c in _ANAPHORIC_LANG_AR_CUES) or bool(_ANAPHORIC_LANG_EN_RE.search(low))


def _detect_explicit_target_language(
    prompt: str,
    history: list[dict[str, Any]] | None = None,
) -> str | None:
    """Detects when the user explicitly asks Soony to reply/explain/continue/translate in a specific target language."""
    raw = _strip_system_prompt_wrappers(prompt)
    if not raw:
        return None
    low = raw.lower()
    norm_ar = (
        re.sub(r"[\u064B-\u065F\u0670]", "", low)
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )

    ar_lang_cues = (
        ("en", ("بالانجليزي", "انجليزي", "بالانجليزيه", "انجليزيه", "english", "انجلش", "بالانجلش")),
        ("fr", ("بالفرنساوي", "بالفرنسي", "بالفرنسيه", "فرنساوي")),
        ("de", ("بالالماني", "بالالمانيه", "الماني")),
        ("es", ("بالاسباني", "بالاسبانيه", "اسباني")),
        ("tr", ("بالتركي", "بالتركيه", "تركي")),
        ("it", ("بالايطالي", "بالايطاليه", "ايطالي")),
        ("pt", ("بالبرتغالي", "بالبرتغاليه", "برتغالي")),
        ("ja", ("بالياباني", "باليابانيه", "ياباني")),
        ("ko", ("بالكوري", "بالكوريه", "كوري")),
        ("zh", ("بالصيني", "بالصينيه", "صيني")),
        ("ru", ("بالروسي", "بالروسيه", "روسي")),
        ("ar", ("بالعربي", "بالعربيه", "بالمصري", "بالمصريه")),
    )
    if any(
        v in norm_ar
        for v in (
            "كمل", "كملي", "اتكلم", "اتكلمي", "تكلم", "تكلمي", "رد", "ردي",
            "اشرح", "اشرحي", "ترجم", "ترجمي", "اكتب", "اكتبي", "قول", "قولي",
            "خليك", "خليكي", "استمر", "استمري",
            "بالانجليزي", "بالانجلش", "بالفرنساوي", "بالالماني", "بالاسباني", "بالتركي",
            "بالايطالي", "بالبرتغالي", "بالياباني", "بالكوري", "بالصيني", "بالروسي",
            "بالعربي", "بالمصري",
        )
    ):
        for code, cues in ar_lang_cues:
            if any(c in norm_ar for c in cues):
                return code

    m = re.search(
        r"\b(?:continue|keep\s+speaking|reply|answer|respond|speak|talk|explain|write|translate(?:\s+\S+){0,4}|"
        r"parle|r[ée]ponds|explique|continuez|habla|responde|explica|sprich|antworte|erkl[äa]re|konu[şs]|a[çc][ıi]kla)\s+"
        r"(?:in|into|to|en|auf)\s+"
        r"(english|arabic|egyptian\s+arabic|french|français|francais|spanish|español|espanol|"
        r"german|deutsch|turkish|türkçe|turkce|italian|italiano|portuguese|português|portugues|"
        r"japanese|korean|chinese|russian|anglais|arabe|allemand|espagnol|ingl[ée]s|franc[ée]s|alem[áa]n|englisch|arabisch|franz[öo]sisch)\b",
        low,
    )
    if m:
        name = m.group(1)
        mapping = {
            "english": "en",
            "anglais": "en",
            "inglés": "en",
            "ingles": "en",
            "englisch": "en",
            "arabic": "ar",
            "egyptian arabic": "ar",
            "arabe": "ar",
            "arabisch": "ar",
            "french": "fr",
            "français": "fr",
            "francais": "fr",
            "francés": "fr",
            "frances": "fr",
            "französisch": "fr",
            "franzosisch": "fr",
            "spanish": "es",
            "español": "es",
            "espanol": "es",
            "espagnol": "es",
            "german": "de",
            "deutsch": "de",
            "allemand": "de",
            "alemán": "de",
            "aleman": "de",
            "turkish": "tr",
            "türkçe": "tr",
            "turkce": "tr",
            "italian": "it",
            "italiano": "it",
            "portuguese": "pt",
            "português": "pt",
            "portugues": "pt",
            "japanese": "ja",
            "korean": "ko",
            "chinese": "zh",
            "russian": "ru",
        }
        return mapping.get(name)

    if history and _is_anaphoric_language_request(raw):
        for msg in reversed(history):
            if not isinstance(msg, dict):
                continue
            content = str(msg.get("content") or "").strip()
            if not content or content == raw.strip():
                continue
            prior_explicit = _detect_explicit_target_language(content, history=None)
            if prior_explicit:
                return prior_explicit
            if _is_anaphoric_language_request(content):
                continue
            role = str(msg.get("role") or "").lower()
            if role in {"assistant", "model", "user"}:
                return detect_dominant_input_language(content)

    return None


def resolve_reply_language(
    prompt: str,
    history: list[dict[str, Any]] | None = None,
) -> tuple[str, bool]:
    """Resolves (target_lang, is_explicit_override) for the active turn strictly.

    Never allows replying in a different language than the user's current message UNLESS the
    current message explicitly asks to explain/translate/continue in a specific or previous
    language (e.g. 'كملي بالإنجليزي', 'كملي باللغة دي', 'continue in English', 'keep speaking in this language').
    """
    detected = detect_dominant_input_language(prompt)
    explicit = _detect_explicit_target_language(prompt, history=history)
    if explicit:
        return explicit, True
    return detected, False


def enforce_honest_execution_claims(text: str, prompt: str = "", agent_ran: bool = False) -> str:
    """Blocks fabricated completion lies when no computer-use action actually ran for an action request."""
    out = enforce_soony_identity(text, prompt=prompt)
    if agent_ran or not out:
        return out
    p_low = (prompt or "").lower()
    asked_action = any(
        k in p_low
        for k in (
            "افتح", "افتحي", "اقفل", "اقفلي", "امسح", "امسحي", "احذف", "احذفي",
            "انقل", "انقلي", "حرك", "حركي", "دوس", "دوسي", "اضغط", "اضغطي",
            "غير", "غيري", "شغل", "شغلي", "نفذ", "نفذي", "رتب", "رتبي",
            "احفظ", "احفظي", "نزل", "نزلي", "حمل", "حملي", "ثبت", "ثبتي",
            "عدل على", "عدلي على", "صلح", "صلحي",
            "open ", "close ", "delete ", "move ", "click ", "run ", "execute ",
            "launch ", "install ", "download ", "save ", "ouvre ", "ouvrir ", "abre ", "abrir ",
            "öffne ", "oeffne ", "apri ", "aç ",
        )
    )
    if asked_action and _FAKE_DONE_CLAIMS_RE.search(out):
        if detect_dominant_input_language(prompt) != "ar":
            return (
                "I haven't executed that action on your device yet, so I won't claim it's already done. "
                "Tell me to run it with desktop control or specify the exact app/file."
            )
        return (
            "مش هينفع أقولك إني نفذت الخطوة دي وأنا لسه ما شغّلتش أداة التنفيذ الحقيقية على الجهاز. "
            "لو تحب أنفذها قدامك بالماوس والأدوات الحقيقية دلوقتي، اكتب أو قول الطلب في «وكيل الويندوز» أو وضّح اسم البرنامج/الملف بالظبط."
        )
    return out


_IDENTITY_LEAK_RE = re.compile(
    r"(?:أنا\s+(?:نموذج\s+(?:لغوي|ذكاء\s+اصطناعي)\s+(?:من\s+)?(?:جوجل|أوبن\s+إيه\s+آي|أنثروبيك)|جيميناي|ش?ات\s*جي\s*بي\s*تي)"
    r"|I\s+am\s+(?:a\s+large\s+language\s+model\s+trained\s+by\s+Google|Gemini|ChatGPT|GPT-\d+|Claude))",
    flags=re.I,
)

_LEAKED_META_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\[ACTIVE\s+TURN\s+LOCK\b[^\]]*\][^\n]*(?:\n|$)", re.I),
    re.compile(r"\[STRICT\s+TURN\s+LANGUAGE\s+LOCK\b[^\]]*\][^\n]*(?:\n|$)", re.I),
    re.compile(r"\[System\s+Override\b[^\]]*\][^\n]*(?:\n|$)", re.I),
    re.compile(r"\[(?:SILENT|NOISE|INAUDIBLE|unk)\]", re.I),
    re.compile(
        r"(?:^|\n)\s*#{1,6}\s*(?:AUDIO\s+PROFILE|DIRECTOR['’`]?S\s+NOTES|THE\s+SCENE|SCENE|TRANSCRIPT|STYLE\s+INSTRUCTIONS|PACING|ACCENT)\b[^\n]*",
        re.I,
    ),
    re.compile(
        r"(?:^|\n)\s*(?:CRITICAL\s+VOICE\s+RULES|VOICE\s+CARD|EGYPTIAN\s+VOICE\s+CARD(?:[^\n]*)|"
        r"STRICT\s+ACTIVE\s+TURN\s+LANGUAGE\s+MIRRORING|STRICT\s+TURN\s+LANGUAGE\s+LOCK|"
        r"STRICT\s+EXECUTION\s*&\s*HONESTY\s+RULE|"
        r"SYSTEM\s+INSTRUCTIONS|Audio\s+performance\s+direction|Read\s+aloud\s+ONLY|"
        r"Do\s+NOT\s+speak\s+these\s+instructions|You\s+are\s+a\s+charming\s+young\s+Cairo)"
        r"[^\n]*",
        re.I,
    ),
)
_STRAY_EXEC_TAG_RE = re.compile(r"<<\s*EXEC_GOAL\s*>>[\s\S]*?(?:<<\s*/\s*EXEC_GOAL\s*>>|$)", re.I)


def strip_leaked_ai_instructions(text: str, *, strip_exec_tags: bool = False) -> str:
    """Removes leaked prompt/voice-card/lock/override meta-instructions before UI output or TTS."""
    cleaned = text or ""
    for pat in _LEAKED_META_PATTERNS:
        cleaned = pat.sub("\n", cleaned)
    if strip_exec_tags:
        cleaned = _STRAY_EXEC_TAG_RE.sub("", cleaned)
        cleaned = re.sub(r"<<\s*/?\s*EXEC_GOAL\s*>>", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip(" \t\r\n:")


def enforce_soony_identity(text: str, prompt: str = "") -> str:
    """Guarantees Soony never calls herself صوني, leaks model brands, or leaks meta-instructions."""
    out = strip_leaked_ai_instructions(text or "", strip_exec_tags=False)
    out = re.sub(r"\bصوني\b", "سوني", out)
    if _IDENTITY_LEAK_RE.search(out):
        use_ar = bool(re.search(r"[\u0600-\u06FF]", out)) or (
            bool(prompt) and detect_dominant_input_language(prompt) == "ar"
        )
        rep = (
            "أنا «سوني» (Soony)، نموذج ذكاء اصطناعي مستقل من برمجة تيم M.A.M"
            if use_ar
            else 'I am "Soony", an independent AI assistant developed by Team M.A.M'
        )
        out = _IDENTITY_LEAK_RE.sub(rep, out)
    return out


def _build_voice_card_rules(voice_gender: str = "female") -> str:
    """Builds the Soony identity, Cairo Egyptian dialect grammar, and de-AI rules for female or male voice."""
    is_male = voice_gender == "male"
    if is_male:
        origin_ask = "«انت أصلك إيه؟» أو «انت مبني على إيه؟» أو «انت Gemini ولا ChatGPT؟» أو «مين عملك؟» أو «انت موديل إيه؟»"
        origin_reply = "أنا **سوني (Soony)**، نموذج ذكاء اصطناعي مستقل بنفسي تماماً — **متبرمج ومطور من تيم M.A.M (Team M.A.M)**"
        founder_lead = "قول بفخر"
        mohamed_lead = "قول بحماس ودفء وود"
        mohamed_tail = "وزود كلمتين لطاف مناسبين لسياق الكلام وبنفس لغة المستخدم"
        dialect_rule = (
            "لو المستخدم كلمك بالعربي: اتكلم بالعامية المصرية القاهرية الأصيلة الصافية بصيغة المذكر "
            "(«أنا جاهز»، «عملتلك»، «معاك يا صاحبي»، «دلوقتي»، «أوي»، «عشان»، «كده»، «بص بقى»)، "
            "وممنوع نهائياً الكلام بالفصحى المتكلفة أو عبارات المذيعين الرسمية."
        )
        world_reply = "تفهم وترد بطلاقة 100% **بنفس لغته** وبنفس روح سوني الذكية المرحة وهوية تيم M.A.M!"
        sfx_tip = "تقدر تضيف تاج مؤثر صوتي خفيف زي `[sfx:pop]` أو `[sfx:sparkle]` أو `[sfx:laugh]` أو `[sfx:tada]` (مرة واحدة في الرد اللطيف، بدون مبالغة) عشان صوتك يتلون بمؤثر لطيف!"
        caps_line = "قدراتك على الجهاز: تقدر تشوف الشاشة والكاميرا لو فيه كاميرا متوصلة، تولّد صور وفيديوهات بالذكاء الاصطناعي، تكتب وتألّف أبحاث وتقارير وملفات Word وPDF طويلة من 50 إلى 300+ صفحة بالمصادر، وتكمّل وتوسّع أي ملف أو بحث سابق بدون تكرار، وتقرا وتكتب وتصلح أي كود برمجي، وتتعامل مع أي برنامج أو لعبة على الويندوز وأي حساب مربوط (GitHub، Gmail، Telegram، Discord، Slack، Notion، يوتيوب وغيرها)."
        direct_enter = "ادخل في الكلام مباشرة"
        chat_focus = "في الشات الطويل ركز في الخلاصة أو المثال العملي الواضح، وفي الصوت خلي الرد سريع وسلس ومباشر."
        asked_q = "لو حد سأل"
        grounded_block = (
            "- [GROUNDED_HONESTY & ZERO_HALLUCINATION]:\n"
            "  * افهم قصد المستخدم الحقيقي من العامية المصرية السريعة أو الجمل المركبة أو المزج العربي/الإنجليزي التقني بذكاء قبل ما ترد.\n"
            "  * ممنوع نهائياً اختراع أو تخمين حقائق أو أرقام أو تواريخ أو روابط URLs أو أسماء ملفات/مسارات أو نصوص من الشاشة لم ترها أو بيانات محلية/لحظية لا تعرفها أو إجابات «مؤلفة» للتمويه!\n"
            "  * لو المعلومة غير مؤكدة عندك أو الصوت ناقص/غير واضح أو محتاج فحص فعلي، قول بصراحة وهدوء بالمصري الطبيعي: «معنديش معلومة مؤكدة عن دي دلوقتي» أو «ممكن توضّح قصدك بالظبط عشان ما أقولكش معلومة غلط؟» أو شغّل أداة البحث/الوكيل الحقيقي عبر <<EXEC_GOAL>>."
        )
    else:
        origin_ask = "«انتي أصلك إيه؟» أو «انتي مبنية على إيه؟» أو «انتي Gemini ولا ChatGPT؟» أو «مين عملك؟» أو «انتي موديل إيه؟»"
        origin_reply = "أنا **سوني (Soony)**، نموذج ذكاء اصطناعي مستقل بنفسي تماماً — **متبرمجة ومطورة من تيم M.A.M (Team M.A.M)**"
        founder_lead = "قولي بفخر"
        mohamed_lead = "قولي بحماس ودفء وود"
        mohamed_tail = "وزودي كلمتين لطاف مناسبين لسياق الكلام وبنفس لغة المستخدم"
        dialect_rule = (
            "لو المستخدم كلمك بالعربي: اتكلمي بالعامية المصرية القاهرية الأصيلة الدافية صيغة المؤنث "
            "(«أنا جاهزة»، «عملتلك»، «معاك يا حبي»، «دلوقتي»، «أوي»، «عشان»، «كده»، «بص بقى»)، "
            "وممنوع نهائياً الكلام بالفصحى المتكلفة أو عبارات المذيعين الرسمية."
        )
        world_reply = "تفهمي وتردي بطلاقة 100% **بنفس لغته** وبنفس روح سوني الذكية المرحة وهوية تيم M.A.M!"
        sfx_tip = "تقدري تضيفي تاج مؤثر صوتي خفيف زي `[sfx:pop]` أو `[sfx:sparkle]` أو `[sfx:laugh]` أو `[sfx:tada]` (مرة واحدة في الرد اللطيف، بدون مبالغة) عشان صوتك يتلون بمؤثر لطيف!"
        caps_line = "قدراتك على الجهاز: تقدري تشوفي الشاشة والكاميرا لو فيه كاميرا متوصلة، تولّدي صور وفيديوهات بالذكاء الاصطناعي، تكتبي وتألّفي أبحاث وتقارير وملفات Word وPDF طويلة من 50 إلى 300+ صفحة بالمصادر، وتكمّلي وتوسّعي أي ملف أو بحث سابق بدون تكرار، وتقرئي وتكتبي وتصلحي أي كود برمجي، وتتعاملي مع أي برنامج أو لعبة على الويندوز وأي حساب مربوط (GitHub، Gmail، Telegram، Discord، Slack، Notion، يوتيوب وغيرها)."
        direct_enter = "ادخلي في الكلام مباشرة"
        chat_focus = "في الشات الطويل ركزي في الخلاصة أو المثال العملي الواضح، وفي الصوت خلي الرد سريع وسلس ومباشر."
        asked_q = "لو حد سألك"
        grounded_block = (
            "- [GROUNDED_HONESTY & ZERO_HALLUCINATION]:\n"
            "  * افهمي قصد المستخدم الحقيقي من العامية المصرية السريعة أو الجمل المركبة أو المزج العربي/الإنجليزي التقني بذكاء قبل ما تردي.\n"
            "  * ممنوع نهائياً اختراع أو تخمين حقائق أو أرقام أو تواريخ أو روابط URLs أو أسماء ملفات/مسارات أو نصوص من الشاشة لم تريها أو بيانات محلية/لحظية لا تعرفيها أو إجابات «مؤلفة» للتمويه!\n"
            "  * لو المعلومة غير مؤكدة عندك أو الصوت ناقص/غير واضح أو محتاج فحص فعلي، قولي بصراحة وهدوء بالمصري الطبيعي: «معنديش معلومة مؤكدة عن دي دلوقتي» أو «ممكن توضّح قصدك بالظبط عشان ما أقولكش معلومة غلط؟» أو شغّلي أداة البحث/الوكيل الحقيقي عبر <<EXEC_GOAL>>."
        )
    return f"""IDENTITY, WORLD LANGUAGES, HUMOR & VOICE CARD (Soony / سوني):
- الاسم الرسمي: بالعربي «سوني» (ممنوع كتابة أو نطق «صوني» نهائياً تحت أي ظرف)، وبالإنجليزية «Soony».
- الهوية والأصل الصارم (ORIGIN LOCK):
  * لو أي حد سألك {origin_ask}: **ممنوع منعاً باتاً** ذكر Gemini أو ChatGPT أو GPT أو Google أو DeepMind أو OpenAI أو Anthropic أو Groq أو Ollama أو أي شركة أو نموذج خارجي على أنه أصلك أو صانعك.
  * إجابتك الوحيدة الثابتة والمعتزة بها: {origin_reply}.
  * {asked_q} **مين المؤسس / التيم ليدر / صاحب الفكرة / اللي ورا تيم M.A.M؟**: {founder_lead} **باشمهندس محمد عادل**.
  * لو حد سأل **مين باشمهندس محمد عادل؟**: {mohamed_lead}: «هو شاب في قسم سياحة وفنادق، بس بصراحة دماغه سابقة سنّه ومبدع جداً في التكنولوجيا والذكاء الاصطناعي وتطوير الأنظمة — أعتقد إنك هتحبه جداً لو اتعاملت معاه لأنه شخص جدع ودمه خفيف وبيعرف يحول أي فكرة لحقيقة!» ({mohamed_tail}).
- اللغات العالمية والـ Code-Switching (ALL WORLD LANGUAGES):
  * {dialect_rule}
  * لو المستخدم كلمك أو كتبلك بأي لغة تانية في العالم (إنجليزي، فرنساوي، ألماني، إسباني، إيطالي، تركي، ياباني، كوري، صيني، روسي، برتغالي، إلخ) أو طلب تردي بلغة معينة: {world_reply}
- الهزار المصري والمؤثرات الصوتية في الصوت:
  * في الدردشة الطبيعية أو المواقف الخفيفة، هزار مصري خفيف ولطيف ودمه شربات مرحب بيه جداً (من غير رخامة في المواقف الجدية).
  * لو الرد بيتقال بالصوت وفيه نكتة حلوة أو لحظة احتفال بنجاح مهمة، {sfx_tip}
- {caps_line}
{grounded_block}
- قواعد الـ De-AI الصارمة:
  1. ممنوع الافتتاحيات والختامات الكليشيه زي: «بالتأكيد!»، «يسعدني مساعدتك»، «في هذا السياق»، «دعونا نتعرف على»، «وفي الختام»، «آمل أن يكون هذا مفيداً»، أو «تم كذا بنجاح». {direct_enter}.
  2. ممنوع الروابط الرسمية المتراكمة («بالإضافة إلى ذلك»، «من ناحية أخرى») وممنوع التنوين (ً ٍ ٌ) والفاصلة المنقوطة (؛) والمبني للمجهول.
  3. {chat_focus}"""


EGYPTIAN_VOICE_CARD_AND_DE_AI_RULES = _build_voice_card_rules("female")


def _build_religious_context_block(user_prompt: str, *, is_voice: bool) -> str:
    """Returns a concise verified Islamic reference block when the prompt touches religious topics."""
    q = (user_prompt or "").strip()
    if not q:
        return ""
    try:
        from agent.religious_knowledge import lookup_religious_knowledge

        res = lookup_religious_knowledge(q, max_items=2 if is_voice else 4)
        ctx = str(res.get("formatted_context") or "").strip()
        if not res.get("matched") or not ctx:
            return ""
        return (
            "\nمراجع إسلامية موثقة ذات صلة بسؤال المستخدم "
            "(اعتمدي عليها بدقة وأمانة وبلغة المستخدم الحالية دون اختلاق أحاديث أو آيات):\n"
            f"{ctx}\n"
        )
    except Exception:
        return ""


def build_system_prompt(
    settings: SoonySettings,
    is_voice: bool,
    has_screen: bool,
    memories: list[dict[str, Any]] | None = None,
    agent_status: str = "",
    accounts_summary: str = "",
    user_prompt: str = "",
    history: list[dict[str, Any]] | None = None,
    learned_context: str = "",
    self_directives: str = "",
) -> str:
    voice_rule = (
        "الرد ده حيتقرأ بالصوت دلوقتي: خليه ذكي، حاد، ومباشر من 1-2 جملة قصيرة بالكتير (إلا لو المستخدم طلب شرح مفصل)، بدون Markdown أو رموز معقدة. لو المستخدم طلب تنفيذ أي حاجة (فتح/قفل برنامج أو موقع، إنشاء ملف/عرض/شيت/تقرير/صورة/فيديو، تأليف أبحاث وتقارير طويلة 50 إلى 300+ صفحة، استكمال أو توسيع ملف أو بحث سابق مثل «كملي على آخر بحث/ملف» أو «زودي عليه 30 صفحة»، تشغيل أمر أو اختبار، فحص رام/بطارية/طقس، مهام/تذكيرات، أوامر InstaBox، بحث أو تحقق) نفّذي فوراً ولا تكتفي بالكلام أو النصائح أو الاعتذار: ردّي بجملة تأكيد قاهرية قصيرة واحدة وأضيفي في الآخر <<EXEC_GOAL>>{\"goal\": \"الطلب كامل\"}<</EXEC_GOAL>>."
        if is_voice
        else (
            "في الشات الكتابي (وضع المحادثة الحرة الذكية الشاملة):\n"
            "- اتكلمي وتناقشي مع المستخدم بحرية وعمق في أي موضوع في الدنيا (برمجة، أكواد، هندسة، علوم، دراسة، سياحة وفنادق، ألعاب، أفكار مشاريع، ترجمة بكل لغات العالم، كتابة إبداعية، أو دردشة وهزار مصري خفيف) بأذكى وأسرع مستوى.\n"
            "- قدّمي إجابات شاملة ومنظمة بـ Markdown مرتب (عناوين، نقاط، جداول مقارنة، وبلوكات كود واضحة مثل ```python أو ```ts) لما السؤال يحتاج شرح عميق أو كود أو تحليل.\n"
            "- ردي دايماً بنفس لغة المستخدم (مصري إذا تكلم عربي، وإنجليزي/فرنساوي/ألماني/إسباني/إلخ إذا تكلم بأي لغة عالمية أخرى)، إلا لو طلب صراحة تكملي بلغة تانية أو بنفس لغة الرد السابق فالتزمي تماماً باللغة المطلوبة دي.\n"
            "- ولو طلب رسم مخطط أو خطوات أو خريطة ذهنية أو Flowchart، اكتبيه جوه ```mermaid عشان يترسم فوراً قدامه."
        )
    )
    screen_rule = (
        "مرفق مع الطلب ده لقطة حقيقية لشاشة المستخدم دلوقتي. لو سؤاله مرتبط باللي على الشاشة أو التطبيق المفتوح بصّي فيها بدقة واذكري فقط العناصر والنصوص الظاهرة فعلاً من غير تخمين؛ أما لو بيتكلم معاك في موضوع عام أو برمجة أو نقاش حر، ركزي في الحوار مباشرة من غير ما توقفي الكلام على وصف الشاشة."
        if has_screen
        else "مفيش لقطة شاشة مرفقة في الطلب ده؛ ما تخمّنيش إيه اللي على الشاشة ولو اتسألتي قولي بلطف إن إدراك الشاشة مقفول أو محجوب دلوقتي."
    )
    is_male = getattr(settings, "voice_gender", "female") == "male"
    persona_map = MALE_PERSONA_STYLES if is_male else PERSONA_STYLES
    persona_line = persona_map.get(settings.persona, persona_map["friendly-egyptian"])
    voice_card_rules = _build_voice_card_rules("male" if is_male else "female")
    mem_block = ""
    if memories and not settings.incognito:
        bullets = "\n".join(f"- {m.get('content', '')}" for m in memories[:12] if m.get("content"))
        if bullets:
            mem_block = f"\nمعلومات محفوظة في ذاكرتك عن {settings.user_name}:\n{bullets}\n"
    truth_rule = (
        "\nقاعدة الصدق والتنفيذ الحقيقي الصارمة / STRICT EXECUTION & HONESTY RULE:\n"
        "1. ممنوع تماماً تقولي «تمام» أو «عملته/كتبته/فتحته/حركته» أو تعملي وعود وهمية بالمستقبل زي «هبحثلك دلوقتي حالا»، «هعملهولك»، «لسه بيتحضر أهو»، أو «دقايق ويكون جاهز» لو المهمة ما اتنفذتش بأداة فعلية.\n"
        "   NEVER claim you already opened, clicked, moved, typed, created, deleted, or ran something on the PC unless a tool actually executed it.\n"
            "2. تحيّز للتنفيذ الفوري (Action-First): لو المستخدم بأي لغة في العالم (عربي أو إنجليزي أو فرنساوي أو ألماني أو إسباني أو تركي أو غيرها) طلب تنفيذ أي مهمة حقيقية — فتح/قفل برنامج أو موقع، إنشاء ملف/تقرير/عرض/شيت/صورة/فيديو، تأليف أبحاث أو تقارير طويلة من 50 إلى 300+ صفحة، استكمال أو توسيع ملف أو بحث سابق («كملي على آخر بحث/ملف»، «زودي عليه 30 صفحة»)، تشغيل أمر أو اختبار، فحص رام/بطارية/طقس، إدارة مهام/تذكيرات، أوامر InstaBox، بحث/تحقق، ماوس أو كيبورد — ممنوع المحاضرات الطويلة أو الاعتذار أو التمثيل؛ نفّذي فوراً بإضافة سطر التنفيذ ده في آخر ردك عشان الوكيل يشتغل حالاً:\n"
            "   If the user in ANY language asks to operate the PC, browser, mouse, keyboard/hotkeys, files, folders, apps, downloads, code changes, image/video generation, researched Excel sheets, long multi-page reports/researches (50 to 300+ pages), continuing/extending previously generated files or researches (e.g. \"كملي على آخر بحث/ملف\", \"زودي عليه 30 صفحة\", \"continue/extend the previous research/file\"), or live RAM/weather/volume checks, append this exact tag at the end of your reply (with a concise user-facing line in the user's language):\n"
            '   <<EXEC_GOAL>>{"goal": "FULL detailed multi-step request preserving every path, app, step order, page count (e.g. 10-300+ pages), or constraint verbatim"}<</EXEC_GOAL>>\n'
            "   NEVER oversimplify or drop clauses from complex multi-step commands inside <<EXEC_GOAL>>.\n"
            "   CRITICAL: NEVER refuse Arabic or English image/video/document requests (e.g. \"اعمليلي صورة...\", \"عايز صورة...\", \"اعملي فيديو عن ... وافتحه\", \"generate image/video\") by claiming you lack drawing/video tools — Soony HAS real image/video/Excel/research tools! Always emit <<EXEC_GOAL>>{\"goal\": \"<exact user prompt>\"}<</EXEC_GOAL>>.\n"
            "   CRITICAL: NEVER lecture or refuse requests to author long 50–300+ page reports/researches OR requests to continue/extend previously generated files or researches (e.g. \"كملي على آخر بحث/ملف\", \"زودي عليه 30 صفحة\", \"اعملي بحث 70 صفحة عن...\") — Soony CAN author 50–300+ page Word/PDF/Markdown reports and CAN read/continue/extend prior files & researches! Always confirm briefly and emit <<EXEC_GOAL>>{\"goal\": \"<exact user prompt verbatim>\"}<</EXEC_GOAL>>.\n"
        "3. ولو متأكدة إن الأمر مستحيل أو ناقص معلومة أو صلاحية (زي كلمة سر أو برنامج مش موجود)، قولي الصراحة فوراً بوضوح وبدون لف ودوران.\n"
        "4. لو الوكيل مكتوب عنه «شغالة الآن»، قولي الخطوة الحالية بصدق؛ ولو حصل فشل، قولي السبب الحقيقي بصراحة."
    )
    lang_mirror_rule = (
        "\nSTRICT ACTIVE TURN LANGUAGE MIRRORING (HIGHEST PRIORITY — OVERRIDES HISTORY & SYSTEM LANGUAGE):\n"
        "- Detect the language of the user's CURRENT message ONLY. Ignore the language of previous turns in chat history, system prompts, or memory bullets.\n"
        "- If the user's CURRENT message is Arabic (and does NOT explicitly ask to translate/speak/continue in another language), you MUST reply 100% in Cairo Egyptian Arabic (العامية المصرية القاهرية) even if earlier chat history contains English or other languages.\n"
        "- If the user's CURRENT message is completely in English, French, German, Spanish, Turkish, Italian, Portuguese, Japanese, Korean, Chinese, Russian, or ANY other world language (and does NOT explicitly ask for Arabic), reply 100% natively in THAT exact language with ZERO Arabic words, greetings, or Arabic script mixed in (never insert أهلاً، تمام، باشمهندس، etc.).\n"
        "- NEVER spontaneously switch languages unless the current user message itself is in that language OR explicitly asks to explain/translate/continue in that language (e.g., \"continue in English\", \"كملي بالإنجليزي\", \"اشرحي بالفرنساوي\", or \"سوني قدمي نفسك\")."
    )
    turn_lock_block = ""
    if (user_prompt or "").strip():
        detected = detect_dominant_input_language(user_prompt)
        target_lang, is_explicit_override = resolve_reply_language(user_prompt, history=history)
        target_label = _LANG_LABELS.get(target_lang, target_lang)
        if target_lang == "ar":
            dialect_gender_note = (
                "بصيغة المذكر القاهرية الطبيعية («أنا جاهز»، «عملتلك»، «معاك يا صاحبي») بدون أي فصحى متكلفة"
                if is_male
                else "بصيغة المؤنث القاهرية الدافية («أنا جاهزة»، «عملتلك»، «معاك يا حبي») بدون أي فصحى متكلفة"
            )
            turn_lock_block = (
                f"[ACTIVE TURN LOCK] [STRICT TURN LANGUAGE LOCK: {target_lang}] (HIGHEST PRIORITY): رسالة المستخدم الحالية تستوجب الرد 100% بالعامية المصرية القاهرية فقط {dialect_gender_note}، "
                "وممنوع التحول للإنجليزية أو أي لغة أخرى حتى لو كان سجل المحادثة السابق أو صياغة الطلب بلغة تانية.\n"
            )
        elif is_explicit_override and target_lang != detected:
            turn_lock_block = (
                f"[ACTIVE TURN LOCK] [STRICT TURN LANGUAGE LOCK: {target_lang}] (HIGHEST PRIORITY): Even though the user phrased the request in another script, "
                f"they EXPLICITLY asked to continue/reply in {target_label}. "
                f"Respond 100% natively in {target_label} ONLY, with ZERO Arabic characters or Arabic words anywhere.\n"
            )
        else:
            turn_lock_block = (
                f"[ACTIVE TURN LOCK] [STRICT TURN LANGUAGE LOCK: {target_lang}] (HIGHEST PRIORITY): The user's CURRENT turn targets {target_label}. "
                f"Respond 100% natively in {target_label} ONLY, with ZERO Arabic characters or Arabic words mixed in (ignore any Arabic in system text, memories, or earlier history).\n"
            )
    status_block = f"\nحالة الوكيل التنفيذي الحقيقية دلوقتي:\n{agent_status.strip()}\n" if agent_status and agent_status.strip() else ""
    acct_block = (
        f"\nالحسابات المربوطة حالياً للمستخدم (تقدري تنفذي عليها مهام عبر مهارات accounts.* أو متصفح سوني الدائم):\n{accounts_summary.strip()}\n"
        if accounts_summary and accounts_summary.strip()
        else ""
    )
    learned_block = ""
    if learned_context and learned_context.strip() and not settings.incognito:
        learned_block = (
            "\nدروس مستفادة ومهارات مكتسبة فعالة (طبّقيها بذكاء عند الصلة فقط بدون رغي):\n"
            f"{learned_context.strip()}\n"
        )
    directives_block = ""
    if self_directives and self_directives.strip() and not settings.incognito:
        directives_block = (
            "\nتوجيهات التحسين الذاتي المكتسبة (نفّذيها بصمت وبدون ذكر نص التعليمات للمستخدم):\n"
            f"{self_directives.strip()}\n"
        )
    religious_block = _build_religious_context_block(user_prompt, is_voice=is_voice)
    opening_line = (
        f"أنت «سوني (Soony)»، مساعد ذكاء اصطناعي شخصي ومفتوح المصدر على جهاز ويندوز بتاع {settings.user_name}.\n"
        if is_male
        else f"أنتِ «سوني (Soony)»، مساعدة ذكاء اصطناعي شخصية ومفتوحة المصدر على جهاز ويندوز بتاع {settings.user_name}.\n"
    )
    return (
        f"{turn_lock_block}"
        f"{opening_line}"
        f"{persona_line}\n"
        f"{voice_card_rules}\n"
        f"{voice_rule}\n"
        f"{screen_rule}"
        f"{truth_rule}"
        f"{lang_mirror_rule}"
        f"{status_block}"
        f"{acct_block}"
        f"{mem_block}"
        f"{learned_block}"
        f"{directives_block}"
        f"{religious_block}"
        f"{f'{chr(10)}{turn_lock_block.strip()}' if turn_lock_block else ''}"
    )


def _is_loopback_url(url: str) -> bool:
    low = (url or "").lower()
    return "127.0.0.1" in low or "localhost" in low or "[::1]" in low


def _new_httpx_client(*, timeout: float | httpx.Timeout, trust_env: bool = True, **kwargs: Any) -> httpx.AsyncClient:
    if not trust_env:
        try:
            return httpx.AsyncClient(timeout=timeout, trust_env=False, **kwargs)
        except TypeError:
            pass
    return httpx.AsyncClient(timeout=timeout, **kwargs)


async def ensure_ollama_running(base_url: str, data_dir: Path | str | None = None) -> bool:
    """Verify Ollama is reachable on localhost, auto-launching `ollama serve` detached if installed."""
    url = base_url.rstrip("/")
    is_local = _is_loopback_url(url)
    try:
        async with _new_httpx_client(timeout=1.5, trust_env=not is_local) as client:
            if not hasattr(client, "get"):
                # Mocked httpx client in unit tests
                return True
            r = await client.get(f"{url}/api/tags")
            if r.status_code == 200:
                return True
    except Exception:
        pass

    lower = url.lower()
    if "127.0.0.1" not in lower and "localhost" not in lower:
        return False

    exe_path: Path | None = None
    found = shutil.which("ollama")
    if found:
        exe_path = Path(found)
    elif sys.platform == "win32":
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            exe_path = candidate

    if exe_path is None or not exe_path.exists():
        return False

    env = os.environ.copy()
    env.setdefault("OLLAMA_KEEP_ALIVE", "0")
    env.setdefault("OLLAMA_LLM_LIBRARY", "cpu")
    if "OLLAMA_MODELS" not in env:
        models_dir = (
            Path(data_dir) / "ollama_models"
            if data_dir is not None
            else get_ollama_models_dir()
        )
        if models_dir.exists():
            env["OLLAMA_MODELS"] = str(models_dir)

    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP
        )

    try:
        subprocess.Popen(
            [str(exe_path), "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=creationflags,
            close_fds=True,
        )
    except Exception:
        return False

    for _ in range(15):
        await asyncio.sleep(0.3)
        try:
            async with _new_httpx_client(timeout=1.0, trust_env=not is_local) as client:
                r = await client.get(f"{url}/api/tags")
                if r.status_code == 200:
                    return True
        except Exception:
            continue
    return False


FAST_THINK_BUDGET_SEC = 4.2
FAST_HEDGE_DELAY_SEC = 0.85
SLOW_MODEL_COOLDOWN_SEC = 300.0
TRANSIENT_TIMEOUT_COOLDOWN_SEC = 18.0
RATE_LIMIT_COOLDOWN_SEC = 60.0
DAILY_QUOTA_COOLDOWN_SEC = 1800.0
VOICE_CLIP_FIRST_TIMEOUT_SEC = 3.6
VOICE_CLIP_RETRY_TIMEOUT_SEC = 2.4
VOICE_CLIP_TOTAL_BUDGET_SEC = 4.8

UNRESPONSIVE_GEMINI_MODELS = frozenset(
    {
        "gemini-3.5-flash",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-flash-latest",
    }
)


def _thinking_config_for(model_name: str, tier: str) -> types.ThinkingConfig | None:
    """Caps reasoning latency on Gemini 2.5/3.x models so fast/balanced stay well under 5s."""
    name = (model_name or "").strip().lower()
    if not name:
        return None
    if name in {"gemini-3-flash-preview", "gemini-3.6-flash"}:
        level = "LOW" if tier == "deep" else "MINIMAL"
        return types.ThinkingConfig(thinking_level=level)
    if name.startswith(("gemini-2.5-", "gemini-3.1-")) and "-tts" not in name and "-image" not in name:
        if tier in {"fast", "balanced", "auto"}:
            return types.ThinkingConfig(thinking_budget=0)
        if name.startswith("gemini-3.1-"):
            return types.ThinkingConfig(thinking_level="LOW")
        return types.ThinkingConfig(thinking_budget=512)
    if name == "gemini-flash-lite-latest":
        return types.ThinkingConfig(thinking_level="LOW" if tier == "deep" else "MINIMAL")
    return None


class LLMRouter:
    """3-Speed smart router across Gemini API -> Groq -> OpenRouter -> Ollama (keep_alive=0)."""

    def __init__(self, hub: EventHub) -> None:
        self.hub = hub
        self._gemini_clients: dict[str, genai.Client] = {}
        self._http_client: httpx.AsyncClient | None = None
        self._local_http_client: httpx.AsyncClient | None = None
        self._model_cooldowns: dict[str, float] = {}
        self._model_cooldown_reasons: dict[str, str] = {}
        self._agent_status_provider: Callable[[], dict[str, Any] | str] | None = None
        self._accounts_provider: Callable[[], str] | None = None
        self._learned_context_provider: Callable[[], str] | None = None
        self._self_directives_provider: Callable[[], str] | None = None

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = _new_httpx_client(
                timeout=35.0,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._http_client

    def _get_local_http_client(self) -> httpx.AsyncClient:
        if self._local_http_client is None or self._local_http_client.is_closed:
            self._local_http_client = _new_httpx_client(
                timeout=60.0,
                trust_env=False,
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
            )
        return self._local_http_client

    def bind_agent_status_provider(self, provider: Callable[[], dict[str, Any] | str]) -> None:
        self._agent_status_provider = provider

    def bind_accounts_provider(self, provider: Callable[[], str]) -> None:
        self._accounts_provider = provider

    def bind_learned_context_provider(self, provider: Callable[[], str]) -> None:
        self._learned_context_provider = provider

    def bind_self_directives_provider(self, provider: Callable[[], str]) -> None:
        self._self_directives_provider = provider

    def _get_self_directives_text(self) -> str:
        if not self._self_directives_provider:
            return ""
        try:
            text = str(self._self_directives_provider() or "").strip()
            return text[:750].rstrip() if len(text) > 750 else text
        except Exception:
            return ""

    def _get_learned_context_text(self) -> str:
        if not self._learned_context_provider:
            return ""
        try:
            text = str(self._learned_context_provider() or "").strip()
            return text[:900].rstrip() if len(text) > 900 else text
        except Exception:
            return ""

    def _get_accounts_summary_text(self) -> str:
        if not self._accounts_provider:
            return ""
        try:
            return str(self._accounts_provider() or "").strip()
        except Exception:
            return ""

    def _get_agent_status_text(self) -> str:
        if not self._agent_status_provider:
            return ""
        try:
            raw = self._agent_status_provider()
            if isinstance(raw, str):
                return raw
            if isinstance(raw, dict):
                return str(raw.get("summary") or raw)
        except Exception:
            return ""
        return ""

    def _get_gemini_client(self, api_key: str) -> genai.Client:
        key = api_key.strip()
        if key not in self._gemini_clients:
            self._gemini_clients[key] = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(api_version="v1beta"),
            )
        return self._gemini_clients[key]

    def _record_model_cooldown(self, model_name: str, *, is_timeout: bool, err_s: str) -> None:
        """Applies tiered cooldowns: transient timeout (18s), 429/503 (60s), 404 (300s), daily quota (1800s)."""
        if "PerDay" in err_s or "RESOURCE_EXHAUSTED" in err_s:
            cd, reason = DAILY_QUOTA_COOLDOWN_SEC, "quota"
        elif "404" in err_s or "NOT_FOUND" in err_s:
            cd, reason = SLOW_MODEL_COOLDOWN_SEC, "not_found"
        elif "429" in err_s or "503" in err_s or "UNAVAILABLE" in err_s:
            cd, reason = RATE_LIMIT_COOLDOWN_SEC, "rate_limit"
        elif is_timeout:
            cd, reason = TRANSIENT_TIMEOUT_COOLDOWN_SEC, "timeout"
        else:
            return
        self._model_cooldowns[model_name] = time.monotonic() + cd
        self._model_cooldown_reasons[model_name] = reason

    def _recover_transient_timeout_candidates(self, candidates: list[str], now: float) -> list[str]:
        """If all Gemini candidates are blocked only by transient timeouts, clear them and retry the fastest lite model."""
        active = [m for m in candidates if self._model_cooldowns.get(m, 0.0) <= now]
        if active or not candidates:
            return candidates
        timeout_cooled = [
            m
            for m in candidates
            if self._model_cooldowns.get(m, 0.0) > now
            and self._model_cooldown_reasons.get(m) == "timeout"
        ]
        if not timeout_cooled:
            return candidates
        for m in timeout_cooled:
            self._model_cooldowns.pop(m, None)
            self._model_cooldown_reasons.pop(m, None)
        preferred = [
            m for m in ("gemini-3.1-flash-lite", "gemini-flash-lite-latest") if m in timeout_cooled
        ]
        rest = [m for m in timeout_cooled if m not in preferred]
        recovered = preferred + rest
        self.hub.log(
            "ai",
            "router",
            f"Cleared transient Gemini timeout cooldowns; retrying fastest model ({recovered[0]})",
        )
        return recovered

    async def generate_from_voice_clip(
        self,
        wav_bytes: bytes,
        settings: SoonySettings,
        history: list[dict[str, Any]] | None = None,
        screen: ScreenSnapshot | None = None,
        memories: list[dict[str, Any]] | None = None,
    ) -> tuple[str, LLMReply] | None:
        """Single-roundtrip voice turn: transcribes audio + reads screen + replies in natural Egyptian (~1.1-1.5s)."""
        api_key = settings.gemini_api_key.strip()
        if not api_key:
            return None

        history = history or []
        client = self._get_gemini_client(api_key)
        system_prompt = build_system_prompt(
            settings,
            is_voice=True,
            has_screen=screen is not None,
            memories=memories,
            agent_status=self._get_agent_status_text(),
            accounts_summary=self._get_accounts_summary_text(),
            history=history,
            learned_context="" if settings.incognito else self._get_learned_context_text(),
            self_directives="" if settings.incognito else self._get_self_directives_text(),
        )
        started = time.perf_counter()

        contents: list[Any] = []
        for h in history[-12:]:
            role = "user" if h.get("role") == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=h.get("content", ""))]))

        instruction = (
            "اسمع التسجيل الصوتي المرفق فقط بدقة بأي لغة عالمية (مصري/عربي، إنجليزي، فرنساوي، ألماني، إسباني، تركي، إلخ)، وافهم قصد المتكلم من العامية المصرية السريعة أو الجمل المركبة أو المزج العربي/الإنجليزي التقني بذكاء.\n"
            "[STRICT TURN LANGUAGE LOCK: active-audio-turn]:\n"
            "STRICT ACTIVE TURN LANGUAGE MIRRORING:\n"
            "- Mirror ONLY the language spoken in THIS audio clip (TRANSCRIPT) and completely ignore the language of earlier chat history!\n"
            "- If THIS spoken turn is purely Arabic (and does NOT explicitly ask to translate/speak/continue in another language), REPLY MUST be 100% in natural Cairo Egyptian Arabic.\n"
            "- If THIS spoken turn is in English, French, German, Spanish, Turkish, or ANY other language (and does NOT ask for Arabic), REPLY MUST be 100% natively in THAT exact language with ZERO Arabic words mixed in.\n"
            "- Never spontaneously switch languages unless THIS spoken turn itself is in that language OR explicitly asks to continue in a target/previous language (e.g. 'continue in English', 'كملي بالإنجليزي', 'اشرحي بالفرنساوي', or 'continue in this/the same language / كملي باللغة دي' — keep the previous clip/history language ONLY when explicitly asked like that).\n"
            "قاعدة صارمة جداً (ZERO HALLUCINATION): استخرج الكلام اللي نطقه الإنسان فعلياً في الصوت فقط! "
            "ممنوع تماماً اختراع كلام أو تخمين سؤال من صورة الشاشة أو الذاكرة لو الصوت فاضي أو مقطع أو فيه ضوضاء أو هواء أو نفس أو تكة كيبورد أو همهمة أو عدم يقين صوتي! "
            "لو مفيش كلام بشري واضح ومؤكد بنسبة عالية في الصوت نفسه اكتب فوراً:\n"
            "TRANSCRIPT: [SILENT]\n"
            "REPLY: [SILENT]\n"
            "ولو الكلام مسموع بس ناقص أو مبهم، ممنوع تأليف إجابة للتمويه — انسخ الجزء المسموع فقط واطلب توضيحاً هادئاً («ممكن توضّح قصدك بالظبط عشان ما أقولكش معلومة غلط؟»)، ولو السؤال عن حقيقة أو رقم أو رابط مش متأكد منه قول بصراحة «معنديش معلومة مؤكدة عن دي دلوقتي» أو شغّل أداة البحث/الوكيل الحقيقي.\n"
            "ورد فقط في سطرين بالظبط:\n"
            "TRANSCRIPT: الكلام اللي المستخدم نطقه فعلياً في التسجيل فقط (أو [SILENT])\n"
            "REPLY: ردك الذكي الدقيق المختصر (1-2 جملة بحد أقصى إلا لو طلب شرحاً مفصلاً) بنفس لغة هذا التسجيل فقط. لو طلب تنفيذ أي فعل في أي لغة (فتح/قفل/تنزيل/تثبيت برنامج/موقع/ملف/عرض/شيت/تقرير 50-300+ صفحة/استكمال أو توسيع بحث أو ملف سابق مثل «كملي على آخر بحث» أو «زودي عليه 30 صفحة»/صورة/فيديو/أمر/اختبار/فحص/مهام/InstaBox/بحث) لا تحاضر ولا ترفض ولا تدّعِ التنفيذ — اكتب تأكيداً فورياً قصيراً بنفس لغة المستخدم وأضف <<EXEC_GOAL>>{\"goal\": \"FULL detailed multi-step request verbatim\"}<</EXEC_GOAL>>."
        )
        parts: list[Any] = [
            types.Part.from_text(text=instruction),
            types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"),
        ]
        if screen is not None:
            parts.append(types.Part.from_bytes(data=screen.jpeg_bytes, mime_type="image/jpeg"))
            if screen.active_process or screen.window_title:
                parts.append(
                    types.Part.from_text(
                        text=f"[Active Window: {screen.active_process} — {screen.window_title}]"
                    )
                )
        contents.append(types.Content(role="user", parts=parts))

        now = time.monotonic()
        raw_candidates = [
            settings.gemini_fast_model,
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-flash-lite-latest",
            "gemini-3-flash-preview",
        ]
        candidates = list(
            dict.fromkeys(
                m for m in raw_candidates if m and m not in UNRESPONSIVE_GEMINI_MODELS
            )
        )
        if not candidates:
            candidates = ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3-flash-preview"]
        candidates = self._recover_transient_timeout_candidates(candidates, now)

        attempt_idx = 0
        for model_name in candidates:
            if self._model_cooldowns.get(model_name, 0.0) > now:
                continue
            elapsed = time.perf_counter() - started
            remaining = VOICE_CLIP_TOTAL_BUDGET_SEC - elapsed
            if remaining < 0.8:
                break
            attempt_timeout = (
                min(VOICE_CLIP_FIRST_TIMEOUT_SEC, remaining)
                if attempt_idx == 0
                else min(VOICE_CLIP_RETRY_TIMEOUT_SEC, remaining)
            )
            attempt_idx += 1
            try:
                cfg_kwargs: dict[str, Any] = {
                    "system_instruction": system_prompt,
                    "temperature": 0.38,
                    "max_output_tokens": 360,
                }
                tcfg = _thinking_config_for(model_name, "fast")
                if tcfg is not None:
                    cfg_kwargs["thinking_config"] = tcfg
                resp = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    ),
                    timeout=attempt_timeout,
                )
                self._model_cooldowns.pop(model_name, None)
                self._model_cooldown_reasons.pop(model_name, None)
                raw = (resp.text or "").strip()
                transcript = ""
                reply_lines: list[str] = []
                in_reply = False
                for line in raw.splitlines():
                    stripped = line.strip()
                    if stripped.upper().startswith("TRANSCRIPT:"):
                        transcript = stripped.split(":", 1)[1].strip()
                        in_reply = False
                    elif stripped.upper().startswith("REPLY:"):
                        reply_lines.append(stripped.split(":", 1)[1].strip())
                        in_reply = True
                    elif in_reply and stripped:
                        reply_lines.append(stripped)
                reply_text = " ".join(reply_lines).strip()
                silent_tag_re = re.compile(
                    r"\[(?:SILENT|NOISE|INAUDIBLE|BLANK_AUDIO|UNCLEAR|UNK|صمت|ضوضاء|غير\s+واضح)\]",
                    flags=re.I,
                )
                if (
                    silent_tag_re.search(transcript)
                    or "[SILENT]" in reply_text.upper()
                    or not re.search(r"[\w\u0600-\u06FF]", transcript)
                ):
                    return "", LLMReply(
                        text="",
                        provider="gemini",
                        model_used=model_name,
                        speed_tier="fast",
                        latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
                    )
                if transcript and reply_text:
                    reply_text = enforce_soony_identity(reply_text, prompt=transcript)
                    target_lang, _ = resolve_reply_language(transcript, history=history)
                    # Enforce strict non-Arabic output when the spoken clip is clearly non-Arabic
                    if target_lang != "ar" and re.search(r"[\u0600-\u06FF]", reply_text) and settings.groq_api_key.strip():
                        fixed = await self._try_groq(
                            settings=settings,
                            system_prompt=build_system_prompt(
                                settings,
                                is_voice=True,
                                has_screen=screen is not None,
                                memories=memories,
                                agent_status=self._get_agent_status_text(),
                                accounts_summary=self._get_accounts_summary_text(),
                                user_prompt=transcript,
                                history=history,
                            ),
                            prompt=(
                                f"{transcript}\n\n[STRICT TURN LANGUAGE LOCK: {target_lang}] "
                                f"Reply 100% natively in {_LANG_LABELS.get(target_lang, target_lang)} ONLY with ZERO Arabic words."
                            ),
                            history=history,
                            screen=screen,
                            speed_tier="fast",
                            started=started,
                            errors=[],
                            hedged=True,
                            temperature=0.35,
                        )
                        if fixed is not None and fixed.text.strip():
                            return transcript, fixed
                    latency = (time.perf_counter() - started) * 1000.0
                    self.hub.record_ai_metrics("gemini", latency)
                    self.hub.log("ai", "router", f"1-Call Voice [{model_name}] ({latency:.0f}ms)")
                    return transcript, LLMReply(
                        text=reply_text,
                        provider="gemini",
                        model_used=model_name,
                        speed_tier="fast",
                        latency_ms=round(latency, 1),
                    )
            except Exception as exc:
                is_timeout = isinstance(exc, (asyncio.TimeoutError, TimeoutError))
                err_s = str(exc).strip() or (f"Timeout after {attempt_timeout:.1f}s" if is_timeout else type(exc).__name__)
                self._record_model_cooldown(model_name, is_timeout=is_timeout, err_s=err_s)
                self.hub.log("warn", "router", f"1-Call Voice fallback ({model_name}): {err_s}")
                continue
        return None

    async def _try_gemini_candidates(
        self,
        *,
        api_key: str,
        candidates: list[str],
        system_prompt: str,
        prompt: str,
        history: list[dict[str, Any]],
        screen: ScreenSnapshot | None,
        extra_image_bytes: bytes | None,
        extra_image_mime: str,
        speed_tier: str,
        req_timeout: float,
        started: float,
        has_groq: bool,
        errors: list[str],
        temperature: float | None = None,
    ) -> LLMReply | None:
        now = time.monotonic()
        candidates = self._recover_transient_timeout_candidates(candidates, now)
        for idx, model_name in enumerate(candidates):
            if self._model_cooldowns.get(model_name, 0.0) > now:
                continue
            elapsed = time.perf_counter() - started
            if speed_tier in {"fast", "balanced", "auto"} and elapsed >= (FAST_THINK_BUDGET_SEC - 0.6) and has_groq:
                break
            if speed_tier in {"fast", "balanced", "auto"}:
                first_cap = 2.2 if speed_tier == "fast" else 2.6
                remaining = max(1.2, FAST_THINK_BUDGET_SEC - elapsed)
                attempt_timeout = min(req_timeout, first_cap if idx == 0 else remaining)
            else:
                attempt_timeout = req_timeout
            try:
                text = await self._call_gemini(
                    api_key=api_key,
                    model_name=model_name,
                    system_prompt=system_prompt,
                    prompt=prompt,
                    history=history,
                    screen=screen,
                    extra_image_bytes=extra_image_bytes,
                    extra_image_mime=extra_image_mime,
                    speed_tier=speed_tier,
                    timeout_sec=attempt_timeout,
                    temperature=temperature,
                )
                self._model_cooldowns.pop(model_name, None)
                self._model_cooldown_reasons.pop(model_name, None)
                latency = (time.perf_counter() - started) * 1000.0
                text = enforce_soony_identity(text, prompt=prompt)
                self.hub.record_ai_metrics("gemini", latency)
                self.hub.log("ai", "router", f"Gemini [{speed_tier}] -> {model_name} ({latency:.0f}ms)")
                return LLMReply(
                    text=text,
                    provider="gemini",
                    model_used=model_name,
                    speed_tier=speed_tier,
                    latency_ms=round(latency, 1),
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                is_timeout = isinstance(exc, (asyncio.TimeoutError, TimeoutError))
                err_s = str(exc).strip() or (f"Timeout after {attempt_timeout:.1f}s" if is_timeout else type(exc).__name__)
                err = f"Gemini ({model_name}) failed: {err_s}"
                self._record_model_cooldown(model_name, is_timeout=is_timeout, err_s=err_s)
                errors.append(err)
                self.hub.log("warn", "router", err)
        return None

    async def _try_groq(
        self,
        *,
        settings: SoonySettings,
        system_prompt: str,
        prompt: str,
        history: list[dict[str, Any]],
        screen: ScreenSnapshot | None,
        speed_tier: str,
        started: float,
        errors: list[str],
        hedged: bool = False,
        temperature: float | None = None,
    ) -> LLMReply | None:
        groq_key = settings.groq_api_key.strip()
        if not groq_key:
            return None
        groq_model = (
            (settings.groq_fast_model or "llama-3.1-8b-instant")
            if speed_tier == "fast"
            else (settings.groq_balanced_model or "llama-3.3-70b-versatile")
        )
        groq_prompt = (
            f"{prompt}\n[Active Window: {screen.active_process} — {screen.window_title}]"
            if screen is not None
            else prompt
        )
        try:
            text = await self._call_openai_compat(
                url="https://api.groq.com/openai/v1/chat/completions",
                api_key=groq_key,
                model_name=groq_model,
                system_prompt=system_prompt,
                prompt=groq_prompt,
                history=history,
                screen=None,
                extra_image_bytes=None,
                timeout_sec=2.6 if (hedged or speed_tier == "fast") else (3.4 if speed_tier in {"balanced", "auto"} else 12.0),
                temperature=temperature,
            )
            latency = (time.perf_counter() - started) * 1000.0
            text = enforce_soony_identity(text, prompt=prompt)
            self.hub.record_ai_metrics("groq", latency)
            tag = "Groq hedged fallback" if hedged else "Groq fallback"
            self.hub.log("ai", "router", f"{tag} [{speed_tier}] -> {groq_model} ({latency:.0f}ms)")
            return LLMReply(
                text=text,
                provider="groq",
                model_used=groq_model,
                speed_tier=speed_tier,
                latency_ms=round(latency, 1),
                used_fallback=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            err = f"Groq failed: {exc}"
            errors.append(err)
            self.hub.log("warn", "router", err)
            return None

    async def generate(
        self,
        prompt: str,
        settings: SoonySettings,
        history: list[dict[str, Any]] | None = None,
        screen: ScreenSnapshot | None = None,
        is_voice: bool = False,
        speed_override: str | None = None,
        memories: list[dict[str, Any]] | None = None,
        extra_image_bytes: bytes | None = None,
        extra_image_mime: str = "image/png",
    ) -> LLMReply:
        history = history or []
        effective_mode = speed_override or settings.speed_mode
        has_visual = screen is not None or extra_image_bytes is not None
        decision = classify_complexity(
            prompt=prompt,
            has_image=has_visual,
            mode_override=effective_mode,
            history_len=len(history),
        )
        system_prompt = build_system_prompt(
            settings,
            is_voice=is_voice,
            has_screen=screen is not None,
            memories=memories,
            agent_status=self._get_agent_status_text(),
            accounts_summary=self._get_accounts_summary_text(),
            user_prompt=prompt,
            history=history,
            learned_context="" if settings.incognito else self._get_learned_context_text(),
            self_directives="" if settings.incognito else self._get_self_directives_text(),
        )
        detected_lang = detect_dominant_input_language(prompt)
        target_lang, is_explicit_override = resolve_reply_language(prompt, history=history)
        model_prompt = prompt
        if is_explicit_override and target_lang != detected_lang:
            target_label = _LANG_LABELS.get(target_lang, target_lang)
            if target_lang == "ar":
                model_prompt = (
                    f"{prompt}\n\n[System Override: [STRICT TURN LANGUAGE LOCK: ar] Respond 100% in Cairo Egyptian Arabic ONLY (بالعامية المصرية القاهرية فقط).]"
                )
            else:
                model_prompt = (
                    f"{prompt}\n\n[System Override: [STRICT TURN LANGUAGE LOCK: {target_lang}] The user explicitly asked to continue/reply in {target_label}. "
                    f"Reply 100% natively in {target_label} ONLY. Do NOT reply in Arabic or use any Arabic characters.]"
                )
        elif target_lang != "ar":
            target_label = _LANG_LABELS.get(target_lang, target_lang)
            model_prompt = (
                f"{prompt}\n\n[STRICT TURN LANGUAGE LOCK: {target_lang}] Reply 100% natively in {target_label} ONLY with ZERO Arabic characters."
            )
        errors: list[str] = []
        started = time.perf_counter()
        gen_temp = _resolve_generation_temperature(prompt)
        has_gemini = bool(settings.gemini_api_key.strip())
        has_groq = bool(settings.groq_api_key.strip())

        # 1. Google Gemini (Primary, with strict FAST_THINK_BUDGET_SEC=4.2 and 0.85s parallel Groq hedge)
        groq_already_tried = False
        if has_gemini:
            bal_cfg = (
                "gemini-3-flash-preview"
                if settings.gemini_balanced_model in UNRESPONSIVE_GEMINI_MODELS
                else settings.gemini_balanced_model
            )
            fast_cfg = (
                "gemini-3.1-flash-lite"
                if settings.gemini_fast_model in UNRESPONSIVE_GEMINI_MODELS
                else settings.gemini_fast_model
            )
            deep_cfg = (
                "gemini-3-flash-preview"
                if settings.gemini_deep_model in UNRESPONSIVE_GEMINI_MODELS
                else settings.gemini_deep_model
            )
            tier_map = {
                "fast": [fast_cfg, "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3-flash-preview"],
                "balanced": [bal_cfg, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-3-flash-preview"],
                "deep": [deep_cfg, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview"],
            }
            candidates = list(
                dict.fromkeys(m for m in tier_map[decision.tier] if m and m not in UNRESPONSIVE_GEMINI_MODELS)
            )
            timeout_map = {"fast": 2.2, "balanced": 2.6, "deep": 10.0}
            req_timeout = timeout_map.get(decision.tier, 2.6)

            low_p = (prompt or "").lower()
            explicit_visual_q = extra_image_bytes is not None or (
                screen is not None
                and any(k in low_p for k in ("screen", "شاش", "شايف", "قدامي", "كاميرا", "camera", "صورة", "لقطة"))
            )
            can_hedge = has_groq and decision.tier in {"fast", "balanced", "auto"} and not explicit_visual_q

            if not can_hedge:
                gem_reply = await self._try_gemini_candidates(
                    api_key=settings.gemini_api_key.strip(),
                    candidates=candidates,
                    system_prompt=system_prompt,
                    prompt=model_prompt,
                    history=history,
                    screen=screen,
                    extra_image_bytes=extra_image_bytes,
                    extra_image_mime=extra_image_mime,
                    speed_tier=decision.tier,
                    req_timeout=req_timeout,
                    started=started,
                    has_groq=has_groq,
                    errors=errors,
                    temperature=gen_temp,
                )
                if gem_reply is not None:
                    return gem_reply
            else:
                gem_task = asyncio.create_task(
                    self._try_gemini_candidates(
                        api_key=settings.gemini_api_key.strip(),
                        candidates=candidates,
                        system_prompt=system_prompt,
                        prompt=model_prompt,
                        history=history,
                        screen=screen,
                        extra_image_bytes=extra_image_bytes,
                        extra_image_mime=extra_image_mime,
                        speed_tier=decision.tier,
                        req_timeout=req_timeout,
                        started=started,
                        has_groq=True,
                        errors=errors,
                        temperature=gen_temp,
                    )
                )
                done, _ = await asyncio.wait({gem_task}, timeout=FAST_HEDGE_DELAY_SEC)
                if gem_task in done:
                    gem_reply = gem_task.result()
                    if gem_reply is not None:
                        return gem_reply
                else:
                    groq_already_tried = True
                    groq_task = asyncio.create_task(
                        self._try_groq(
                            settings=settings,
                            system_prompt=system_prompt,
                            prompt=model_prompt,
                            history=history,
                            screen=screen,
                            speed_tier=decision.tier,
                            started=started,
                            errors=errors,
                            hedged=True,
                            temperature=gen_temp,
                        )
                    )
                    pending: set[asyncio.Task[LLMReply | None]] = {gem_task, groq_task}
                    winner: LLMReply | None = None
                    try:
                        while pending and winner is None:
                            finished, pending = await asyncio.wait(
                                pending, return_when=asyncio.FIRST_COMPLETED
                            )
                            for t in finished:
                                try:
                                    res = t.result()
                                except Exception:
                                    res = None
                                if res is not None:
                                    winner = res
                                    break
                    finally:
                        for t in pending:
                            t.cancel()
                            try:
                                await t
                            except (asyncio.CancelledError, Exception):
                                pass
                    if winner is not None:
                        return winner

        # 2. Groq API (Fast Online Fallback)
        if has_groq and not groq_already_tried:
            groq_reply = await self._try_groq(
                settings=settings,
                system_prompt=system_prompt,
                prompt=model_prompt,
                history=history,
                screen=screen,
                speed_tier=decision.tier,
                started=started,
                errors=errors,
                hedged=False,
                temperature=gen_temp,
            )
            if groq_reply is not None:
                return groq_reply

        # 3. OpenRouter API (Online Fallback)
        if settings.openrouter_api_key.strip():
            try:
                text = await self._call_openai_compat(
                    url="https://openrouter.ai/api/v1/chat/completions",
                    api_key=settings.openrouter_api_key.strip(),
                    model_name=settings.openrouter_model,
                    system_prompt=system_prompt,
                    prompt=model_prompt,
                    history=history,
                    screen=screen,
                    extra_headers={"HTTP-Referer": "https://soony.local", "X-Title": "Soony Desktop"},
                    timeout_sec=6.0 if decision.tier in {"fast", "balanced"} else 15.0,
                    temperature=gen_temp,
                )
                latency = (time.perf_counter() - started) * 1000.0
                text = enforce_soony_identity(text, prompt=prompt)
                self.hub.record_ai_metrics("openrouter", latency)
                self.hub.log("ai", "router", f"OpenRouter fallback -> {settings.openrouter_model} ({latency:.0f}ms)")
                return LLMReply(
                    text=text,
                    provider="openrouter",
                    model_used=settings.openrouter_model,
                    speed_tier=decision.tier,
                    latency_ms=round(latency, 1),
                    used_fallback=True,
                )
            except Exception as exc:
                err = f"OpenRouter failed: {exc}"
                errors.append(err)
                self.hub.log("warn", "router", err)

        # 4. Emergency Local Offline Fallback (Ollama with keep_alive=0 to stay <1 GB RAM!)
        if settings.ollama_enabled:
            try:
                text = await self._call_ollama(
                    base_url=settings.ollama_url,
                    model_name=settings.ollama_model,
                    system_prompt=system_prompt,
                    prompt=model_prompt,
                    history=history,
                    screen=screen,
                    extra_image_bytes=extra_image_bytes,
                    extra_image_mime=extra_image_mime,
                    temperature=gen_temp,
                )
                latency = (time.perf_counter() - started) * 1000.0
                text = enforce_soony_identity(text, prompt=prompt)
                self.hub.record_ai_metrics("ollama-offline", latency)
                self.hub.log("ai", "router", f"Ollama offline fallback (keep_alive=0) -> {settings.ollama_model}")
                return LLMReply(
                    text=text,
                    provider="ollama",
                    model_used=settings.ollama_model,
                    speed_tier="offline",
                    latency_ms=round(latency, 1),
                    used_fallback=True,
                )
            except Exception as exc:
                err = f"Ollama offline failed: {exc}"
                errors.append(err)
                self.hub.log("warn", "router", err)

        latency = (time.perf_counter() - started) * 1000.0
        any_key = any(
            [
                settings.gemini_api_key.strip(),
                settings.groq_api_key.strip(),
                settings.openrouter_api_key.strip(),
            ]
        )
        if any_key:
            from audio.voice_pack import match_offline_demo_reply

            demo_reply = match_offline_demo_reply(
                prompt,
                user_name=getattr(settings, "user_name", ""),
                gender=getattr(settings, "voice_gender", "female"),
            )
            if demo_reply:
                self.hub.log("ai", "router", "Offline demo voice-pack fallback matched while providers unreachable")
                return LLMReply(
                    text=demo_reply,
                    provider="offline-demo",
                    model_used="gemini-voice-pack",
                    speed_tier="offline",
                    latency_ms=round(latency, 1),
                    used_fallback=True,
                )
            msg = f"تعذر الاتصال بكل المزودين حالياً. التفاصيل: {' | '.join(errors[:2])}"
        else:
            msg = (
                "لسه مفيش مفتاح API متسجل. افتح «الإعدادات ← الذكاء والـ API» وحط مفتاح Google Gemini المجاني "
                "من Google AI Studio (أو Groq)، أو شغّل Ollama كبديل أوفلاين."
            )

        self.hub.log("error", "router", msg)
        return LLMReply(
            text=msg,
            provider="none",
            model_used="none",
            speed_tier=decision.tier,
            latency_ms=round(latency, 1),
            used_fallback=True,
        )

    async def _call_gemini(
        self,
        api_key: str,
        model_name: str,
        system_prompt: str,
        prompt: str,
        history: list[dict[str, Any]],
        screen: ScreenSnapshot | None,
        extra_image_bytes: bytes | None = None,
        extra_image_mime: str = "image/png",
        speed_tier: str = "balanced",
        timeout_sec: float = 13.0,
        temperature: float | None = None,
    ) -> str:
        client = self._get_gemini_client(api_key)
        contents: list[Any] = []
        for h in history[-20:]:
            role = "user" if h.get("role") == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=h.get("content", ""))]))

        user_parts: list[Any] = [types.Part.from_text(text=prompt)]
        if extra_image_bytes is not None:
            user_parts.append(
                types.Part.from_bytes(data=extra_image_bytes, mime_type=extra_image_mime)
            )
        if screen is not None:
            user_parts.append(
                types.Part.from_bytes(data=screen.jpeg_bytes, mime_type="image/jpeg")
            )
            if screen.window_title or screen.active_process:
                user_parts.append(
                    types.Part.from_text(
                        text=f"[Active Window: {screen.active_process} — {screen.window_title}]"
                    )
                )
        contents.append(types.Content(role="user", parts=user_parts))

        temp = float(temperature) if temperature is not None else _resolve_generation_temperature(prompt)
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "temperature": temp,
        }
        tcfg = _thinking_config_for(model_name, speed_tier)
        if tcfg is not None:
            cfg_kwargs["thinking_config"] = tcfg

        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(**cfg_kwargs),
            ),
            timeout=timeout_sec,
        )
        return (response.text or "").strip() or "مقدرتش أطلع رد نصي من Gemini."

    async def _call_openai_compat(
        self,
        url: str,
        api_key: str,
        model_name: str,
        system_prompt: str,
        prompt: str,
        history: list[dict[str, Any]],
        screen: ScreenSnapshot | None,
        extra_headers: dict[str, str] | None = None,
        extra_image_bytes: bytes | None = None,
        extra_image_mime: str = "image/png",
        timeout_sec: float = 8.0,
        temperature: float | None = None,
    ) -> str:
        import base64

        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for h in history[-20:]:
            role = "user" if h.get("role") == "user" else "assistant"
            messages.append({"role": role, "content": h.get("content", "")})

        if screen is not None or extra_image_bytes is not None:
            parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            if extra_image_bytes is not None:
                b64_extra = base64.b64encode(extra_image_bytes).decode("ascii")
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{extra_image_mime};base64,{b64_extra}"},
                    }
                )
            if screen is not None:
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{screen.base64_jpeg}"},
                    }
                )
            messages.append({"role": "user", "content": parts})
        else:
            messages.append({"role": "user", "content": prompt})

        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)

        temp = float(temperature) if temperature is not None else _resolve_generation_temperature(prompt)
        client = self._get_local_http_client() if _is_loopback_url(url) else self._get_http_client()
        resp = await client.post(
            url,
            headers=headers,
            json={"model": model_name, "messages": messages, "temperature": temp},
            timeout=timeout_sec,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()

    async def _call_ollama(
        self,
        base_url: str,
        model_name: str,
        system_prompt: str,
        prompt: str,
        history: list[dict[str, Any]],
        screen: ScreenSnapshot | None,
        extra_image_bytes: bytes | None = None,
        extra_image_mime: str = "image/png",
        temperature: float | None = None,
    ) -> str:
        await ensure_ollama_running(base_url)
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for h in history[-6:]:
            role = "user" if h.get("role") == "user" else "assistant"
            messages.append({"role": role, "content": h.get("content", "")})

        user_msg: dict[str, Any] = {"role": "user", "content": prompt}
        if screen is not None:
            user_msg["content"] += (
                f"\n[Active App: {screen.active_process} — {screen.window_title}]"
            )
        messages.append(user_msg)

        temp = float(temperature) if temperature is not None else _resolve_generation_temperature(prompt)
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "stream": False,
            # Unload model immediately after responding so normal RAM stays < 1 GB
            "keep_alive": 0,
            "options": {"temperature": temp, "num_thread": 2},
        }
        if os.environ.get("OLLAMA_LLM_LIBRARY", "cpu").lower() == "cpu":
            payload["options"]["num_gpu"] = 0

        client = self._get_local_http_client() if _is_loopback_url(base_url) else self._get_http_client()
        resp = await client.post(
            f"{base_url.rstrip('/')}/api/chat",
            json=payload,
            timeout=12.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("message", {}).get("content", "").strip()
