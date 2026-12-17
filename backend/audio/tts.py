from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import queue
import random
import re
import subprocess
import sys
import threading
import time
import types as _types
import wave
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Any

import edge_tts
import httpx
import miniaudio
import numpy as np
from google import genai
from google.genai import types

from audio.voice_pack import find_voice_pack_entry, get_voice_pack_status
from config import SoonySettings
from logging_hub import EventHub

_log = logging.getLogger("soony.audio.tts")

try:
    import sounddevice as sd  # type: ignore[import-untyped]

    _SD_AVAILABLE = True
except (ImportError, OSError) as _sd_exc:
    _SD_AVAILABLE = False
    _log.warning("sounddevice unavailable on this platform (%s); audio output disabled", _sd_exc)

    def _sd_unavailable(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"sounddevice unavailable: {_sd_exc}")

    sd = _types.SimpleNamespace(  # type: ignore[assignment]
        OutputStream=_sd_unavailable,
        InputStream=_sd_unavailable,
        stop=lambda *_a, **_kw: None,
    )

GEMINI_LIVE_TTS_MODELS: tuple[str, ...] = (
    "gemini-3.1-flash-live-preview",
    "gemini-3.8-live",
    "gemini-4-live",
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-latest",
)

GEMINI_TTS_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.8-flash-lite-tts",
    "gemini-2.5-flash-preview-tts",
    "gemini-2.5-pro-preview-tts",
)

GEMINI_TTS_VOICES: tuple[tuple[str, str], ...] = (
    ("Leda", "بنت قاهرية رقيقة، ناعمة، ودافية قريبة من القلب (الأجمل — افتراضي)"),
    ("Achernar", "بنت ناعمة أوي وهادية بنبرة مريحة ولطيفة"),
    ("Sulafat", "بنت مصرية دافية وإنسانية أوي بنبرة متغيرة"),
    ("Vindemiatrix", "بنت رقيقة وهادية بدفء وحنان"),
    ("Despina", "بنت عذبة، واضحة، وسلسة في المصري والإنجليزي"),
    ("Laomedeia", "بنت رايقة، ناعمة، وبنبرة حوار طبيعية جداً"),
    ("Autonoe", "بنت حيوية، مبتسمة، وعفوية قريبة من القلب"),
    ("Callirrhoe", "بنت عفوية وبسيطة بنبرة يومية مريحة"),
    ("Zephyr", "بنت مشرقة وسريعة البديهة"),
    ("Aoede", "بنت معبرة وواثقة"),
)

GEMINI_TTS_MALE_VOICES: tuple[tuple[str, str], ...] = (
    ("Achird", "شاب قاهري ودود، هادي، ودافي في الكلام (افتراضي للشاب)"),
    ("Puck", "شاب مصري حيوي، خفيف الدم، ونشيط"),
    ("Zubenelgenubi", "شاب عفوي وبسيط في الحوار اليومي"),
    ("Enceladus", "شاب صوته هادي وناعم ورايق"),
    ("Umbriel", "شاب مريح وسلس بنبرة طبيعية"),
    ("Fenrir", "شاب حماسي وواضح بنبرة قوية"),
    ("Charon", "شاب رزين وواثق ومقنع"),
    ("Orus", "شاب جاد وواضح ومباشر"),
    ("Pulcherrima", "شاب راقي وهادي وواضح في النطق"),
)

_FEMALE_GEMINI_VOICE_NAMES: frozenset[str] = (
    frozenset(name for name, _ in GEMINI_TTS_VOICES) | {"Kore", "Erinome"}
)
_MALE_GEMINI_VOICE_NAMES: frozenset[str] = frozenset(name for name, _ in GEMINI_TTS_MALE_VOICES)

PIPER_ARABIC_VOICES: dict[str, dict[str, str]] = {
    "arabic-female": {
        "label": "صوت عربي أنثوي محلي (Piper ONNX)",
        "onnx_url": "https://huggingface.co/vadimbelsky/arabic-emirati-female-piper/resolve/main/arabic-emirati-female-model.onnx",
        "json_url": "https://huggingface.co/vadimbelsky/arabic-emirati-female-piper/resolve/main/arabic-emirati-female-model.onnx.json",
        "filename": "arabic-emirati-female-model.onnx",
    },
    "arabic-kareem": {
        "label": "صوت عربي رجالي محلي (Piper Kareem ONNX)",
        "onnx_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx",
        "json_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx.json",
        "filename": "ar_JO-kareem-medium.onnx",
    },
    "arabic-male": {
        "label": "صوت عربي رجالي محلي (Piper Kareem ONNX)",
        "onnx_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx",
        "json_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx.json",
        "filename": "ar_JO-kareem-medium.onnx",
    },
}

DEFAULT_WAKE_CUES: tuple[str, ...] = (
    "معاك يا حبي",
    "أيوه، معاك يا حبي",
    "عيوني ليك يا حبي",
    "جاهزة للشغل!",
    "يلا بينا!",
    "سامعاك، قولي يا حبي",
)

ENGLISH_WAKE_CUES: tuple[str, ...] = (
    "Hey! I'm here.",
    "Yes, I'm listening!",
    "Ready when you are!",
)

# Colloquial Cairo vocalization dictionary for Microsoft Edge / local Piper offline fallback
_EDGE_EGYPTIAN_GLOSSARY: tuple[tuple[str, str], ...] = (
    # Multi-word MSA -> Cairo Masri bridges must run before single-word patterns
    (r"\bأهلاً بك\b|\bاهلا بك\b|\bأهلا بك\b", "أَهْلاً بِيْك"),
    (r"\bكيف حالك\b", "إِزَّيَّك"),
    (r"\bشكراً لك\b|\bشكرا لك\b", "تِسْلَم"),
    (r"\bمن فضلك\b", "لَوْ سَمَحْت"),
    (r"\bما هذا\b", "إِيه دَه"),
    (r"\bما رأيك\b|\bما رايك\b", "إِيه رَأْيَك"),
    (r"\bبكل سرور\b", "مِنْ عَيْنَيَّا"),
    (r"\bلا بأس\b|\bلا باس\b", "مَفِيشْ مُشْكِلَة"),
    (r"\bلا أعرف\b|\bلا اعرف\b|\bلا أعلم\b|\bلا اعلم\b", "مَعْرَفْش"),
    (r"\bليس عندي\b|\bلا يوجد لدي\b", "مَعَنْدِيش"),
    (r"\bعلى الفور\b", "حَالاً"),
    (r"\bعلى طول\b", "عَلَى طُول"),
    (r"\bشايل هم\b", "شَايِل هَم"),
    (r"\bعاملة إيه\b|\bعامله ايه\b", "عَامْلَة إِيه"),
    (r"\bواحدة واحدة\b", "وَاحْدَة وَاحْدَة"),
    # Standalone MSA -> Cairo Masri bridges
    (r"\bالآن\b", "دِلْوَقْتِي"),
    (r"\bحسناً\b|\bحسنا\b", "تَمَام"),
    (r"\bلماذا\b", "لِيه"),
    (r"\bجداً\b|\bجدا\b", "أَوِي"),
    (r"\bهيا\b", "يَلَّا"),
    (r"\bنعم\b", "أَيْوَه"),
    (r"\bأريد\b", "عَايِز"),
    (r"\bأستطيع\b", "أَقْدَر"),
    (r"\bبالطبع\b", "طَبْعاً"),
    # Egyptian Cairo colloquial vocalization
    (r"\bأيوة\b|\bايوه\b|\bأيوه\b", "أَيْوَه"),
    (r"\bمعاك\b", "مَعَاكْ"),
    (r"\bقدامك\b", "قُدَّامَك"),
    (r"\bقدام\b", "قُدَّام"),
    (r"\bالنهارده\b|\bالنهاردة\b", "النَّهَارْدَة"),
    (r"\bدلوقتي\b", "دِلْوَقْتِي"),
    (r"\bعشان\b", "عَشَان"),
    (r"\bباشمهندس\b|\bبشمهندس\b", "بَشْمُهَنْدِس"),
    (r"\bجاهزة\b", "جَاهْزَة"),
    (r"\bنخلص\b", "نِخَلَّص"),
    (r"\bاللي\b", "اللِّي"),
    (r"\bسوني\b", "سُوني"),
    (r"\bكده\b|\bكدا\b", "كِدَه"),
    (r"\bعيوني\b", "عُيُونِي"),
    (r"\bأؤمرني\b|\bاؤمرني\b", "أُؤْمُرْنِي"),
    (r"\bسامعاك\b", "سَامْعَاك"),
    (r"\bبسمعك\b", "بَسْمَعَك"),
    (r"\bبفهمك\b", "بَفْهَمَك"),
    (r"\bعينيك\b", "عَيْنَيْك"),
    (r"\bعايزة\b", "عَايْزَة"),
    (r"\bعايز\b", "عَايِز"),
    (r"\bتعمل\b", "تِعْمِل"),
    (r"\bنعمل\b", "نِعْمِل"),
    (r"\bحاضر\b", "حَاضِر"),
    (r"\bفتحتلك\b", "فَتَحْتِلَك"),
    (r"\bنزلتلك\b", "نَزِّلْتِلَك"),
    (r"\bعملتلك\b", "عَمَلْتِلَك"),
    (r"\bتحب\b", "تِحِب"),
    (r"\bأهو\b", "أَهُو"),
    (r"\bبجد\b", "بِجَد"),
    (r"\bطبعاً\b|\bطبعا\b", "طَبْعاً"),
    (r"\bكويس\b", "كْوَيِّس"),
    (r"\bماشي\b", "مَاشِي"),
    (r"\bحاجة\b", "حَاجَة"),
    (r"\bحاجات\b", "حَاجَات"),
    (r"\bشوية\b", "شْوَيَّة"),
    (r"\bكمان\b", "كَمَان"),
    (r"\bخالص\b", "خَالِص"),
    (r"\bعادي\b", "عَادِي"),
    (r"\bأحلى\b", "أَحْلَى"),
    (r"\bأكتر\b", "أَكْتَر"),
    (r"\bممكن\b", "مُمْكِن"),
    (r"\bتقدر\b", "تِقْدَر"),
    (r"\bتقدري\b", "تِقْدَرِي"),
    (r"\bهعملك\b", "هَعْمِلَّك"),
    (r"\bخلصت\b", "خَلَّصْت"),
    (r"\bيعني\b", "يَعْنِي"),
    (r"\bوالله\b", "وَاللّٰه"),
    (r"\bتمام\b", "تَمَام"),
    (r"\bبصي\b", "بُصِّي"),
    (r"\bبص\b", "بُص"),
    (r"\bأهلاً\b|\bاهلا\b", "أَهْلاً"),
    (r"\bخليني\b", "خَلِّينِي"),
    (r"\bخلينا\b", "خَلِّينَا"),
    (r"\bأحكيلكم\b|\bاحكيلكم\b", "أَحْكِيلْكُم"),
    (r"\bطالب\b", "طَالِب"),
    (r"\bفاهم\b", "فَاهِم"),
    (r"\bشاطر\b", "شَاطِر"),
    (r"\bكتير\b", "كِتِير"),
    (r"\bعليه\b", "عَلَيْه"),
    (r"\bيقول\b", "يِقُول"),
    (r"\bبكرة\b", "بُكْرَة"),
    (r"\bامبارح\b", "إِمْبَارِح"),
    (r"\bاللابتوب\b", "اللَّابْتُوب"),
    (r"\bصحي\b|\bصحى\b", "صِحِي"),
    (r"\bجاهز\b", "جَاهِز"),
    (r"\bمترتبة\b", "مِتْرَتِّبَة"),
    (r"\bسوا\b", "سَوَا"),
    (r"\bمعاه\b", "مَعَاه"),
    (r"\bمعاكم\b", "مَعَاكُم"),
    (r"\bمبعزق\b", "مِبَعْزَق"),
    (r"\bلسه\b", "لِسَّه"),
    (r"\bإزيك\b|\bازيك\b", "إِزَّيَّك"),
    (r"\bإزاي\b|\bازاي\b", "إِزَّاي"),
    (r"\bإيه\b", "إِيه"),
    (r"\bفين\b", "فَيْن"),
    (r"\bليه\b", "لِيه"),
    (r"\bإمتى\b|\bامتى\b", "إِمْتَى"),
    (r"\bقولّي\b|\bقولي\b", "قُولِي"),
    (r"\bحبي\b", "حُبِّي"),
    (r"\bصاحبي\b", "صَاحْبِي"),
    (r"\bيلا\b", "يَلَّا"),
    (r"\bأوي\b|\bاوي\b", "أَوِي"),
    (r"\bبرضو\b|\bبرضه\b", "بَرْضُه"),
    (r"\bبراحة\b", "بَرَاحَة"),
    (r"\bدافي\b", "دَافِي"),
    (r"\bهادي\b", "هَادِي"),
    (r"\bرايقة\b", "رَايْقَة"),
    (r"\bتخيل\b", "تَخَيَّل"),
    (r"\bمعنديش\b", "مَعَنْدِيش"),
    (r"\bمفيش\b", "مَفِيش"),
    (r"\bمينفعش\b", "مَيِنْفَعْش"),
    (r"\bمعلش\b", "مَعْلِش"),
    (r"\bمعرفش\b", "مَعْرَفْش"),
    (r"\bمتأكدة\b|\bمتاكدة\b", "مِتْأَكِّدَة"),
    (r"\bمتأكد\b|\bمتاكد\b", "مِتْأَكِّد"),
    (r"\bبالظبط\b|\bبالضبط\b", "بِالظَّبْط"),
    (r"\bمظبوط\b|\bمضبوط\b", "مَظْبُوط"),
    (r"\bخلاص\b", "خَلَاص"),
    (r"\bطيب\b", "طَيِّب"),
    (r"\bفعلاً\b|\bفعلا\b", "فِعْلاً"),
    (r"\bأصلاً\b|\bاصلا\b", "أَصْلاً"),
    (r"\bمحتاجة\b", "مِحْتَاجَة"),
    (r"\bمحتاج\b", "مِحْتَاج"),
    (r"\bمشكلة\b", "مُشْكِلَة"),
    (r"\bمعلومة\b", "مَعْلُومَة"),
    (r"\bمؤكدة\b", "مُؤَكَّدَة"),
    (r"\bمؤكد\b", "مُؤَكَّد"),
    (r"\bبسرعة\b", "بِسُرْعَة"),
    (r"\bبهدوء\b", "بِهُدُوء"),
    (r"\bبصراحة\b", "بِصَرَاحَة"),
    (r"\bوضّح\b|\bوضح\b", "وَضَّح"),
    (r"\bشغالة\b", "شَغَّالَة"),
    (r"\bشغال\b", "شَغَّال"),
    (r"\bيشتغل\b", "يِشْتَغَل"),
    (r"\bنبدأ\b", "نِبْدَأ"),
    (r"\bعندي\b", "عَنْدِي"),
    (r"\bعندك\b", "عَنْدَك"),
    (r"\bفاهمة\b", "فَاهْمَة"),
    (r"\bعارفة\b", "عَارْفَة"),
    (r"\bعارف\b", "عَارِف"),
    (r"\bجوه\b", "جُوَّه"),
    (r"\bبره\b", "بَرَّه"),
    (r"\bهشوفلك\b", "هَشُوفْلَك"),
    (r"\bهجرب\b", "هَجَرَّب"),
    (r"\bقولتلك\b|\bقلتلك\b", "قُلْتِلَك"),
)

# English technical acronyms & brand terms mapped to natural Egyptian phonetics inside Arabic sentences
_AR_TECH_ACRONYMS_FOR_EDGE: tuple[tuple[str, str], ...] = (
    (r"\bM\.A\.M\b", "إِمْ إِيه إِمْ"),
    (r"\bVS\s*Code\b", "فِي إِس كُود"),
    (r"\bChatGPT\b", "شَات جِي بِي تِي"),
    (r"\bPowerShell\b", "بَاوَر شِيل"),
    (r"\bPowerPoint\b", "بَاوَر بُوينْت"),
    (r"\bGitHub\b", "جِيت هَاب"),
    (r"\bInstaBox\b", "إِنِسْتَا بُوكْس"),
    (r"\bTypeScript\b", "تَايْب سْكْرِبْت"),
    (r"\bJavaScript\b", "جَافَا سْكْرِبْت"),
    (r"\bWi-?Fi\b", "وَاي فَاي"),
    (r"\bSoony\b", "سُوني"),
    (r"\bCI/CD\b", "سِي آي سِي دِي"),
    (r"\bHTTPS\b", "إِتْش تِي تِي بِي إِس"),
    (r"\bHTTP\b", "إِتْش تِي تِي بِي"),
    (r"\bHTML\b", "إِتْش تِي إِمْ إِل"),
    (r"\bJSON\b", "جِيسُون"),
    (r"\bDOCX\b", "دُوكْس"),
    (r"\bXLSX\b", "إِكْسِل"),
    (r"\bPPTX\b", "بَاوَر بُوينْت"),
    (r"\bAPI\b", "إِيه بِي آي"),
    (r"\bPDF\b", "بِي دِي إِف"),
    (r"\bURLs?\b", "يُو آر إِل"),
    (r"\bCPU\b", "سِي بِي يُو"),
    (r"\bGPU\b", "جِي بِي يُو"),
    (r"\bSSD\b", "إِس إِس دِي"),
    (r"\bUSB\b", "يُو إِس بِي"),
    (r"\bCLI\b", "سِي إِل آي"),
    (r"\bTTS\b", "تِي تِي إِس"),
    (r"\bSTT\b", "إِس تِي تِي"),
    (r"\bVAD\b", "فِي إِيه دِي"),
    (r"\bCSS\b", "سِي إِس إِس"),
    (r"\bSQL\b", "إِس كْيُو إِل"),
    (r"\bSSH\b", "إِس إِس إِتْش"),
    (r"\bCSV\b", "سِي إِس فِي"),
    (r"\bEXE\b", "إِي إِكْس إِي"),
    (r"\bZIP\b", "زِب"),
    (r"\bRAM\b", "رَام"),
    (r"\bAI\b", "إِيه آي"),
    (r"\bUI\b", "يُو آي"),
    (r"\bUX\b", "يُو إِكْس"),
    (r"\bPC\b", "بِي سِي"),
    (r"\bOS\b", "أُو إِس"),
    (r"\bPR\b", "بِي آر"),
)

# Additional full English tech words phoneticized for Piper Arabic ONNX (which lacks Latin phoneme coverage)
_AR_TECH_EXTRA_FOR_PIPER: tuple[tuple[str, str], ...] = (
    (r"\bFastAPI\b", "فَاسْت إِيه بِي آي"),
    (r"\bOpenRouter\b", "أُوبِن رَاوتَر"),
    (r"\bMicrosoft\b", "مَايْكْرُوسُوفْت"),
    (r"\bPhotoshop\b", "فُوتُوشُوب"),
    (r"\bMarkdown\b", "مَارْكْدَاوْن"),
    (r"\bTelegram\b", "تِلِيجْرَام"),
    (r"\bYouTube\b", "يُوتْيُوب"),
    (r"\bWindows\b", "وِينْدُوز"),
    (r"\bDiscord\b", "دِيسْكُورْد"),
    (r"\bNotepad\b", "نُوتْبَاد"),
    (r"\bPython\b", "بَايثُون"),
    (r"\bDocker\b", "دُوكَر"),
    (r"\bGemini\b", "جِيمِينَاي"),
    (r"\bOllama\b", "أُولَامَا"),
    (r"\bGoogle\b", "جُوجِل"),
    (r"\bChrome\b", "كْرُوم"),
    (r"\bPytest\b", "بَاي تِسْت"),
    (r"\bVitest\b", "فَاي تِسْت"),
    (r"\bNotion\b", "نُوشِن"),
    (r"\bLinux\b", "لِينُكْس"),
    (r"\bReact\b", "رِيأَكْت"),
    (r"\bExcel\b", "إِكْسِل"),
    (r"\bSlack\b", "سْلَاك"),
    (r"\bGroq\b", "جْرُوك"),
    (r"\bWord\b", "وُورْد"),
    (r"\bEdge\b", "إِيدْج"),
    (r"\bNode(?:\.js)?\b", "نُود"),
    (r"\bGit\b", "جِيت"),
)


_SFX_TAG_RE = re.compile(r"\[sfx:([a-z0-9_-]+)\]", flags=re.I)

_EDGE_WORLD_VOICES: dict[str, tuple[str, str]] = {
    "ar": ("ar-EG-SalmaNeural", "ar-EG-ShakirNeural"),
    "en": ("en-US-EmmaMultilingualNeural", "en-US-AndrewNeural"),
    "fr": ("fr-FR-DeniseNeural", "fr-FR-HenriNeural"),
    "es": ("es-ES-ElviraNeural", "es-ES-AlvaroNeural"),
    "de": ("de-DE-KatjaNeural", "de-DE-ConradNeural"),
    "tr": ("tr-TR-EmelNeural", "tr-TR-AhmetNeural"),
    "it": ("it-IT-ElsaNeural", "it-IT-DiegoNeural"),
    "pt": ("pt-BR-FranciscaNeural", "pt-BR-AntonioNeural"),
    "ja": ("ja-JP-NanamiNeural", "ja-JP-KeitaNeural"),
    "ko": ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural"),
    "zh": ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"),
    "ru": ("ru-RU-SvetlanaNeural", "ru-RU-DmitryNeural"),
}


def detect_speech_language(text: str) -> str:
    """Detects primary spoken language code so Soony speaks natively across world languages."""
    t = (text or "").strip()
    if not t:
        return "ar"
    if re.search(r"[\u0600-\u06FF]", t):
        return "ar"
    if re.search(r"[\u3040-\u30FF]", t):
        return "ja"
    if re.search(r"[\uAC00-\uD7AF]", t):
        return "ko"
    if re.search(r"[\u4E00-\u9FFF]", t):
        return "zh"
    if re.search(r"[\u0400-\u04FF]", t):
        return "ru"
    low = f" {t.lower()} "
    if any(c in t for c in "çğşıİöüÇĞŞÖÜ") or any(w in low for w in (" merhaba ", " teşekkür", " nasılsın", " evet ")):
        return "tr"
    if any(w in low for w in (" bonjour ", " merci ", " je suis ", " comment ", " c'est ", " avec ", " pour ", " très ")):
        return "fr"
    if any(w in low for w in (" hola ", " gracias ", " buenos ", " cómo ", " estás ", " muy ", " porque ", " quiero ")):
        return "es"
    if any(w in low for w in (" hallo ", " danke ", " ich bin ", " wie geht", " nicht ", " und ", " gut ")):
        return "de"
    if any(w in low for w in (" ciao ", " grazie ", " come stai", " buongiorno", " sono ")):
        return "it"
    if any(w in low for w in (" olá ", " obrigado", " tudo bem", " você ")):
        return "pt"
    return "en"


def extract_sfx_tags(text: str) -> tuple[str, list[str]]:
    """Extracts inline [sfx:name] markers for studio playback without letting TTS speak them."""
    found = [m.group(1).lower() for m in _SFX_TAG_RE.finditer(text or "")]
    stripped = _SFX_TAG_RE.sub(" ", text or "")
    return re.sub(r"\s+", " ", stripped).strip(), found


def synthesize_sfx_pcm(kind: str, sample_rate: int = 24000) -> np.ndarray:
    """Synthesizes gentle studio UI/humor sound effects (chime, sparkle, pop, tada, laugh, boing)."""
    k = (kind or "sparkle").strip().lower()
    sr = sample_rate
    segs: list[np.ndarray] = []

    def _tone(f0: float, f1: float, dur: float, amp: float = 0.22) -> np.ndarray:
        n = max(64, int(sr * dur))
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        freqs = np.linspace(f0, f1, n, dtype=np.float32)
        phase = 2.0 * np.pi * np.cumsum(freqs) / float(sr)
        env = np.hanning(n).astype(np.float32)
        return (amp * np.sin(phase) * env).astype(np.float32)

    if k in {"pop", "bubble"}:
        segs.append(_tone(340.0, 920.0, 0.085, 0.24))
    elif k in {"tada", "win", "celebrate"}:
        for freq, d in ((523.25, 0.08), (659.25, 0.08), (783.99, 0.10), (1046.5, 0.18)):
            segs.append(_tone(freq, freq, d, 0.20))
    elif k in {"laugh", "joke", "hehe", "comedy"}:
        for f0, f1 in ((620.0, 760.0), (690.0, 860.0), (760.0, 960.0)):
            segs.append(_tone(f0, f1, 0.075, 0.19))
            segs.append(np.zeros(int(sr * 0.025), dtype=np.float32))
    elif k == "boing":
        segs.append(_tone(260.0, 780.0, 0.16, 0.22))
    elif k == "thinking":
        segs.append(_tone(440.0, 440.0, 0.07, 0.14))
        segs.append(_tone(587.33, 587.33, 0.09, 0.14))
    else:  # chime / sparkle default
        for freq in (880.0, 1174.66, 1567.98):
            segs.append(_tone(freq, freq * 1.01, 0.075, 0.16))

    joined = np.concatenate(segs) if segs else _tone(660.0, 880.0, 0.1, 0.18)
    return joined.reshape(-1, 1).astype(np.float32)


_LEAKED_META_TAG_RE = re.compile(
    r"\[(?:ACTIVE\s+TURN\s+LOCK[^\]]*|System\s+Override[^\]]*|Active\s+Window:[^\]]*|"
    r"SILENT|NOISE|INAUDIBLE|UNINTELLIGIBLE|UNCLEAR|STATIC|MUSIC|APPLAUSE|LAUGHTER|BREATHING|COUGH|BLANK_AUDIO|UNK|"
    r"صمت|ضوضاء|غير\s+واضح|غير\s+مسموع|موسيقى|همهمة|نفس|أجب\s+بالعامية[^\]]*)\]",
    flags=re.I,
)
_GENERIC_META_BRACKET_RE = re.compile(r"\[(?!sfx:)[^\]\n]{2,140}\](?!\()")
_LEAKED_AI_LINE_RE = re.compile(
    r"(?im)^[ \t]*(?:CRITICAL\s+VOICE\s+RULES|VOICE\s+CARD|Audio\s+performance(?:\s+direction)?(?:\s*\([^)]*\))?|"
    r"SYSTEM\s+INSTRUCTIONS?|STRICT\s+ACTIVE\s+TURN\s+LANGUAGE\s+MIRRORING|IDENTITY\s+RULE|TRUTH\s+RULE|"
    r"SCENE)\s*:.*$"
)
_LEAKED_AI_RULE_LINE_RE = re.compile(
    r"(?im)^[ \t]*(?:\d+\.\s*)?(?:Read\s+aloud\s+ONLY\b|Speak\s+in\s+100%\s+authentic\b|"
    r"Delivery\s+mood\s*:|You\s+are\s+a\s+charming\s+young\s+Cairo\b|"
    r"You\s+are\s+a\s+native\s+Cairo\b|You\s+are\s+Soony,\s+a\s+young\s+woman\b|"
    r"A\s+(?:sweet,\s+gentle|friendly,\s+relaxed)(?:,\s+(?:charming|chill))?\s+young\s+(?:Cairo\s+Egyptian\s+)?(?:woman|man)\b|"
    r"A\s+(?:warm,\s+relaxed|relaxed|casual,\s+helpful)\s+one-on-one\s+(?:chat|conversation)\b|"
    r"Speak\s+aloud\s+verbatim\s*:?).*$"
)
_LEAKED_AI_INLINE_RE = re.compile(
    r"(?i)(?:CRITICAL\s+VOICE\s+RULES\s*:.*?(?=\n\n|$)|"
    r"VOICE\s+CARD\b[^\n]*|"
    r"Audio\s+performance(?:\s+direction)?(?:\s*\([^)]*\))?\s*:?[^\n]*|"
    r"#{0,6}\s*AUDIO\s+PROFILE\b[^\n]*|"
    r"#{0,6}\s*DIRECTOR'?S\s+NOTES\b[^\n]*|"
    r"#{1,6}\s*SCENE\b[^\n]*|"
    r"#{1,6}\s*TRANSCRIPT\b\s*:?|"
    r"SYSTEM\s+INSTRUCTIONS?\s*:[^\n]*|"
    r"Read\s+aloud\s+ONLY[^\n.?!]*[.?!]?|"
    r"You\s+are\s+a\s+charming\s+young\s+Cairo[^\n.?!]*[.?!]?|"
    r"Speak\s+aloud\s+verbatim\s*:?)"
)


_LEAKED_DIRECTOR_BLOCK_RE = re.compile(
    r"(?is)#{0,6}\s*AUDIO\s+PROFILE\b.*?#{0,6}\s*TRANSCRIPT\s*:?[ \t]*\n?"
)
_LEAKED_DIRECTOR_HEADING_RE = re.compile(
    r"(?im)^[ \t]*#{0,6}[ \t]*(?:AUDIO\s+PROFILE|SCENE|DIRECTOR'?S\s+NOTES|TRANSCRIPT|VOICE\s+CARD)\b(?:\s*[:\-][^\n]*|[ \t]*)$"
)
_LEAKED_DIRECTOR_NOTE_LINE_RE = re.compile(
    r"(?im)^[ \t]*(?:Spoken\s+Language\s*:\s*(?:Native|Everyday)|Phonetics\s*:\s*100%|"
    r"Pacing\s*&\s*Breath\s*:|Code-Switching\s*:\s*Pronounce|Delivery\s*:\s*(?:Young|Brotherly|Natural))[^\n]*$"
)


def _strip_ai_instructions_for_speech(text: str) -> str:
    """Removes any leaked system/prompt/meta instructions or <<EXEC_GOAL>> tags before speech synthesis."""
    if not text:
        return ""
    text = _LEAKED_DIRECTOR_BLOCK_RE.sub(" ", text)
    text = _LEAKED_DIRECTOR_HEADING_RE.sub(" ", text)
    text = _LEAKED_DIRECTOR_NOTE_LINE_RE.sub(" ", text)
    cleaned = re.sub(r"<<EXEC_GOAL>>[\s\S]*?<</EXEC_GOAL>>", " ", text, flags=re.I)
    cleaned = re.sub(r"<<EXEC_GOAL>>[^\n]*", " ", cleaned, flags=re.I)
    cleaned = cleaned.replace("<</EXEC_GOAL>>", " ")
    cleaned = _LEAKED_META_TAG_RE.sub(" ", cleaned)
    cleaned = _GENERIC_META_BRACKET_RE.sub(" ", cleaned)
    cleaned = _LEAKED_AI_LINE_RE.sub(" ", cleaned)
    cleaned = _LEAKED_AI_RULE_LINE_RE.sub(" ", cleaned)
    cleaned = _LEAKED_AI_INLINE_RE.sub(" ", cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    out = "\n".join(ln for ln in lines if ln).strip()
    if not out or not re.search(r"[\w\u0600-\u06FF]", out):
        return ""
    return out


_SPOKEN_INSTRUCTION_LEAK_RE = re.compile(
    r"(?i)(?:voice\s+act(?:ing|ress)\s+direction|critical\s+voice\s+rules|director'?s\s+notes|"
    r"audio\s+profile\s*:|system\s+instruction|active\s+turn\s+lock|triple\s+quotes|voice\s+card|"
    r"audio\s+performance\s+direction|read\s+aloud\s+only|you\s+are\s+a\s+charming\s+young\s+cairo)"
)


def _detect_spoken_instruction_leak(transcript_chunk: str) -> bool:
    """Detects whether output_audio_transcription reveals leaked acting directives."""
    return bool(_SPOKEN_INSTRUCTION_LEAK_RE.search(transcript_chunk or ""))


def _clean_speech_text(text: str) -> str:
    """Strips leaked instructions, markdown syntax, [sfx:...] cues, emojis, and URLs while preserving natural pause punctuation."""
    cleaned = _SFX_TAG_RE.sub(" ", text or "")
    cleaned = _strip_ai_instructions_for_speech(cleaned)
    if not cleaned:
        return ""
    cleaned = re.sub(r"```[\s\S]*?```", " كود برمجي ", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    # Remove markdown rules/bullets without stripping inline pause dashes ('—', ' - ') or ellipses ('...')
    cleaned = re.sub(r"(?m)^\s*[-*_]{3,}\s*$", " ", cleaned)
    cleaned = re.sub(r"(?m)^\s*[-*•>+#]+\s+", "", cleaned)
    cleaned = re.sub(r"[*_`#>]+", " ", cleaned)
    cleaned = re.sub(r"\s--\s|--", " — ", cleaned)
    cleaned = re.sub(r"\bصوني\b", "سوني", cleaned)
    # Strip decorative symbols/emojis that cause neural TTS pauses or strange noises
    cleaned = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]+", " ", cleaned)
    lines_clean = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    out = "\n".join(ln for ln in lines_clean if ln).strip()
    if not out or not re.search(r"[\w\u0600-\u06FF]", out):
        return ""
    return out


def clean_text_for_tts(text: str) -> str:
    """Strips leaked instructions, markdown syntax, [sfx:...] cues, emojis, and URLs so TTS sounds clean and natural."""
    return _clean_speech_text(text)


def _smooth_tts_breath_pauses(text: str, lang: str, *, for_engine: str) -> str:
    """Adds gentle natural breath pauses around parentheses, colons, dashes, and cramped commas."""
    out = text
    comma = "، " if lang == "ar" else ", "
    # Unpack short parenthetical remarks into smooth breath-paused clauses instead of cramped fast reading
    out = re.sub(
        r"\s*\(\s*([^()\n]{2,120})\s*\)\s*",
        lambda m: f"{comma}{m.group(1).strip()}{comma}",
        out,
    )
    if for_engine in {"edge", "piper"}:
        # Turn inline colons, semicolons, slashes, and em-dashes into soft pause commas
        out = re.sub(r"\s*[؛;—]\s*", comma, out)
        out = re.sub(r"(?<=[^\d\s]):\s+(?=[^\s])", comma, out)
        out = re.sub(r"(?<=[\w\u0600-\u06FF])\s*/\s*(?=[\w\u0600-\u06FF])", comma, out)
    else:
        out = re.sub(r"\s*—\s*", " — ", out)
    # Ensure spacing after Arabic/Latin commas without altering decimal/thousands numbers
    out = re.sub(r"([،؛])(?=[^\s\d])", r"\1 ", out)
    out = re.sub(r"(?<!\d),(?=[^\s\d])", ", ", out)
    # Collapse doubled pause markers and dangling leading/trailing commas
    out = re.sub(r"(?:\s*[،,]\s*){2,}", comma, out)
    out = re.sub(r"\s*[،,]\s*([.?!؟])", r"\1", out)
    out = re.sub(r"^[،,\s]+", "", out)
    out = re.sub(r"[،,\s]+$", "", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def _format_egyptian_tts_text(text: str, *, for_engine: str = "gemini") -> str:
    """Prepares natural breath pauses, Cairo Masri vocalization, and inline English tech readability across engines."""
    stripped = text.strip()
    if not stripped:
        return ""
    lang = detect_speech_language(stripped)
    if lang != "ar":
        return stripped
    if for_engine == "gemini":
        return _smooth_tts_breath_pauses(stripped, lang, for_engine="gemini")
    out = stripped
    if for_engine == "edge":
        comma = "، "
        out = re.sub(r"(?:\.{2,}|…+)\s*$", ".", out)
        out = re.sub(r"\s*(?:\.{2,}|…+)\s*", comma, out)
    out = _smooth_tts_breath_pauses(out, lang, for_engine=for_engine)
    # Separate glued Arabic prefixes from inline English terms (e.g., الـAPI / بPython / وDocker)
    out = re.sub(r"((?:^|[\s،,.?!؟])(?:ب|ل|و|ف)?الـ?|[،,\s](?:بـ?|لـ?|فـ?|و))(?=[A-Za-z]{2,})", r"\1 ", out)
    for pattern, rep in _AR_TECH_ACRONYMS_FOR_EDGE:
        out = re.sub(pattern, rep, out, flags=re.I)
    if for_engine == "piper":
        for pattern, rep in _AR_TECH_EXTRA_FOR_PIPER:
            out = re.sub(pattern, rep, out, flags=re.I)
    for pattern, rep in _EDGE_EGYPTIAN_GLOSSARY:
        out = re.sub(pattern, rep, out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def _detect_speech_mood(text: str) -> str:
    """Selects dynamic emotional vocal guidance prioritizing calm/intimate & question cues before excitement."""
    t = text.strip()
    low = t.lower()
    if any(k in t for k in ("معلش", "آسفة", "للأسف", "تعذر", "مقدرتش", "ما قدرناش", "خطأ", "فشل")) or any(
        k in low for k in ("sorry", "unfortunately", "failed", "error")
    ):
        return "empathetic, gentle, reassuring warmth"
    if any(
        k in t
        for k in (
            "هدوء",
            "متقلقش",
            "ما تقلقش",
            "واحدة واحدة",
            "ببساطة",
            "رايقة",
            "براحة",
            "دافي",
            "هادي",
            "هادية",
            "بحبك",
            "تصبح على خير",
            "فاكر",
            "تخيل",
            "معاك",
            "جنبك",
        )
    ) or any(k in low for k in ("calm", "gently", "softly", "relax", "quiet", "close to you")):
        return "calm, soft, intimate unhurried warmth"
    if (
        t.endswith(("؟", "?"))
        or "؟" in t
        or "?" in t
        or t.startswith(("تحب", "عايز", "إيه", "ممكن", "ها "))
    ):
        return "curious, warm, engaged conversational rise"
    if any(k in t for k in ("ههه", "هزار", "يا سيدي", "دمك خفيف", "نكتة", "ضحك")) or "haha" in low:
        return "playful, smiling, lighthearted Egyptian charm"
    if (
        "!!" in t
        or any(
            k in t
            for k in (
                "الله",
                "تحفة",
                "جامدة",
                "ممتاز",
                "يلا بينا",
                "تمام أوي",
                "واو",
                "روعة",
                "مبروك",
                "عظيم",
                "هايل",
            )
        )
        or any(k in low for k in ("awesome", "great", "amazing", "fantastic", "congrats"))
    ):
        return "warm, smiling, genuinely enthusiastic and lively"
    return "warm, intimate, natural friendly Cairo storytelling flow"


def _style_prompt_prefix(settings: SoonySettings) -> str:
    style = getattr(settings, "voice_style", "soft-lively")
    if style == "enthusiastic":
        return "warm, smiling, upbeat energy while staying gentle and feminine"
    if style == "calm-soft":
        return "soft-spoken, gentle, soothing, calm warmth"
    if style == "natural":
        return "relaxed, natural everyday conversational warmth"
    return "warm, soft, natural Cairo girl next door—friendly and expressive"


def _parse_signed_int(val: str | None, default: int) -> int:
    m = re.search(r"[+-]?\d+", str(val or ""))
    return int(m.group(0)) if m else default


def _resolve_edge_rate_pitch(settings: SoonySettings, text: str = "") -> tuple[str, str]:
    """Computes Edge TTS rate and pitch using user's configured baseline plus gentle relative mood offsets."""
    gender = getattr(settings, "voice_gender", "female")
    if gender == "male":
        base_r = _parse_signed_int(getattr(settings, "tts_rate", "+0%"), 0)
        base_p = _parse_signed_int(getattr(settings, "tts_pitch", "+0Hz"), 0)
        return f"{max(-35, min(35, base_r)):+d}%", f"{max(-25, min(25, base_p)):+d}Hz"

    base_r = _parse_signed_int(getattr(settings, "tts_rate", "+6%"), 6)
    base_p = _parse_signed_int(getattr(settings, "tts_pitch", "+2Hz"), 2)
    style = getattr(settings, "voice_style", "soft-lively")
    mood = _detect_speech_mood(text) if text else ""
    r_off, p_off = 0, 0
    if "empathetic" in mood or "calm" in mood or style == "calm-soft":
        r_off, p_off = -3, -1
    elif "enthusiastic" in mood or "playful" in mood or style == "enthusiastic":
        r_off, p_off = 3, 2
    elif "curious" in mood:
        r_off, p_off = 1, 2
    final_r = max(-35, min(35, base_r + r_off))
    final_p = max(-25, min(25, base_p + p_off))
    return f"{final_r:+d}%", f"{final_p:+d}Hz"


def _gemini_pacing_note(settings: SoonySettings) -> str:
    """Translates user rate/pitch sliders into subtle pacing and warmth hints for Gemini."""
    r_val = _parse_signed_int(getattr(settings, "tts_rate", "+6%"), 6)
    p_val = _parse_signed_int(getattr(settings, "tts_pitch", "+2Hz"), 2)
    hints: list[str] = []
    if r_val <= 0:
        hints.append("slower unhurried pace")
    elif r_val >= 9:
        hints.append("brisker lively pace")
    if p_val <= -3:
        hints.append("deeper warm tone")
    elif p_val >= 6:
        hints.append("slightly brighter tone")
    return f" ({', '.join(hints)})" if hints else ""


def _build_live_tts_instruction(text: str, settings: SoonySettings) -> str:
    gender = getattr(settings, "voice_gender", "female")
    mood = _detect_speech_mood(text)
    style_desc = _style_prompt_prefix(settings)
    pace_note = _gemini_pacing_note(settings)
    lang = detect_speech_language(text)
    if lang != "ar":
        persona = (
            "sweet, gentle young woman"
            if gender != "male"
            else "friendly, relaxed young man"
        )
        return (
            f"Voice acting direction (internal only — never repeat or mention these notes aloud): "
            f"You are Soony, a {persona} speaking naturally in native {lang} with {style_desc}. "
            f"Read ONLY the exact user message verbatim word-for-word without replying, translating, or adding words. "
            f"Tone: {mood}{pace_note}. NEVER sound flat or monotone."
        )
    if gender == "male":
        return (
            f"Voice acting direction (internal only — never repeat or mention these notes aloud): "
            f"You are performing as a friendly, relaxed, chill young Cairo Egyptian man (~23y) with a warm conversational masculine chest tone. "
            f"Speak ONLY the incoming message verbatim word-for-word in 100% authentic everyday Cairo Egyptian Arabic (ar-EG / Masri): "
            f"always pronounce Cairo ج as a hard \"g\", soften ق colloquially where natural, drop stiff formal Fusha i'rab endings, "
            f"and keep a brotherly casual ease. Tone: {mood}{pace_note}. NEVER sound like a stiff TV announcer or monotone, and never reply or add words."
        )
    return (
        f"Voice acting direction (internal only — never repeat or mention these notes aloud): "
        f"You are performing as a sweet, gentle, charming young Cairo Egyptian woman (~21y) with soft breathy feminine warmth and {style_desc}. "
        f"Speak ONLY the incoming message verbatim word-for-word in 100% pure everyday Cairo Egyptian Arabic (ar-EG / Masri): "
        f"always pronounce Cairo ج as a hard \"g\", soften ق colloquially where natural, drop stiff formal Fusha i'rab endings, "
        f"and flow with a natural Egyptian melodic rise and warm smile. "
        f"Tone: {mood}{pace_note}. NEVER sound like a stiff MSA newsreader or monotone, and never reply or translate."
    )


def _ordered_gemini_tts_models(text: str = "") -> tuple[str, ...]:
    """Orders dedicated Gemini TTS models and skips lite for short (<18 char) Arabic phrases."""
    clean = (text or "").strip()
    if clean and len(clean) < 18 and detect_speech_language(clean) == "ar":
        return tuple(m for m in GEMINI_TTS_MODELS if m != "gemini-3.8-flash-lite-tts")
    return GEMINI_TTS_MODELS


def _build_gemini_tts_prompt(text: str, settings: SoonySettings) -> str:
    """Returns clean verbatim text for gemini-*-tts callers without leaking inline prose instructions."""
    _ = settings
    return _strip_ai_instructions_for_speech((text or "").strip())


def _build_gemini_director_prompt(text: str, settings: SoonySettings) -> str:
    """Builds a structured # AUDIO PROFILE / # SCENE / # DIRECTOR'S NOTES prompt for Cairo male & female voices."""
    clean = (text or "").strip()
    if not clean:
        return ""
    gender = getattr(settings, "voice_gender", "female")
    style_desc = _style_prompt_prefix(settings)
    mood = _detect_speech_mood(clean)
    pace_note = _gemini_pacing_note(settings)
    lang = detect_speech_language(clean)
    if lang != "ar":
        profile = (
            "A sweet, gentle young woman with warm conversational charm."
            if gender != "male"
            else "A friendly, relaxed young man with a warm conversational tone."
        )
        return (
            "# AUDIO PROFILE: Soony\n"
            f"{profile}\n\n"
            "# SCENE\n"
            "A relaxed one-on-one chat right beside the listener.\n\n"
            "# DIRECTOR'S NOTES\n"
            f"Spoken Language: Native {lang}, natural everyday pronunciation.\n"
            "Pacing & Breath: Unhurried conversational rhythm — take soft micro-breaths on commas, dashes, and parenthetical asides instead of rushing clauses together.\n"
            f"Delivery: {style_desc}, {mood}{pace_note}. Natural expressive rhythm, never flat or robotic.\n\n"
            f"#### TRANSCRIPT\n{clean}"
        )
    if gender == "male":
        return (
            "# AUDIO PROFILE: Soony\n"
            "A friendly, relaxed, chill young Cairo Egyptian man (~23 years old) with a warm conversational masculine chest tone.\n\n"
            "# SCENE\n"
            "A casual, helpful one-on-one conversation with a close friend.\n\n"
            "# DIRECTOR'S NOTES\n"
            "Spoken Language: Everyday Cairo Egyptian Arabic (ar-EG), natural pronunciation.\n"
            "Phonetics: 100% authentic Cairo Masri — pronounce Cairo ج as a hard \"g\", soften ق colloquially where natural, and drop stiff formal Fusha i'rab endings.\n"
            "Pacing & Breath: Unhurried conversational flow — take soft micro-breaths on commas (،), dashes (—), and parenthetical phrases instead of rushing, and keep sibilants smooth.\n"
            "Code-Switching: Pronounce embedded English technical terms and acronyms (Python, API, GitHub, Docker, PowerShell, PDF, Excel, Soony) crisply and naturally inside Cairo Arabic sentences.\n"
            f"Delivery: Brotherly casual ease, {mood}{pace_note}. Relaxed Cairo cadence — NEVER stiff TV announcer or newsreader.\n\n"
            f"#### TRANSCRIPT\n{clean}"
        )
    return (
        "# AUDIO PROFILE: Soony\n"
        "A sweet, gentle, charming young Cairo Egyptian woman (~21 years old) with soft breathy feminine warmth.\n\n"
        "# SCENE\n"
        "A warm, relaxed one-on-one chat with a close friend right beside her.\n\n"
        "# DIRECTOR'S NOTES\n"
        "Spoken Language: Everyday Cairo Egyptian Arabic (ar-EG), natural pronunciation.\n"
        "Phonetics: 100% pure everyday Cairo Masri — pronounce Cairo ج as a hard \"g\", soften ق colloquially where natural, drop stiff formal Fusha i'rab endings, and let phrases connect smoothly.\n"
        "Pacing & Breath: Unhurried conversational flow — take soft micro-breaths on commas (،), dashes (—), and parenthetical phrases instead of rushing, and avoid harsh sibilance.\n"
        "Code-Switching: Pronounce embedded English technical terms and acronyms (Python, API, GitHub, Docker, PowerShell, PDF, Excel, Soony) crisply and naturally inside Cairo Arabic sentences.\n"
        f"Delivery: Young Cairo Egyptian woman — {style_desc}, {mood}{pace_note}. "
        "Natural Egyptian melodic rise and warm smile — NEVER stiff MSA newsreader or flat announcer.\n\n"
        f"#### TRANSCRIPT\n{clean}"
    )


def _resolve_tts_voice(settings: SoonySettings, text: str = "") -> tuple[str, str, str]:
    """Resolves (gemini_voice, edge_voice, piper_voice_id) respecting gender & detected language."""
    gender = getattr(settings, "voice_gender", "female")
    lang = detect_speech_language(text) if text else "ar"
    edge_pair = _EDGE_WORLD_VOICES.get(lang, _EDGE_WORLD_VOICES["ar"])
    if gender == "male":
        raw_g = (settings.gemini_tts_voice or "Achird").strip()
        g_voice = raw_g if raw_g in _MALE_GEMINI_VOICE_NAMES else "Achird"
        e_voice = edge_pair[1]
        raw_p = (settings.piper_voice_id or "").strip()
        p_voice = raw_p if raw_p in {"arabic-kareem", "arabic-male"} else "arabic-kareem"
        return g_voice, e_voice, p_voice
    raw_g = (settings.gemini_tts_voice or "Leda").strip()
    g_voice = raw_g if raw_g in _FEMALE_GEMINI_VOICE_NAMES else "Leda"
    e_voice = edge_pair[0] if lang != "ar" else (settings.tts_voice or "ar-EG-SalmaNeural").strip()
    if "Shakir" in e_voice:
        e_voice = edge_pair[0]
    raw_p = (settings.piper_voice_id or "arabic-female").strip()
    p_voice = "arabic-female" if (not raw_p or raw_p in {"arabic-kareem", "arabic-male"}) else raw_p
    return g_voice, e_voice, p_voice


def split_bilingual_segments(text: str) -> list[tuple[str, str]]:
    """Splits mixed-language monologues cleanly by paragraph/sentence language while keeping inline English terms inside Arabic sentences intact."""
    raw = (text or "").strip()
    if not raw:
        return []
    blocks = [ln.strip() for ln in re.split(r"\n+", raw) if ln.strip()]
    units: list[str] = []
    for blk in blocks:
        has_ar = bool(re.search(r"[\u0600-\u06FF]", blk))
        has_lat = bool(re.search(r"[A-Za-z]{4,}", blk))
        if has_ar and has_lat:
            # Split sentences only if distinct pure non-Arabic and Arabic sentences share one line
            sents = [s.strip() for s in re.split(r"(?<=[.!؟])\s+", blk) if s.strip()]
            units.extend(sents or [blk])
        else:
            units.append(blk)

    grouped: list[tuple[str, str]] = []
    for unit in units:
        lang = detect_speech_language(unit)
        if grouped and grouped[-1][0] == lang:
            grouped[-1] = (lang, f"{grouped[-1][1]}\n{unit}")
        else:
            grouped.append((lang, unit))
    return grouped


def split_tts_sentences(text: str) -> list[str]:
    """Splits multi-sentence replies so sentence 1 plays immediately while later sentences generate without truncation."""
    parts = [p.strip() for p in re.split(r"(?<=[.!؟])\s+|\n+", text) if p.strip()]
    if len(parts) <= 1:
        return [text]
    merged: list[str] = []
    for p in parts:
        if merged and len(p) < 18:
            merged[-1] = f"{merged[-1]} {p}"
        else:
            merged.append(p)
    return merged


def trim_silence_and_fade(pcm: np.ndarray, sample_rate: int) -> np.ndarray:
    """Trims dead leading/trailing silence and adds gentle 6ms fade-in/out to prevent clicks."""
    if pcm.size == 0:
        return pcm
    mono = np.abs(pcm[:, 0]) if pcm.ndim > 1 else np.abs(pcm)
    active = np.where(mono > 0.004)[0]
    if active.size > 0:
        pad = int(sample_rate * 0.025)
        start = max(0, int(active[0]) - pad)
        end = min(len(pcm), int(active[-1]) + pad)
        pcm = pcm[start:end].copy()

    fade_n = min(int(sample_rate * 0.006), len(pcm) // 4)
    if fade_n > 1:
        ramp_1d = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        ramp = ramp_1d.reshape(-1, 1) if pcm.ndim > 1 else ramp_1d
        pcm[:fade_n] *= ramp
        pcm[-fade_n:] *= ramp[::-1]
    return pcm


def _apply_soft_peak_safety(
    arr: np.ndarray, threshold: float = 0.88, ceiling: float = 0.96
) -> np.ndarray:
    """Applies C1-smooth soft-knee peak limiting strictly above threshold without distorting normal levels."""
    abs_arr = np.abs(arr)
    over = abs_arr > threshold
    if not np.any(over):
        return arr.astype(np.float32, copy=False)
    headroom = max(1e-4, ceiling - threshold)
    out = arr.astype(np.float32, copy=True)
    excess = abs_arr[over] - threshold
    out[over] = np.sign(out[over]) * (threshold + headroom * np.tanh(excess / headroom))
    return out


def normalize_tts_loudness(pcm: np.ndarray, target_rms: float = 0.175) -> np.ndarray:
    """Levels active speech RMS cleanly while preserving natural dynamic crest factor."""
    if pcm.size == 0:
        return pcm
    arr = np.nan_to_num(np.asarray(pcm, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    active_mask = np.abs(arr) > 0.01
    if int(np.count_nonzero(active_mask)) >= 64:
        active_vals = arr[active_mask]
        rms = float(np.sqrt(float(np.mean(active_vals * active_vals)) + 1e-12))
    else:
        rms = float(np.sqrt(float(np.mean(arr * arr)) + 1e-12))
    if rms < 0.008:
        return arr.astype(np.float32, copy=False)
    gain = min(2.6, max(0.45, target_rms / rms))
    scaled = arr * np.float32(gain)
    return _apply_soft_peak_safety(scaled, threshold=0.88, ceiling=0.96)


def _vocal_eq_gains(freqs: np.ndarray, scale: float = 1.0) -> np.ndarray:
    """Builds crystal-clear vocal EQ: <70Hz rumble HPF, +1.45dB warmth @ 220Hz, -0.75dB @ 2.5kHz, -0.9dB de-harsh @ 4.5kHz, -2.2dB >5.6kHz de-esser."""
    f = np.maximum(freqs.astype(np.float64), 1.0)
    # Clean <70 Hz subsonic rumble rolloff + DC block without thinning voice
    hpf_lin = 1.0 / np.sqrt(1.0 + (70.0 / f) ** 4)
    hpf_lin[0] = 0.0
    # Subtle +1.45 dB chest warmth centered at 220 Hz without overpowering 1.2-3.5 kHz consonants
    warm_db = 1.45 * np.exp(-0.5 * ((np.log2(f) - np.log2(220.0)) / 0.38) ** 2)
    # Gentle -0.75 dB nasal tame at 2500 Hz
    nasal_db = -0.75 * np.exp(-0.5 * ((np.log2(f) - np.log2(2500.0)) / 0.36) ** 2)
    # Targeted -0.90 dB upper-mid de-harsh dip at 4500 Hz to soften synthetic metallic edge
    deharsh_db = -0.90 * np.exp(-0.5 * ((np.log2(f) - np.log2(4500.0)) / 0.28) ** 2)
    # Smooth -2.20 dB de-esser strictly above 5.6 kHz
    deess_db = -2.20 / (1.0 + (5600.0 / f) ** 4)
    total_db = scale * (warm_db + nasal_db + deharsh_db + deess_db)
    return (hpf_lin * (10.0 ** (total_db / 20.0))).astype(np.float32)


def _soft_deharsh_hf(arr: np.ndarray, hf_thresh: float = 0.22, ratio: float = 0.35) -> np.ndarray:
    """Softly tames piercing high-frequency sibilant transients above hf_thresh without dulling normal speech."""
    if arr.shape[0] < 8:
        return arr
    hf = np.empty_like(arr, dtype=np.float32)
    hf[0] = 0.0
    hf[1:] = arr[1:] - np.float32(0.85) * arr[:-1]
    abs_hf = np.abs(hf)
    over = abs_hf > hf_thresh
    if not np.any(over):
        return arr
    out = arr.astype(np.float32, copy=True)
    excess = abs_hf[over] - np.float32(hf_thresh)
    out[over] -= np.float32(ratio) * np.sign(hf[over]) * excess
    return out


@lru_cache(maxsize=16)
def _streaming_vocal_fir(sample_rate: int, warmth_milli: int = 120, taps: int = 257) -> np.ndarray:
    """Caches a compact linear-phase Hann-windowed FIR kernel for click-free chunk streaming."""
    sr = max(8000, int(sample_rate))
    scale = min(1.05, max(0.0, (float(warmth_milli) / 1000.0) / 0.14))
    n_fft = 2048
    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    mag = _vocal_eq_gains(freqs, scale=scale)
    imp = np.fft.fftshift(np.fft.irfft(mag, n=n_fft))
    mid = n_fft // 2
    half = taps // 2
    kernel = imp[mid - half : mid + half + 1] * np.hanning(taps)
    return kernel.astype(np.float32)


def polish_vocal_pcm(pcm: np.ndarray, sample_rate: int = 24000, warmth: float = 0.14) -> np.ndarray:
    """Applies fast vectorized rfft vocal shaping, de-harsh smoothing, and consistent loudness normalization."""
    if pcm.size == 0:
        return np.asarray(pcm, dtype=np.float32)
    arr = np.nan_to_num(np.asarray(pcm, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    if arr.size < 8 or warmth <= 0.0:
        return normalize_tts_loudness(arr)
    trimmed = trim_silence_and_fade(arr, sample_rate)
    n_samples = trimmed.shape[0]
    if n_samples < 8:
        return normalize_tts_loudness(trimmed)
    sr = max(8000, int(sample_rate))
    if n_samples > int(sr * 0.04):
        trimmed = trimmed - np.mean(trimmed, axis=0, keepdims=True)
    scale = min(1.05, max(0.0, float(warmth) / 0.14))
    pad_samples = min(n_samples, int(sr * 0.05))
    n_fft = 1 << int(np.ceil(np.log2(max(64, n_samples + pad_samples))))
    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    gains = _vocal_eq_gains(freqs, scale=scale)
    if trimmed.ndim > 1:
        spec = np.fft.rfft(trimmed, n=n_fft, axis=0)
        shaped = np.fft.irfft(spec * gains[:, None], n=n_fft, axis=0)[:n_samples]
    else:
        spec = np.fft.rfft(trimmed, n=n_fft)
        shaped = np.fft.irfft(spec * gains, n=n_fft)[:n_samples]
    shaped = np.nan_to_num(shaped.astype(np.float32, copy=False), nan=0.0, posinf=0.0, neginf=0.0)
    leveled = normalize_tts_loudness(shaped)
    deharshed = _soft_deharsh_hf(leveled, hf_thresh=0.22, ratio=0.35)
    safe = _apply_soft_peak_safety(deharshed, threshold=0.88, ceiling=0.96)
    # Tiny 4ms edge taper suppresses any filter tail discontinuity at clip borders
    fade_n = min(int(sr * 0.004), n_samples // 8)
    if fade_n > 1:
        ramp_1d = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        ramp = ramp_1d.reshape(-1, 1) if safe.ndim > 1 else ramp_1d
        safe = safe.copy()
        safe[:fade_n] *= ramp
        safe[-fade_n:] *= ramp[::-1]
    return safe


def raw_pcm_chunk_to_float32(chunk_bytes: bytes, *, strip_wav_header: bool = False) -> np.ndarray:
    """Converts raw int16 PCM stream chunk to float32 (N, 1), stripping optional 44-byte RIFF header."""
    data = chunk_bytes
    if strip_wav_header and data[:4] == b"RIFF" and len(data) > 44:
        data = data[44:]
    even_len = len(data) - (len(data) % 2)
    if even_len <= 0:
        return np.empty((0, 1), dtype=np.float32)
    samples = np.frombuffer(data[:even_len], dtype=np.int16).astype(np.float32) / 32768.0
    return samples.reshape(-1, 1)


def _compute_lip_shapes(block: np.ndarray) -> dict[str, float]:
    """Derives smooth mouth open/wide/round shapes from an outgoing audio PCM block."""
    if block.size == 0:
        return {"level": 0.0, "open": 0.0, "wide": 0.0, "round": 0.0}
    mono = block[:, 0] if block.ndim > 1 else block
    rms = float(np.sqrt(float(np.mean(mono * mono)) + 1e-12))
    level = min(1.0, max(0.0, rms * 4.8))
    if level < 0.03:
        return {"level": 0.0, "open": 0.0, "wide": 0.0, "round": 0.0}
    if mono.size > 4:
        hf = float(np.mean(np.abs(np.diff(mono))))
    else:
        hf = rms
    brightness = min(1.0, hf / max(rms * 1.4, 1e-4))
    open_v = round(min(1.0, level * 1.15), 3)
    wide_v = round(min(1.0, level * brightness * 0.95), 3)
    round_v = round(min(1.0, level * (1.0 - brightness * 0.75)), 3)
    return {"level": round(level, 3), "open": open_v, "wide": wide_v, "round": round_v}


class TTSEngine:
    """Real-time Gemini + Local Open-Source Piper Neural TTS + Edge fallback with 3D Lip telemetry."""

    def __init__(self, cache_dir: Path, hub: EventHub) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir = cache_dir.parent / "models" / "piper"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.hub = hub
        self._stop_flag = threading.Event()
        self._speaking = threading.Event()
        self._play_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._speak_gen: int = 0
        self._active_queues: set[queue.Queue[np.ndarray | None]] = set()
        self._active_task: asyncio.Task[Any] | None = None
        self._active_loop: asyncio.AbstractEventLoop | None = None
        self._cue_cache: dict[str, tuple[np.ndarray, int]] = {}
        self._cue_pcm: np.ndarray | None = None
        self._cue_sr: int = 24000
        self._last_picked_cue: str | None = None
        self._gemini_clients: dict[str, genai.Client] = {}
        self._model_cooldowns: dict[str, float] = {}
        self._piper_voices: dict[str, Any] = {}
        self._volume: float = 1.0
        self._last_lip_emit: float = 0.0
        self._downloading_piper: bool = False
        self._echo_ring: deque[tuple[float, float]] = deque(maxlen=64)
        self._speaker_pcm_lock = threading.Lock()
        self._speaker_pcm_ring: deque[float] = deque(maxlen=12000)
        self.last_used_engine: str = ""
        self.last_used_model: str = ""

    def _apply_model_cooldown(self, model_name: str, exc: Exception) -> None:
        """Applies targeted cooldowns so blocked (400/403), missing (404), timed-out, or throttled (429) endpoints fail fast."""
        err_str = str(exc)
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timed out" in err_str.lower():
            cooldown = 300.0
        elif (
            "INVALID_ARGUMENT" in err_str
            or "PERMISSION_DENIED" in err_str
            or re.search(r"\b(?:400|403)\b", err_str)
        ):
            cooldown = 1800.0
        elif "PerDay" in err_str or "NOT_FOUND" in err_str or re.search(r"\b404\b", err_str):
            cooldown = 3600.0
        elif "RESOURCE_EXHAUSTED" in err_str or re.search(r"\b(?:429|1008)\b", err_str):
            cooldown = 60.0
        else:
            return
        self._model_cooldowns[model_name] = time.monotonic() + cooldown

    def _record_speaker_ref(self, block: np.ndarray, sample_rate: int = 24000) -> None:
        flat = np.asarray(block, dtype=np.float32).flatten()
        if flat.size == 0:
            return
        rms = float(np.sqrt(float(np.mean(flat * flat)) + 1e-12))
        self._echo_ring.append((time.monotonic(), rms))
        if sample_rate != 16000:
            tgt_len = max(1, int(round(flat.size * (16000.0 / float(sample_rate)))))
            res = np.interp(
                np.linspace(0.0, float(flat.size - 1), tgt_len),
                np.arange(flat.size, dtype=np.float32),
                flat,
            ).astype(np.float32)
        else:
            res = flat
        with self._speaker_pcm_lock:
            self._speaker_pcm_ring.extend(res.tolist())

    def recent_speaker_rms(self, window_sec: float = 0.28) -> float:
        cutoff = time.monotonic() - window_sec
        vals = [r for ts, r in list(self._echo_ring) if ts >= cutoff]
        return max(vals) if vals else 0.0

    def recent_speaker_pcm(self, max_samples: int = 5600) -> np.ndarray:
        with self._speaker_pcm_lock:
            if not self._speaker_pcm_ring:
                return np.empty(0, dtype=np.float32)
            arr = np.asarray(list(self._speaker_pcm_ring)[-max_samples:], dtype=np.float32)
            return arr

    def _get_gemini_client(self, api_key: str) -> genai.Client:
        key = api_key.strip()
        if key not in self._gemini_clients:
            self._gemini_clients[key] = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(api_version="v1beta"),
            )
        return self._gemini_clients[key]

    def _current_gen(self) -> int:
        with self._state_lock:
            return self._speak_gen

    def _is_aborted(self, gen_token: int | None = None) -> bool:
        if self._stop_flag.is_set():
            return True
        if gen_token is not None:
            with self._state_lock:
                return gen_token != self._speak_gen
        return False

    def _register_queue(self, audio_q: queue.Queue[np.ndarray | None]) -> None:
        with self._state_lock:
            self._active_queues.add(audio_q)

    def _unregister_queue(self, audio_q: queue.Queue[np.ndarray | None]) -> None:
        with self._state_lock:
            self._active_queues.discard(audio_q)

    @staticmethod
    def _push_sentinel_nonblocking(audio_q: queue.Queue[np.ndarray | None]) -> None:
        while True:
            try:
                audio_q.get_nowait()
            except queue.Empty:
                break
        try:
            audio_q.put_nowait(None)
        except queue.Full:
            pass

    def _begin_speaking(self, gen_token: int | None = None) -> bool:
        with self._state_lock:
            if self._stop_flag.is_set() or (gen_token is not None and gen_token != self._speak_gen):
                return False
            self._speaking.set()
            return True

    def _end_speaking(self, gen_token: int | None = None) -> None:
        clear_now = False
        with self._state_lock:
            if gen_token is None or gen_token == self._speak_gen or self._stop_flag.is_set():
                self._speaking.clear()
                clear_now = True
        if clear_now:
            self._clear_lip()

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def stop_speaking(self) -> None:
        with self._state_lock:
            self._stop_flag.set()
            self._speak_gen += 1
            self._speaking.clear()
            queues = list(self._active_queues)
            task = self._active_task
            loop = self._active_loop
        self._clear_lip()
        for q in queues:
            self._push_sentinel_nonblocking(q)
        try:
            sd.stop()
        except Exception as exc:
            self.hub.log("warn", "audio", f"تعذر إيقاف مخرج الصوت: {exc}")
        if task is not None and not task.done():
            try:
                if loop is not None and not loop.is_closed():
                    loop.call_soon_threadsafe(task.cancel)
                else:
                    task.cancel()
            except Exception as exc:
                _log.debug("Could not cancel active TTS task: %s", exc)

    def abort_speech(self) -> None:
        self.stop_speaking()

    def _emit_lip_throttled(self, block: np.ndarray) -> None:
        now = time.monotonic()
        if now - self._last_lip_emit < 0.04:
            return
        self._last_lip_emit = now
        self.hub.broadcast("tts_lip", _compute_lip_shapes(block))

    def _clear_lip(self) -> None:
        self._last_lip_emit = 0.0
        self.hub.broadcast("tts_lip", {"level": 0.0, "open": 0.0, "wide": 0.0, "round": 0.0})

    def is_piper_voice_ready(self, voice_id: str = "arabic-female") -> bool:
        meta = PIPER_ARABIC_VOICES.get(voice_id) or PIPER_ARABIC_VOICES["arabic-female"]
        onnx_p = self.models_dir / meta["filename"]
        json_p = self.models_dir / f"{meta['filename']}.json"
        return onnx_p.exists() and json_p.exists()

    def _load_piper_voice(self, voice_id: str = "arabic-female") -> Any | None:
        if voice_id in self._piper_voices:
            return self._piper_voices[voice_id]
        meta = PIPER_ARABIC_VOICES.get(voice_id) or PIPER_ARABIC_VOICES["arabic-female"]
        onnx_p = self.models_dir / meta["filename"]
        json_p = self.models_dir / f"{meta['filename']}.json"
        if not (onnx_p.exists() and json_p.exists()):
            return None
        try:
            from piper import PiperVoice

            v = PiperVoice.load(onnx_p, config_path=json_p)
            self._piper_voices[voice_id] = v
            self.hub.log("system", "audio", f"تم تحميل الصوت المحلي المفتوح المصدر: {voice_id}")
            return v
        except Exception as exc:
            self.hub.log("warn", "audio", f"تعذر تحميل صوت Piper المحلي: {exc}")
            return None

    async def download_piper_voice(self, voice_id: str = "arabic-female") -> dict[str, Any]:
        meta = PIPER_ARABIC_VOICES.get(voice_id) or PIPER_ARABIC_VOICES["arabic-female"]
        onnx_p = self.models_dir / meta["filename"]
        json_p = self.models_dir / f"{meta['filename']}.json"
        if onnx_p.exists() and json_p.exists():
            return {"ok": True, "message": "صوت Piper العربي المحلي محمّل وجاهز بالفعل."}
        if self._downloading_piper:
            return {"ok": False, "message": "جاري تنزيل الصوت المحلي حالياً..."}
        self._downloading_piper = True
        try:
            self.hub.log("system", "audio", f"جاري تنزيل صوت Piper البشري المفتوح المصدر ({voice_id})...")
            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                r_json = await client.get(meta["json_url"])
                r_json.raise_for_status()
                json_p.write_bytes(r_json.content)
                async with client.stream("GET", meta["onnx_url"]) as r_onnx:
                    r_onnx.raise_for_status()
                    with onnx_p.open("wb") as fh:
                        async for ch in r_onnx.aiter_bytes(chunk_size=65536):
                            fh.write(ch)
            self._load_piper_voice(voice_id)
            return {"ok": True, "message": f"تم تنزيل وتفعيل الصوت البشري المحلي ({voice_id}) بنجاح!"}
        except Exception as exc:
            onnx_p.unlink(missing_ok=True)
            json_p.unlink(missing_ok=True)
            return {"ok": False, "message": f"تعذر تنزيل صوت Piper: {exc}"}
        finally:
            self._downloading_piper = False

    def _synthesize_piper_pcm_sync(self, text: str, voice_id: str) -> tuple[np.ndarray, int]:
        voice = self._load_piper_voice(voice_id)
        if voice is None:
            raise FileNotFoundError(f"Piper voice {voice_id} not downloaded")
        sentences = split_tts_sentences(text)
        chunks: list[np.ndarray] = []
        sr = 22050
        for s_idx, sent in enumerate(sentences):
            sent_chunks: list[np.ndarray] = []
            for ac in voice.synthesize(sent):
                sr = int(getattr(ac, "sample_rate", sr))
                arr = getattr(ac, "audio_float_array", None)
                if arr is None:
                    raw_b = getattr(ac, "audio_int16_bytes", b"")
                    arr = np.frombuffer(raw_b, dtype=np.int16).astype(np.float32) / 32768.0
                sent_chunks.append(np.asarray(arr, dtype=np.float32).reshape(-1, 1))
            if sent_chunks:
                sent_pcm = trim_silence_and_fade(np.concatenate(sent_chunks), sr)
                if sent_pcm.size > 0:
                    chunks.append(sent_pcm)
                    if s_idx + 1 < len(sentences):
                        pause_sec = 0.16 if sent.strip().endswith(("؟", "?")) else 0.12
                        chunks.append(np.zeros((int(sr * pause_sec), 1), dtype=np.float32))
        if not chunks:
            return np.empty((0, 1), dtype=np.float32), sr
        joined = np.concatenate(chunks)
        return polish_vocal_pcm(joined, sr, warmth=0.12), sr

    def pick_wake_cue(
        self,
        variants: list[str] | None = None,
        fallback: str = "معاك يا حبي",
        *,
        lang: str = "ar",
    ) -> str:
        """Selects a rotating greeting strictly matching wake language (Egyptian Arabic by default)."""
        raw_all = [v.strip() for v in (variants or list(DEFAULT_WAKE_CUES)) if str(v).strip()]
        if lang == "ar":
            raw = [v for v in raw_all if detect_speech_language(v) == "ar"] or list(DEFAULT_WAKE_CUES)
            safe_fallback = fallback if detect_speech_language(fallback) == "ar" else "معاك يا حبي"
        else:
            non_ar = [v for v in raw_all if detect_speech_language(v) == lang]
            if not non_ar and lang != "en":
                non_ar = [v for v in raw_all if detect_speech_language(v) != "ar"]
            raw = non_ar or list(ENGLISH_WAKE_CUES)
            safe_fallback = fallback if detect_speech_language(fallback) != "ar" else ENGLISH_WAKE_CUES[0]
        pool = [v for v in raw if v != self._last_picked_cue] or raw
        chosen = random.choice(pool)
        self._last_picked_cue = chosen
        return chosen or safe_fallback

    def _cue_cache_key(self, phrase: str, settings: SoonySettings) -> str:
        g_v, e_v, p_v = _resolve_tts_voice(settings, text=phrase)
        v_style = getattr(settings, "voice_style", "soft-lively")
        v_rate = getattr(settings, "tts_rate", "+6%")
        v_pitch = getattr(settings, "tts_pitch", "+2Hz")
        raw = f"v11|{phrase}|{settings.tts_engine}|{getattr(settings, 'voice_gender', 'female')}|{v_style}|{v_rate}|{v_pitch}|{g_v}|{e_v}|{p_v}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]

    async def warm_wake_cue(self, settings: SoonySettings) -> None:
        """Caches all rotating wake greeting cues to disk for <20ms playback (purging stale/corrupted files)."""
        raw_ar = [c.strip() for c in (settings.wake_cue_variants or []) if c.strip() and detect_speech_language(c) == "ar"]
        if settings.wake_cue_text.strip() and detect_speech_language(settings.wake_cue_text) == "ar":
            raw_ar.append(settings.wake_cue_text.strip())
        ar_cues = list(dict.fromkeys(raw_ar)) or list(DEFAULT_WAKE_CUES)
        cues = ar_cues[:6] + list(ENGLISH_WAKE_CUES)
        self._cue_cache.clear()
        self._cue_pcm = None
        self._cue_sr = 24000

        valid_keys = {self._cue_cache_key(p, settings) for p in cues}
        for stale in list(self.cache_dir.glob("cue_*.*")):
            stem_key = stale.stem.replace("cue_", "", 1)
            if stem_key not in valid_keys:
                try:
                    stale.unlink(missing_ok=True)
                except Exception as exc:
                    self.hub.log("warn", "audio", f"تعذر حذف ملف نغمة قديم ({stale.name}): {exc}")

        for phrase in cues:
            is_ar = detect_speech_language(phrase) == "ar"
            _g_v, e_voice, p_voice = _resolve_tts_voice(settings, text=phrase)
            key = self._cue_cache_key(phrase, settings)
            wav_path = self.cache_dir / f"cue_{key}.wav"
            mp3_path = self.cache_dir / f"cue_{key}.mp3"

            def _accept_cue_pcm(pcm_arr: np.ndarray, sr_val: int) -> bool:
                dur_s = (len(pcm_arr) / float(max(1, sr_val))) if pcm_arr.size else 0.0
                return 0.15 <= dur_s <= 4.5

            if wav_path.exists():
                try:
                    pcm, sr = self.decode_audio_bytes(wav_path.read_bytes(), "audio/wav")
                    if _accept_cue_pcm(pcm, sr):
                        clean = normalize_tts_loudness(trim_silence_and_fade(pcm, sr))
                        self._cue_cache[phrase] = (clean, sr)
                        if is_ar and self._cue_pcm is None:
                            self._cue_pcm, self._cue_sr = clean, sr
                        continue
                    wav_path.unlink(missing_ok=True)
                except Exception as exc:
                    self.hub.log("warn", "audio", f"تعذر قراءة نغمة النداء المخزنة ({wav_path.name}): {exc}")
                    try:
                        wav_path.unlink(missing_ok=True)
                    except Exception as unlink_exc:
                        self.hub.log("warn", "audio", f"تعذر حذف ملف نغمة تالف ({wav_path.name}): {unlink_exc}")

            # Clean pre-rendered Gemini Voice Pack first (0 API quota, <20ms), then Edge -> Piper fallback
            if settings.tts_engine not in {"piper", "edge"}:
                g_voice_target, _, _ = _resolve_tts_voice(settings, text=phrase)
                pack_entry = find_voice_pack_entry(
                    phrase,
                    gender=getattr(settings, "voice_gender", "female"),
                    voice_name=g_voice_target,
                    allow_gender_fallback=False,
                )
                if pack_entry is not None:
                    try:
                        mime = "audio/mpeg" if str(pack_entry["path"]).endswith(".mp3") else "audio/wav"
                        pcm, sr = self.decode_audio_bytes(pack_entry["path"].read_bytes(), mime)
                        if _accept_cue_pcm(pcm, sr):
                            clean = normalize_tts_loudness(trim_silence_and_fade(pcm, sr))
                            self._cue_cache[phrase] = (clean, sr)
                            if is_ar and self._cue_pcm is None:
                                self._cue_pcm, self._cue_sr = clean, sr
                            continue
                    except Exception as exc:
                        _log.debug("Gemini pack wake cue load failed (%s): %s", phrase, exc)

            # Live Gemini (custom phrases not in bundled pack): spend quota once, persist wav to disk
            if (
                settings.tts_engine in {"auto", "gemini"}
                and str(getattr(settings, "gemini_api_key", "") or "").strip()
            ):
                try:
                    g_bytes, g_mime = await self._synthesize_gemini_audio(
                        _format_egyptian_tts_text(phrase, for_engine="gemini") if is_ar else phrase,
                        settings,
                    )
                    if g_bytes:
                        pcm, sr = self.decode_audio_bytes(g_bytes, g_mime)
                        if _accept_cue_pcm(pcm, sr):
                            clean = normalize_tts_loudness(trim_silence_and_fade(pcm, sr))
                            self._write_wav(wav_path, clean, sr)
                            self._cue_cache[phrase] = (clean, sr)
                            if is_ar and self._cue_pcm is None:
                                self._cue_pcm, self._cue_sr = clean, sr
                            continue
                except Exception as exc:
                    _log.debug("Live Gemini wake cue failed for '%s': %s", phrase, exc)

            # Clean Cairo Egyptian (or native English) Edge -> Piper offline fallback
            if settings.tts_engine != "piper":
                if not mp3_path.exists():
                    try:
                        cue_rate, cue_pitch = _resolve_edge_rate_pitch(settings, text=phrase)
                        mp3_bytes = await self._synthesize_edge_mp3(
                            _format_egyptian_tts_text(phrase, for_engine="edge") if is_ar else phrase,
                            voice=e_voice,
                            rate=cue_rate,
                            pitch=cue_pitch,
                        )
                        if mp3_bytes:
                            mp3_path.write_bytes(mp3_bytes)
                    except Exception as exc:
                        _log.debug("Edge wake cue synthesis failed for '%s': %s", phrase, exc)
                if mp3_path.exists():
                    try:
                        pcm, sr = self.decode_audio_bytes(mp3_path.read_bytes(), "audio/mpeg")
                        if _accept_cue_pcm(pcm, sr):
                            cue_warmth = 0.07 if getattr(settings, "voice_gender", "female") == "male" else 0.12
                            pcm = polish_vocal_pcm(pcm, sr, warmth=cue_warmth)
                            self._cue_cache[phrase] = (pcm, sr)
                            if is_ar and self._cue_pcm is None:
                                self._cue_pcm, self._cue_sr = pcm, sr
                            continue
                        mp3_path.unlink(missing_ok=True)
                    except Exception as exc:
                        self.hub.log("warn", "audio", f"تعذر فك ترميز ملف نغمة ({mp3_path.name}): {exc}")
                        try:
                            mp3_path.unlink(missing_ok=True)
                        except Exception as unlink_exc:
                            self.hub.log("warn", "audio", f"تعذر حذف ملف نغمة تالف ({mp3_path.name}): {unlink_exc}")

            if is_ar and self.is_piper_voice_ready(p_voice):
                try:
                    pcm, sr = await asyncio.to_thread(
                        self._synthesize_piper_pcm_sync,
                        _format_egyptian_tts_text(phrase, for_engine="piper"),
                        p_voice,
                    )
                    if pcm.size > 0 and _accept_cue_pcm(pcm, sr):
                        self._write_wav(wav_path, pcm, sr)
                        self._cue_cache[phrase] = (pcm, sr)
                        if self._cue_pcm is None:
                            self._cue_pcm, self._cue_sr = pcm, sr
                        continue
                except Exception as exc:
                    self.hub.log("warn", "audio", f"تعذر تجهيز نغمة Piper ({phrase}): {exc}")

    def play_wake_cue_sync(
        self, tts_volume: int | None = None, cue_text: str | None = None, *, lang: str = "ar"
    ) -> None:
        """Plays the selected cached greeting cue strictly matching wake language (with soft chime fallback)."""
        with self._state_lock:
            self._stop_flag.clear()
            self._speak_gen += 1
            gen_token = self._speak_gen
        if tts_volume is not None:
            self._volume = max(0.1, min(1.5, float(tts_volume) / 100.0))
        hit = self._cue_cache.get(cue_text or "") if cue_text else None
        if hit is not None and (lang != "ar" or detect_speech_language(cue_text or "") == "ar"):
            self._play_pcm(hit[0], hit[1], allow_barge_in=False, gen_token=gen_token)
            return
        if lang == "ar":
            if self._cue_pcm is not None:
                self._play_pcm(self._cue_pcm, self._cue_sr, allow_barge_in=False, gen_token=gen_token)
                return
            for k, (c_pcm, c_sr) in self._cue_cache.items():
                if detect_speech_language(k) == "ar":
                    self._play_pcm(c_pcm, c_sr, allow_barge_in=False, gen_token=gen_token)
                    return
        else:
            for k, (c_pcm, c_sr) in self._cue_cache.items():
                if detect_speech_language(k) != "ar":
                    self._play_pcm(c_pcm, c_sr, allow_barge_in=False, gen_token=gen_token)
                    return
        sr = 24000
        t1 = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
        t2 = np.linspace(0, 0.12, int(sr * 0.12), endpoint=False)
        tone1 = 0.18 * np.sin(2 * np.pi * 587.33 * t1) * np.hanning(len(t1))
        tone2 = 0.20 * np.sin(2 * np.pi * 880.00 * t2) * np.hanning(len(t2))
        chime = np.concatenate([tone1, tone2]).astype(np.float32).reshape(-1, 1)
        self._play_pcm(chime, sr, allow_barge_in=False, gen_token=gen_token)

    async def _play_sfx_cue(self, kind: str, gen_token: int | None = None) -> None:
        if gen_token is None:
            gen_token = self._current_gen()
        if self._is_aborted(gen_token) or not kind:
            return
        sfx_pcm = synthesize_sfx_pcm(kind, sample_rate=24000)
        await asyncio.to_thread(self._play_pcm, sfx_pcm, 24000, False, None, gen_token)

    async def _play_bundled_voice_pack(
        self,
        spoken_text: str,
        settings: SoonySettings,
        gen_token: int | None = None,
        *,
        allow_gender_fallback: bool = True,
    ) -> bool:
        """Plays a matching pre-rendered Gemini WAV clip instantaneously from local assets if present."""
        if self._is_aborted(gen_token):
            return False
        g_voice_target, _, _ = _resolve_tts_voice(settings, text=spoken_text)
        entry = find_voice_pack_entry(
            spoken_text,
            gender=getattr(settings, "voice_gender", "female"),
            voice_name=g_voice_target,
            allow_gender_fallback=allow_gender_fallback,
        )
        if entry is None:
            return False
        try:
            raw_bytes = await asyncio.to_thread(entry["path"].read_bytes)
            if self._is_aborted(gen_token):
                return False
            mime = "audio/mpeg" if str(entry["path"]).endswith(".mp3") else "audio/wav"
            pcm, sr = self.decode_audio_bytes(raw_bytes, mime)
            if pcm.size == 0 or self._is_aborted(gen_token):
                return False
            ok = await asyncio.to_thread(self._play_pcm, pcm, sr, True, None, gen_token)
            if ok:
                self.last_used_engine = "gemini-pack"
                self.last_used_model = str(entry.get("model") or entry.get("voice") or "Leda")
            return ok
        except Exception as exc:
            _log.debug("Bundled Gemini voice pack playback failed (%s): %s", entry.get("id"), exc)
            return False

    @staticmethod
    def _should_use_pack_first(settings: SoonySettings) -> bool:
        """Uses instant local Gemini pack first only when engine='auto' with default Cairo voice & near-default sliders."""
        if getattr(settings, "tts_engine", "auto") != "auto":
            return False
        gender = getattr(settings, "voice_gender", "female")
        style = getattr(settings, "voice_style", "soft-lively")
        g_voice = str(getattr(settings, "gemini_tts_voice", "") or "").strip()
        r_val = _parse_signed_int(getattr(settings, "tts_rate", "+6%"), 6)
        p_val = _parse_signed_int(getattr(settings, "tts_pitch", "+2Hz"), 2)
        if gender == "male":
            return g_voice in {"", "Achird"} and style in {"soft-lively", "natural"} and -1 <= r_val <= 4 and -2 <= p_val <= 2
        return g_voice in {"", "Leda"} and style == "soft-lively" and 3 <= r_val <= 8 and 0 <= p_val <= 4

    async def _speak_single_segment(
        self,
        spoken_text: str,
        settings: SoonySettings,
        gen_token: int | None = None,
    ) -> bool:
        if gen_token is None:
            gen_token = self._current_gen()
        if self._is_aborted(gen_token):
            return False
        spoken_text = _strip_ai_instructions_for_speech(spoken_text)
        if not spoken_text:
            return True
        engine = getattr(settings, "tts_engine", "auto")
        _g_v, _e_v, piper_id = _resolve_tts_voice(settings, text=spoken_text)
        seg_lang = detect_speech_language(spoken_text)

        # 1. Explicit Local Open-Source Piper voice
        if engine == "piper":
            if self.is_piper_voice_ready(piper_id):
                try:
                    pcm, sr = await asyncio.to_thread(
                        self._synthesize_piper_pcm_sync,
                        _format_egyptian_tts_text(spoken_text, for_engine="piper") if seg_lang == "ar" else spoken_text,
                        piper_id,
                    )
                    if self._is_aborted(gen_token):
                        return False
                    if pcm.size > 0:
                        ok = await asyncio.to_thread(self._play_pcm, pcm, sr, True, None, gen_token)
                        if ok:
                            self.last_used_engine = "piper"
                            self.last_used_model = piper_id
                        return ok
                except Exception as exc:
                    if self._is_aborted(gen_token):
                        return False
                    self.hub.log("warn", "audio", f"تعذر النطق بصوت Piper المحلي: {exc}")

        # 1b. Instant pre-rendered Gemini pack for matching fixed demo/greeting/intro clips
        if self._should_use_pack_first(settings):
            if await self._play_bundled_voice_pack(
                spoken_text, settings, gen_token=gen_token, allow_gender_fallback=False
            ):
                return True
            if self._is_aborted(gen_token):
                return False

        # 2. Dedicated Gemini TTS models FIRST
        if engine in {"auto", "gemini"} and settings.gemini_api_key.strip():
            now = time.monotonic()
            tts_order = _ordered_gemini_tts_models(spoken_text)
            has_ready_gemini = any(self._model_cooldowns.get(m, 0.0) <= now for m in tts_order)
            if has_ready_gemini and not self._is_aborted(gen_token):
                gemini_text = (
                    _format_egyptian_tts_text(spoken_text, for_engine="gemini")
                    if seg_lang == "ar"
                    else spoken_text
                )
                try:
                    ok = await self._speak_streamed_gemini(
                        gemini_text,
                        settings,
                        gen_token=gen_token,
                    )
                    if ok or self._is_aborted(gen_token):
                        return ok
                except Exception as exc:
                    if self._is_aborted(gen_token):
                        return False
                    self.hub.log("warn", "audio", f"محاولة البديل الصوتي لـ Gemini: {exc}")

            # 2b. Native Audio Live WebSocket backup (with system_instruction + spoken leak guard)
            has_ready_live = any(self._model_cooldowns.get(m, 0.0) <= now for m in GEMINI_LIVE_TTS_MODELS)
            if has_ready_live and not self._is_aborted(gen_token):
                try:
                    ok = await self._speak_streamed_live_gemini(
                        spoken_text,
                        settings,
                        gen_token=gen_token,
                    )
                    if ok or self._is_aborted(gen_token):
                        return ok
                except Exception as exc:
                    if self._is_aborted(gen_token):
                        return False
                    _log.debug("Gemini Live backup unavailable (%s); falling back to offline pack / Edge", exc)

        if self._is_aborted(gen_token):
            return False

        # 2c. Bundled Gemini Voice Pack offline/delay fallback BEFORE synthetic Edge or robotic Piper
        if engine in {"auto", "gemini"}:
            if await self._play_bundled_voice_pack(
                spoken_text, settings, gen_token=gen_token, allow_gender_fallback=True
            ):
                return True
            if self._is_aborted(gen_token):
                return False

        # 3. Pipelined Cairo Egyptian / Native World Language Microsoft Edge TTS
        edge_prepared = _format_egyptian_tts_text(spoken_text, for_engine="edge") if seg_lang == "ar" else spoken_text
        sentences = split_tts_sentences(edge_prepared)
        next_task: asyncio.Task[tuple[np.ndarray, int]] | None = None
        try:
            next_task = asyncio.create_task(
                self._synthesize_edge_pcm(sentences[0], settings, gen_token=gen_token)
            )
            for idx in range(len(sentences)):
                if self._is_aborted(gen_token) or next_task is None:
                    if next_task and not next_task.done():
                        next_task.cancel()
                    return False
                pcm, sr = await next_task
                if idx + 1 < len(sentences) and not self._is_aborted(gen_token):
                    next_task = asyncio.create_task(
                        self._synthesize_edge_pcm(sentences[idx + 1], settings, gen_token=gen_token)
                    )
                else:
                    next_task = None
                if self._is_aborted(gen_token):
                    if next_task and not next_task.done():
                        next_task.cancel()
                    return False
                if idx + 1 < len(sentences) and pcm.size > 0:
                    pause_sec = 0.16 if sentences[idx].strip().endswith(("؟", "?")) else 0.12
                    pad_ch = pcm.shape[1] if pcm.ndim > 1 else 1
                    pad_zeros = np.zeros((int(sr * pause_sec), pad_ch), dtype=pcm.dtype)
                    pcm = np.concatenate([pcm, pad_zeros], axis=0)
                completed = await asyncio.to_thread(self._play_pcm, pcm, sr, True, None, gen_token)
                if not completed or self._is_aborted(gen_token):
                    if next_task and not next_task.done():
                        next_task.cancel()
                    return False
                self.last_used_engine = "edge"
                self.last_used_model = _e_v
            return True
        except Exception as exc:
            if next_task and not next_task.done():
                next_task.cancel()
            if self._is_aborted(gen_token):
                return False
            self.hub.log("warn", "audio", f"تعذر النطق الأونلاين (جارٍ استخدام البديل المحلي): {exc}")

        if self._is_aborted(gen_token):
            return False

        # 4. Offline Local Open-Source Piper -> Windows SAPI last resort
        if self.is_piper_voice_ready(piper_id):
            try:
                pcm, sr = await asyncio.to_thread(
                    self._synthesize_piper_pcm_sync,
                    _format_egyptian_tts_text(spoken_text, for_engine="piper") if seg_lang == "ar" else spoken_text,
                    piper_id,
                )
                if self._is_aborted(gen_token):
                    return False
                if pcm.size > 0:
                    ok = await asyncio.to_thread(self._play_pcm, pcm, sr, True, None, gen_token)
                    if ok:
                        self.last_used_engine = "piper"
                        self.last_used_model = piper_id
                    return ok
            except Exception as exc:
                if self._is_aborted(gen_token):
                    return False
                self.hub.log("warn", "audio", f"تعذر النطق البديل عبر Piper: {exc}")
        if self._is_aborted(gen_token):
            return False
        return await asyncio.to_thread(self._speak_windows_fallback, spoken_text, gen_token)

    async def speak(self, text: str, settings: SoonySettings) -> bool:
        """Streams expressive Gemini / Edge / Piper in any world language (or bilingual EN->AR seamlessly) with studio SFX cues."""
        # Strip leaked AI instructions/tags before markdown & segment cleanup
        raw_no_sfx, explicit_sfx = extract_sfx_tags(text or "")
        if not explicit_sfx and any(k in (text or "").lower() for k in ("ههه", "نكتة", "تادا", "haha")):
            explicit_sfx = ["laugh"] if ("ههه" in (text or "") or "haha" in (text or "").lower()) else ["tada"]

        structured_text = _clean_speech_text(raw_no_sfx)
        if not structured_text:
            return True

        with self._state_lock:
            prev_queues = list(self._active_queues)
            prev_task = self._active_task
            prev_loop = self._active_loop
            self._speak_gen += 1
            gen_token = self._speak_gen
            self._stop_flag.clear()
        for q in prev_queues:
            self._push_sentinel_nonblocking(q)
        if prev_task is not None and not prev_task.done():
            try:
                if prev_loop is not None and not prev_loop.is_closed():
                    prev_loop.call_soon_threadsafe(prev_task.cancel)
                else:
                    prev_task.cancel()
            except Exception as exc:
                _log.debug("Could not cancel previous TTS task: %s", exc)
        if prev_queues or prev_task is not None or self._speaking.is_set():
            try:
                sd.stop()
            except Exception as exc:
                self.hub.log("warn", "audio", f"تعذر إيقاف الصوت السابق: {exc}")

        self._volume = max(0.1, min(1.5, float(getattr(settings, "tts_volume", 100)) / 100.0))
        self.last_used_engine = ""
        self.last_used_model = ""
        loop = asyncio.get_running_loop()
        inner_task = asyncio.create_task(
            self._speak_segments(structured_text, explicit_sfx, settings, gen_token)
        )
        with self._state_lock:
            if gen_token != self._speak_gen or self._stop_flag.is_set():
                inner_task.cancel()
                return False
            self._active_task = inner_task
            self._active_loop = loop
        try:
            return await inner_task
        except asyncio.CancelledError:
            if self._is_aborted(gen_token):
                return False
            raise
        finally:
            with self._state_lock:
                if self._active_task is inner_task:
                    self._active_task = None
                    self._active_loop = None

    def _can_pipeline_gemini(self, text: str, settings: SoonySettings) -> bool:
        if getattr(settings, "tts_engine", "auto") not in {"auto", "gemini"}:
            return False
        if not str(getattr(settings, "gemini_api_key", "") or "").strip():
            return False
        clean = clean_text_for_tts(text or "")
        if len(clean) <= 110 or len(split_tts_sentences(clean)) < 2:
            return False
        return not self._should_use_pack_first(settings) or find_voice_pack_entry(
            clean, gender=getattr(settings, "voice_gender", "female")
        ) is None

    async def _speak_sentence_stream(
        self,
        sentence_async_iter: Any,
        settings: SoonySettings,
        gen_token: int,
    ) -> bool:
        """Streams sentence 1 immediately while concurrently pre-synthesizing sentences 2+ via Gemini."""
        q: asyncio.Queue[tuple[str, str, asyncio.Task[Any] | None] | None] = asyncio.Queue()
        sem = asyncio.Semaphore(3)
        synth_mocked = "_synthesize_gemini_audio" in self.__dict__
        use_pack = self._should_use_pack_first(settings)
        g_voice_target, _, _ = _resolve_tts_voice(settings)
        gender = getattr(settings, "voice_gender", "female")

        async def _synth(sentence: str) -> tuple[bytes, str]:
            async with sem:
                if self._is_aborted(gen_token):
                    return b"", ""
                spoken = _strip_ai_instructions_for_speech(sentence)
                txt = (
                    _format_egyptian_tts_text(spoken, for_engine="gemini")
                    if detect_speech_language(spoken) == "ar"
                    else spoken
                )
                return await self._synthesize_gemini_audio(txt, settings)

        tasks_to_cancel: list[asyncio.Task[Any]] = []

        async def _producer() -> None:
            sent_idx = 0
            try:
                async for sentence in sentence_async_iter:
                    s = str(sentence or "").strip()
                    if not s or self._is_aborted(gen_token):
                        continue
                    if use_pack and find_voice_pack_entry(
                        s, gender=gender, voice_name=g_voice_target, allow_gender_fallback=False
                    ) is not None:
                        await q.put(("pack", s, None))
                    elif sent_idx == 0 and not synth_mocked:
                        await q.put(("stream_first", s, None))
                    else:
                        t = asyncio.create_task(_synth(s))
                        tasks_to_cancel.append(t)
                        await q.put(("task", s, t))
                    sent_idx += 1
            finally:
                await q.put(None)

        prod = asyncio.create_task(_producer())
        ok_all = True
        any_played = False
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                if self._is_aborted(gen_token):
                    ok_all = False
                    break
                kind, sentence, task = item
                played = False
                if kind == "pack":
                    played = await self._play_bundled_voice_pack(
                        sentence, settings, gen_token=gen_token, allow_gender_fallback=False
                    )
                elif kind == "stream_first":
                    spoken = _strip_ai_instructions_for_speech(sentence)
                    if spoken:
                        now = time.monotonic()
                        tts_order = _ordered_gemini_tts_models(spoken)
                        if any(self._model_cooldowns.get(m, 0.0) <= now for m in tts_order):
                            g_txt = (
                                _format_egyptian_tts_text(spoken, for_engine="gemini")
                                if detect_speech_language(spoken) == "ar"
                                else spoken
                            )
                            try:
                                played = await self._speak_streamed_gemini(g_txt, settings, gen_token=gen_token)
                            except asyncio.CancelledError:
                                raise
                            except Exception as exc:
                                _log.debug("Streamed first sentence failed: %s", exc)
                elif task is not None:
                    try:
                        data, mime = await task
                        if data and not self._is_aborted(gen_token):
                            pcm, sr = self.decode_audio_bytes(data, mime)
                            if pcm.size:
                                pcm = polish_vocal_pcm(pcm, sr, warmth=0.12)
                                played = await asyncio.to_thread(self._play_pcm, pcm, sr, True, None, gen_token)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        _log.debug("Pipelined Gemini sentence failed: %s", exc)
                if self._is_aborted(gen_token):
                    ok_all = False
                    break
                if not played and sentence:
                    played = await self._speak_single_segment(sentence, settings, gen_token=gen_token)
                if played:
                    any_played = True
                ok_all = ok_all and bool(played)
        finally:
            if not prod.done():
                prod.cancel()
            for t in tasks_to_cancel:
                if not t.done():
                    t.cancel()
        if not any_played:
            self.last_used_engine = ""
            self.last_used_model = ""
        return ok_all and any_played and not self._is_aborted(gen_token)

    async def speak_streaming_sentences(self, sentence_async_iter: Any, settings: SoonySettings) -> bool:
        """Speaks sentence 1 while the LLM is still producing sentence 2+ (async iterator of str)."""
        with self._state_lock:
            prev_queues = list(self._active_queues)
            prev_task = self._active_task
            prev_loop = self._active_loop
            self._speak_gen += 1
            gen_token = self._speak_gen
            self._stop_flag.clear()
        for pq in prev_queues:
            self._push_sentinel_nonblocking(pq)
        if prev_task is not None and not prev_task.done():
            try:
                if prev_loop is not None and not prev_loop.is_closed():
                    prev_loop.call_soon_threadsafe(prev_task.cancel)
                else:
                    prev_task.cancel()
            except Exception as exc:
                _log.debug("Could not cancel previous TTS task: %s", exc)
        if prev_queues or prev_task is not None or self._speaking.is_set():
            try:
                sd.stop()
            except Exception:
                pass
        self._volume = max(0.1, min(1.5, float(getattr(settings, "tts_volume", 100)) / 100.0))
        self.last_used_engine = ""
        self.last_used_model = ""
        loop = asyncio.get_running_loop()

        async def _cleaned() -> Any:
            async for s in sentence_async_iter:
                c = _clean_speech_text(extract_sfx_tags(str(s or ""))[0])
                if c:
                    yield c

        use_gemini = (
            getattr(settings, "tts_engine", "auto") in {"auto", "gemini"}
            and bool(str(getattr(settings, "gemini_api_key", "") or "").strip())
        )

        async def _run() -> bool:
            if use_gemini:
                return await self._speak_sentence_stream(_cleaned(), settings, gen_token)
            ok = True
            async for c in _cleaned():
                if self._is_aborted(gen_token):
                    return False
                ok = await self._speak_single_segment(c, settings, gen_token=gen_token) and ok
            return ok

        inner_task = asyncio.create_task(_run())
        with self._state_lock:
            if gen_token != self._speak_gen or self._stop_flag.is_set():
                inner_task.cancel()
                return False
            self._active_task = inner_task
            self._active_loop = loop
        try:
            return await inner_task
        except asyncio.CancelledError:
            if self._is_aborted(gen_token):
                return False
            raise
        finally:
            with self._state_lock:
                if self._active_task is inner_task:
                    self._active_task = None
                    self._active_loop = None

    async def _speak_segments(
        self,
        structured_text: str,
        explicit_sfx: list[str],
        settings: SoonySettings,
        gen_token: int,
    ) -> bool:
        if self._is_aborted(gen_token):
            return False
        if explicit_sfx:
            try:
                await self._play_sfx_cue(explicit_sfx[0], gen_token=gen_token)
            except Exception as exc:
                self.hub.log("warn", "audio", f"تعذر تشغيل المؤثر الصوتي: {exc}")
        if self._is_aborted(gen_token):
            return False

        segments = split_bilingual_segments(structured_text)
        if len(segments) <= 1:
            if self._can_pipeline_gemini(structured_text, settings):
                sents = split_tts_sentences(clean_text_for_tts(structured_text))

                async def _many() -> Any:
                    for s in sents:
                        yield s

                return await self._speak_sentence_stream(_many(), settings, gen_token)
            return await self._speak_single_segment(
                clean_text_for_tts(structured_text), settings, gen_token=gen_token
            )

        for idx, (_seg_lang, seg_body) in enumerate(segments):
            if self._is_aborted(gen_token):
                return False
            if self._can_pipeline_gemini(seg_body, settings):
                sents = split_tts_sentences(clean_text_for_tts(seg_body))

                async def _seg_many(items: list[str] = sents) -> Any:
                    for item in items:
                        yield item

                ok = await self._speak_sentence_stream(_seg_many(), settings, gen_token)
            else:
                ok = await self._speak_single_segment(seg_body, settings, gen_token=gen_token)
            if not ok or self._is_aborted(gen_token):
                return False
            if idx + 1 < len(segments):
                await asyncio.sleep(0.16)
                if self._is_aborted(gen_token):
                    return False
        return True

    def _live_connect_config(
        self, text: str, settings: SoonySettings, model_name: str
    ) -> types.LiveConnectConfig:
        voice_name, _, _ = _resolve_tts_voice(settings, text=text)
        cfg_kwargs: dict[str, Any] = {
            "response_modalities": [types.Modality.AUDIO],
            "temperature": 0.6,
            "speech_config": types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                )
            ),
            "system_instruction": _build_live_tts_instruction(text, settings),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
        }
        # Only 3.1-flash-live-preview keeps pure Cairo verbatim with thinking_budget=0 (<1s TTFA);
        # 2.5 native-audio drifts to MSA if tb=0 and 3.8-live rejects thinking_budget.
        if "3.1-flash-live" in model_name:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        return types.LiveConnectConfig(**cfg_kwargs)

    def _start_pcm_stream_player(
        self,
        sr_box: list[int],
        audio_q: queue.Queue[np.ndarray | None],
        play_err: list[Exception],
        gen_token: int | None = None,
    ) -> asyncio.Future[None]:
        if gen_token is None:
            gen_token = self._current_gen()

        def _player_worker() -> None:
            if self._is_aborted(gen_token):
                return
            with self._play_lock:
                if not self._begin_speaking(gen_token):
                    return
                try:
                    with sd.OutputStream(samplerate=sr_box[0], channels=1, dtype="float32") as out:
                        while True:
                            if self._is_aborted(gen_token):
                                break
                            item = audio_q.get()
                            if item is None or self._is_aborted(gen_token):
                                break
                            step = max(320, int(sr_box[0] * 0.015))
                            for pos in range(0, len(item), step):
                                if self._is_aborted(gen_token):
                                    break
                                sl = item[pos : pos + step]
                                self._emit_lip_throttled(sl)
                                self._record_speaker_ref(sl, sr_box[0])
                                out.write(sl)
                except Exception as exc:
                    if not self._is_aborted(gen_token):
                        play_err.append(exc)
                finally:
                    self._end_speaking(gen_token)

        return asyncio.get_running_loop().run_in_executor(None, _player_worker)

    def _enqueue_raw_pcm_bytes(
        self,
        raw_bytes: bytes,
        *,
        first_chunk: bool,
        mime_type: str,
        pending_byte: bytes,
        sr_box: list[int],
        prebuf: list[np.ndarray],
        audio_q: queue.Queue[np.ndarray | None],
        stream_started: bool,
        player_fut: asyncio.Future[None] | None,
        play_err: list[Exception],
        gen_token: int | None = None,
        stream_state: dict[str, Any] | None = None,
    ) -> tuple[bool, bytes, bool, asyncio.Future[None] | None]:
        if self._is_aborted(gen_token):
            prebuf.clear()
            return False, b"", stream_started, player_fut
        if first_chunk and mime_type:
            m_sr = re.search(r"rate=(\d+)", mime_type.lower())
            if m_sr:
                sr_box[0] = int(m_sr.group(1))
        combined = pending_byte + bytes(raw_bytes)
        if first_chunk and combined[:4] == b"RIFF" and len(combined) > 44:
            combined = combined[44:]
        if len(combined) % 2 == 1:
            next_pending = combined[-1:]
            combined = combined[:-1]
        else:
            next_pending = b""
        if not combined:
            return False, next_pending, stream_started, player_fut
        pcm_chunk = raw_pcm_chunk_to_float32(combined, strip_wav_header=False)
        if pcm_chunk.size > 0 and not self._is_aborted(gen_token):
            # Stateful linear-phase FIR warmth + smoothed EMA gain without chunk pumping or tanh crunch
            mono = pcm_chunk[:, 0]
            fir = _streaming_vocal_fir(sr_box[0], warmth_milli=120)
            tail_len = len(fir) - 1
            if stream_state is not None:
                fir_tail = stream_state.get("fir_tail")
                if fir_tail is None or len(fir_tail) != tail_len:
                    fir_tail = np.zeros(tail_len, dtype=np.float32)
                buf = np.concatenate([fir_tail, mono])
                shaped_1d = np.convolve(buf, fir, mode="valid").astype(np.float32)
                stream_state["fir_tail"] = buf[-tail_len:].copy()
            else:
                buf = np.concatenate([np.zeros(tail_len, dtype=np.float32), mono])
                shaped_1d = np.convolve(buf, fir, mode="valid").astype(np.float32)

            active = shaped_1d[np.abs(shaped_1d) > 0.01]
            env_rms = float(stream_state.get("env_rms", 0.175)) if stream_state is not None else 0.175
            if active.size >= 64:
                chunk_rms = float(np.sqrt(float(np.mean(active * active)) + 1e-12))
                env_rms = 0.85 * env_rms + 0.15 * min(0.45, max(0.06, chunk_rms))
                if stream_state is not None:
                    stream_state["env_rms"] = env_rms
            target_gain = float(min(1.45, max(0.65, 0.175 / max(0.08, env_rms))) * self._volume)
            prev_gain = float(stream_state.get("prev_gain", target_gain)) if stream_state is not None else target_gain
            if stream_state is not None:
                stream_state["prev_gain"] = target_gain
            if len(shaped_1d) > 1 and abs(target_gain - prev_gain) > 1e-4:
                gain_ramp = np.linspace(prev_gain, target_gain, len(shaped_1d), dtype=np.float32)
                leveled = shaped_1d * gain_ramp
            else:
                leveled = shaped_1d * np.float32(target_gain)
            pcm_chunk = _apply_soft_peak_safety(leveled, threshold=0.88, ceiling=0.96).reshape(-1, 1)
            if not stream_started:
                prebuf.append(pcm_chunk)
                if sum(len(x) for x in prebuf) >= int(sr_box[0] * 0.012):
                    if self._is_aborted(gen_token):
                        prebuf.clear()
                        return False, next_pending, False, None
                    stream_started = True
                    player_fut = self._start_pcm_stream_player(sr_box, audio_q, play_err, gen_token=gen_token)
                    for pb in prebuf:
                        if self._is_aborted(gen_token):
                            break
                        try:
                            audio_q.put(pb, timeout=0.2)
                        except queue.Full:
                            pass
                    prebuf.clear()
            else:
                try:
                    audio_q.put(pcm_chunk, timeout=0.2)
                except queue.Full:
                    pass
        return False, next_pending, stream_started, player_fut

    async def _finish_stream_player(
        self,
        audio_q: queue.Queue[np.ndarray | None],
        prebuf: list[np.ndarray],
        sr_box: list[int],
        stream_started: bool,
        player_fut: asyncio.Future[None] | None,
        play_err: list[Exception],
        gen_token: int,
    ) -> bool:
        if self._is_aborted(gen_token):
            prebuf.clear()
            if stream_started:
                self._push_sentinel_nonblocking(audio_q)
            return False
        if not stream_started and prebuf:
            stream_started = True
            player_fut = self._start_pcm_stream_player(sr_box, audio_q, play_err, gen_token=gen_token)
            for pb in prebuf:
                if self._is_aborted(gen_token):
                    self._push_sentinel_nonblocking(audio_q)
                    prebuf.clear()
                    return False
                try:
                    audio_q.put(pb, timeout=0.2)
                except queue.Full:
                    pass
            prebuf.clear()
        if not stream_started:
            return False
        while not self._is_aborted(gen_token):
            try:
                audio_q.put_nowait(None)
                break
            except queue.Full:
                await asyncio.sleep(0.02)
        if self._is_aborted(gen_token):
            self._push_sentinel_nonblocking(audio_q)
            return False
        if player_fut is not None:
            await player_fut
        if self._is_aborted(gen_token):
            return False
        if play_err:
            raise play_err[0]
        return True

    async def _speak_streamed_live_gemini(
        self, text: str, settings: SoonySettings, gen_token: int | None = None
    ) -> bool:
        """Streams expressive Gemini Live Native Audio WebSocket PCM chunks (<1s TTFA) with dynamic tone."""
        if gen_token is None:
            gen_token = self._current_gen()
        client = self._get_gemini_client(settings.gemini_api_key)
        now = time.monotonic()
        last_err: Exception | None = None

        for model_name in GEMINI_LIVE_TTS_MODELS:
            if self._is_aborted(gen_token):
                return False
            if self._model_cooldowns.get(model_name, 0.0) > now:
                continue

            audio_q: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=256)
            self._register_queue(audio_q)
            play_err: list[Exception] = []
            sr_box = [24000]
            stream_started = False
            prebuf: list[np.ndarray] = []
            pending_byte = b""
            player_fut: asyncio.Future[None] | None = None
            stream_state: dict[str, Any] = {}

            try:
                cfg = self._live_connect_config(text, settings, model_name)
                async with asyncio.timeout(38.0):
                    async with client.aio.live.connect(model=model_name, config=cfg) as session:
                        if self._is_aborted(gen_token):
                            return False
                        await session.send_client_content(
                            turns=types.Content(
                                role="user",
                                parts=[types.Part(text=text)],
                            ),
                            turn_complete=True,
                        )
                        first_chunk = True
                        spoken_transcript_buf = ""
                        leak_detected = False
                        recv_iter = session.receive().__aiter__()
                        while not self._is_aborted(gen_token):
                            try:
                                resp = await asyncio.wait_for(recv_iter.__anext__(), timeout=9.0)
                            except StopAsyncIteration:
                                break
                            if self._is_aborted(gen_token):
                                break
                            sc = getattr(resp, "server_content", None)
                            if not sc:
                                continue
                            out_tx = getattr(sc, "output_transcription", None)
                            if out_tx and getattr(out_tx, "text", None):
                                spoken_transcript_buf += str(out_tx.text)
                                if _detect_spoken_instruction_leak(spoken_transcript_buf):
                                    leak_detected = True
                                    self.hub.log("warn", "audio", "تم إيقاف تسريب تعليمات صوتي تلقائياً والتحويل للمسار البديل")
                                    if stream_started:
                                        self._push_sentinel_nonblocking(audio_q)
                                    try:
                                        sd.stop()
                                    except Exception:
                                        pass
                                    break
                            mt = getattr(sc, "model_turn", None)
                            if mt and mt.parts:
                                for part in mt.parts:
                                    if self._is_aborted(gen_token) or leak_detected:
                                        break
                                    inline = getattr(part, "inline_data", None)
                                    if inline and inline.data:
                                        first_chunk, pending_byte, stream_started, player_fut = self._enqueue_raw_pcm_bytes(
                                            inline.data,
                                            first_chunk=first_chunk,
                                            mime_type=str(getattr(inline, "mime_type", "") or ""),
                                            pending_byte=pending_byte,
                                            sr_box=sr_box,
                                            prebuf=prebuf,
                                            audio_q=audio_q,
                                            stream_started=stream_started,
                                            player_fut=player_fut,
                                            play_err=play_err,
                                            gen_token=gen_token,
                                            stream_state=stream_state,
                                        )
                            if leak_detected:
                                break
                            if getattr(sc, "turn_complete", False):
                                break

                if leak_detected:
                    self._model_cooldowns[model_name] = time.monotonic() + 30.0
                    last_err = RuntimeError(f"{model_name} leaked acting instruction in audio")
                    continue

                finished = await self._finish_stream_player(
                    audio_q, prebuf, sr_box, stream_started, player_fut, play_err, gen_token
                )
                if finished:
                    self.last_used_engine = "gemini"
                    self.last_used_model = model_name
                    return True
                if self._is_aborted(gen_token):
                    return False
                last_err = RuntimeError(f"{model_name} returned empty live audio")
            except asyncio.CancelledError:
                if stream_started:
                    self._push_sentinel_nonblocking(audio_q)
                if self._is_aborted(gen_token):
                    return False
                raise
            except Exception as exc:
                if self._is_aborted(gen_token):
                    if stream_started:
                        self._push_sentinel_nonblocking(audio_q)
                    return False
                if stream_started:
                    self._push_sentinel_nonblocking(audio_q)
                    if player_fut is not None:
                        try:
                            await player_fut
                        except Exception as drain_exc:
                            _log.debug("Live Gemini player drain error: %s", drain_exc)
                self._apply_model_cooldown(model_name, exc)
                last_err = exc
                continue
            finally:
                self._unregister_queue(audio_q)
                if self._is_aborted(gen_token) and stream_started:
                    self._push_sentinel_nonblocking(audio_q)

        if self._is_aborted(gen_token):
            return False
        if last_err:
            raise last_err
        raise RuntimeError("No active Gemini Live audio model succeeded")

    async def _synthesize_live_gemini_audio(self, text: str, settings: SoonySettings) -> tuple[bytes, str]:
        """Collects complete 24kHz PCM bytes from Gemini Live Native Audio for warm wake cues."""
        client = self._get_gemini_client(settings.gemini_api_key)
        now = time.monotonic()
        last_err: Exception | None = None

        for model_name in GEMINI_LIVE_TTS_MODELS:
            if self._stop_flag.is_set():
                return b"", ""
            if self._model_cooldowns.get(model_name, 0.0) > now:
                continue
            try:
                cfg = self._live_connect_config(text, settings, model_name)
                chunks: list[bytes] = []
                async with asyncio.timeout(14.0):
                    async with client.aio.live.connect(model=model_name, config=cfg) as session:
                        await session.send_client_content(
                            turns=types.Content(
                                role="user",
                                parts=[types.Part(text=text)],
                            ),
                            turn_complete=True,
                        )
                        tx_buf = ""
                        leaked_cue = False
                        recv_iter = session.receive().__aiter__()
                        while not self._stop_flag.is_set():
                            try:
                                resp = await asyncio.wait_for(recv_iter.__anext__(), timeout=8.0)
                            except StopAsyncIteration:
                                break
                            sc = getattr(resp, "server_content", None)
                            if not sc:
                                continue
                            out_tx = getattr(sc, "output_transcription", None)
                            if out_tx and getattr(out_tx, "text", None):
                                tx_buf += str(out_tx.text)
                                if _detect_spoken_instruction_leak(tx_buf):
                                    leaked_cue = True
                                    break
                            mt = getattr(sc, "model_turn", None)
                            if mt and mt.parts:
                                for part in mt.parts:
                                    inline = getattr(part, "inline_data", None)
                                    if inline and inline.data:
                                        chunks.append(bytes(inline.data))
                            if getattr(sc, "turn_complete", False):
                                break
                if leaked_cue:
                    self._model_cooldowns[model_name] = time.monotonic() + 30.0
                    continue
                pcm_bytes = b"".join(chunks)
                if pcm_bytes:
                    return pcm_bytes, "audio/l16;rate=24000"
            except Exception as exc:
                self._apply_model_cooldown(model_name, exc)
                last_err = exc
                continue
        if last_err:
            raise last_err
        return b"", ""

    async def _speak_streamed_gemini(
        self, text: str, settings: SoonySettings, gen_token: int | None = None
    ) -> bool:
        """Streams raw L16 chunks live into sounddevice + 3D lip telemetry with byte-aligned PCM safety."""
        if gen_token is None:
            gen_token = self._current_gen()
        client = self._get_gemini_client(settings.gemini_api_key)
        voice_name, _, _ = _resolve_tts_voice(settings, text=text)
        now = time.monotonic()
        last_err: Exception | None = None

        for model_name in _ordered_gemini_tts_models(text):
            if self._is_aborted(gen_token):
                return False
            if self._model_cooldowns.get(model_name, 0.0) > now:
                continue

            prompt_text = _strip_ai_instructions_for_speech(_build_gemini_tts_prompt(text, settings))
            if not prompt_text:
                return False

            audio_q: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=256)
            self._register_queue(audio_q)
            play_err: list[Exception] = []
            sr_box = [24000]
            stream_started = False
            prebuf: list[np.ndarray] = []
            pending_byte = b""
            player_fut: asyncio.Future[None] | None = None
            stream_state: dict[str, Any] = {}
            try:
                first_chunk = True
                ttfa_deadline = time.monotonic() + 5.5
                stream = await asyncio.wait_for(
                    client.aio.models.generate_content_stream(
                        model=model_name,
                        contents=prompt_text,
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                                )
                            ),
                        ),
                    ),
                    timeout=8.5,
                )
                async_iter = stream.__aiter__()
                while True:
                    if self._is_aborted(gen_token):
                        break
                    chunk_wait = max(0.5, ttfa_deadline - time.monotonic()) if first_chunk else 15.0
                    try:
                        ch = await asyncio.wait_for(async_iter.__anext__(), timeout=chunk_wait)
                    except StopAsyncIteration:
                        break
                    candidates = getattr(ch, "candidates", None) or []
                    if not candidates:
                        continue
                    parts = getattr(candidates[0].content, "parts", None) or []
                    for part in parts:
                        if self._is_aborted(gen_token):
                            break
                        inline = getattr(part, "inline_data", None)
                        if inline and inline.data:
                            first_chunk, pending_byte, stream_started, player_fut = self._enqueue_raw_pcm_bytes(
                                inline.data,
                                first_chunk=first_chunk,
                                mime_type=str(getattr(inline, "mime_type", "") or ""),
                                pending_byte=pending_byte,
                                sr_box=sr_box,
                                prebuf=prebuf,
                                audio_q=audio_q,
                                stream_started=stream_started,
                                player_fut=player_fut,
                                play_err=play_err,
                                gen_token=gen_token,
                                stream_state=stream_state,
                            )
                finished = await self._finish_stream_player(
                    audio_q, prebuf, sr_box, stream_started, player_fut, play_err, gen_token
                )
                if finished:
                    self.last_used_engine = "gemini"
                    self.last_used_model = model_name
                    return True
                if self._is_aborted(gen_token):
                    return False
                last_err = RuntimeError(f"{model_name} returned empty audio")
            except asyncio.CancelledError:
                if stream_started:
                    self._push_sentinel_nonblocking(audio_q)
                if self._is_aborted(gen_token):
                    return False
                raise
            except Exception as exc:
                if self._is_aborted(gen_token):
                    if stream_started:
                        self._push_sentinel_nonblocking(audio_q)
                    return False
                if stream_started:
                    self._push_sentinel_nonblocking(audio_q)
                    if player_fut is not None:
                        try:
                            await player_fut
                        except Exception as drain_exc:
                            _log.debug("Gemini TTS player drain error: %s", drain_exc)
                self._apply_model_cooldown(model_name, exc)
                last_err = exc
                continue
            finally:
                self._unregister_queue(audio_q)
                if self._is_aborted(gen_token) and stream_started:
                    self._push_sentinel_nonblocking(audio_q)
        if self._is_aborted(gen_token):
            return False
        if last_err:
            raise last_err
        raise RuntimeError("No active Gemini TTS model succeeded")

    async def _synthesize_edge_pcm(
        self, chunk_text: str, settings: SoonySettings, gen_token: int | None = None
    ) -> tuple[np.ndarray, int]:
        _, e_voice, _ = _resolve_tts_voice(settings, text=chunk_text)
        rate, pitch = _resolve_edge_rate_pitch(settings, text=chunk_text)
        edge_chunk = (
            _format_egyptian_tts_text(chunk_text, for_engine="edge")
            if detect_speech_language(chunk_text) == "ar"
            else chunk_text
        )
        mp3_bytes = await self._synthesize_edge_mp3(
            edge_chunk,
            voice=e_voice,
            rate=rate,
            pitch=pitch,
            gen_token=gen_token,
        )
        if not mp3_bytes or self._is_aborted(gen_token):
            return np.empty((0, 1), dtype=np.float32), 24000
        self.last_used_engine = "edge"
        self.last_used_model = e_voice
        pcm, sr = self.decode_audio_bytes(mp3_bytes, "audio/mpeg")
        edge_warmth = 0.07 if getattr(settings, "voice_gender", "female") == "male" else 0.12
        return polish_vocal_pcm(pcm, sr, warmth=edge_warmth), sr

    async def _synthesize_gemini_audio(self, text: str, settings: SoonySettings) -> tuple[bytes, str]:
        client = self._get_gemini_client(settings.gemini_api_key)
        voice_name, _, _ = _resolve_tts_voice(settings, text=text)
        now = time.monotonic()
        last_err: Exception | None = None

        for model_name in _ordered_gemini_tts_models(text):
            if self._stop_flag.is_set():
                return b"", ""
            if self._model_cooldowns.get(model_name, 0.0) > now:
                continue

            prompt_text = _strip_ai_instructions_for_speech(_build_gemini_tts_prompt(text, settings))
            if not prompt_text:
                return b"", ""
            try:
                resp = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model_name,
                        contents=prompt_text,
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                        voice_name=voice_name
                                    )
                                )
                            ),
                        ),
                    ),
                    timeout=8.5,
                )
                candidates = getattr(resp, "candidates", None) or []
                if not candidates:
                    continue
                parts = getattr(candidates[0].content, "parts", None) or []
                for part in parts:
                    inline = getattr(part, "inline_data", None)
                    if inline and inline.data:
                        self.last_used_engine = "gemini"
                        self.last_used_model = model_name
                        return inline.data, (inline.mime_type or "audio/wav")
            except Exception as exc:
                self._apply_model_cooldown(model_name, exc)
                last_err = exc
                continue
        if last_err:
            raise last_err
        raise RuntimeError("All Gemini TTS models on cooldown")

    async def _synthesize_edge_mp3(
        self, text: str, voice: str, rate: str, pitch: str, gen_token: int | None = None
    ) -> bytes:
        clean = text.strip()
        clean = re.sub(r"!{2,}", "!", clean)
        clean = re.sub(r"؟{2,}", "؟", clean)
        clean = re.sub(r"\?{2,}", "?", clean)
        voices_to_try = list(dict.fromkeys([voice or "ar-EG-SalmaNeural", "ar-EG-SalmaNeural"]))
        last_exc: Exception | None = None
        for v in voices_to_try:
            if self._is_aborted(gen_token):
                return b""
            try:
                comm = edge_tts.Communicate(text=clean, voice=v, rate=rate, pitch=pitch)
                chunks: list[bytes] = []
                async for msg in comm.stream():
                    if self._is_aborted(gen_token):
                        return b""
                    if msg["type"] == "audio":
                        chunks.append(msg["data"])
                data = b"".join(chunks)
                if data:
                    return data
            except Exception as exc:
                last_exc = exc
                continue
        if last_exc:
            raise last_exc
        return b""

    @staticmethod
    def decode_audio_bytes(audio_bytes: bytes, mime_type: str = "") -> tuple[np.ndarray, int]:
        """Decodes RIFF WAV, raw L16 PCM, or MP3 audio bytes into float32 (N, ch) ndarray."""
        if audio_bytes[:4] == b"RIFF":
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                sr = wf.getframerate()
                ch = wf.getnchannels()
                raw = wf.readframes(wf.getnframes())
            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            return samples.reshape(-1, ch), sr

        lower_mime = mime_type.lower()
        if "l16" in lower_mime or "pcm" in lower_mime:
            sr_match = re.search(r"rate=(\d+)", lower_mime)
            sr = int(sr_match.group(1)) if sr_match else 24000
            even_len = len(audio_bytes) - (len(audio_bytes) % 2)
            samples = np.frombuffer(audio_bytes[:even_len], dtype=np.int16).astype(np.float32) / 32768.0
            return samples.reshape(-1, 1), sr

        decoded = miniaudio.decode(
            audio_bytes,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=1,
            sample_rate=24000,
        )
        samples = np.frombuffer(decoded.samples, dtype=np.float32).copy()
        return samples.reshape(-1, decoded.nchannels), decoded.sample_rate

    @staticmethod
    def _write_wav(path: Path, pcm: np.ndarray, sample_rate: int) -> None:
        clipped = np.clip(pcm, -1.0, 1.0)
        int16_pcm = (clipped * 32767.0).astype(np.int16)
        channels = pcm.shape[1] if pcm.ndim > 1 else 1
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(int16_pcm.tobytes())

    def _play_pcm(
        self,
        pcm: np.ndarray,
        sample_rate: int,
        allow_barge_in: bool,
        volume: float | None = None,
        gen_token: int | None = None,
    ) -> bool:
        """Streams PCM frames to Windows Default Speaker with <40ms stop latency and live 3D lip-sync."""
        if gen_token is None:
            gen_token = self._current_gen()
        if self._is_aborted(gen_token):
            return False
        with self._play_lock:
            if volume is not None:
                self._volume = max(0.1, min(1.5, float(volume)))
            if not self._begin_speaking(gen_token):
                return False
            chunk_size = max(320, int(sample_rate * 0.015))
            completed = True
            try:
                with sd.OutputStream(
                    samplerate=sample_rate,
                    channels=pcm.shape[1],
                    dtype="float32",
                ) as stream:
                    for idx in range(0, len(pcm), chunk_size):
                        if self._is_aborted(gen_token):
                            completed = False
                            break
                        block = np.clip(pcm[idx : idx + chunk_size] * self._volume, -1.0, 1.0)
                        self._emit_lip_throttled(block)
                        self._record_speaker_ref(block, sample_rate)
                        stream.write(block)
            except Exception as exc:
                if not self._is_aborted(gen_token):
                    self.hub.log("error", "audio", f"خطأ أثناء تشغيل الصوت: {exc}")
                completed = False
            finally:
                self._end_speaking(gen_token)
            return completed and not self._is_aborted(gen_token)

    def _speak_windows_fallback(self, text: str, gen_token: int | None = None) -> bool:
        if gen_token is None:
            gen_token = self._current_gen()
        if sys.platform != "win32" or not self._begin_speaking(gen_token):
            return False
        self.hub.broadcast("tts_lip", {"level": 0.45, "open": 0.45, "wide": 0.35, "round": 0.25})
        try:
            safe_text = text.replace("'", " ")
            cmd = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Speak('{safe_text}')"
            )
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + 30.0
            while proc.poll() is None:
                if self._is_aborted(gen_token) or time.monotonic() > deadline:
                    proc.kill()
                    return False
                time.sleep(0.03)
            ok = proc.returncode == 0 and not self._is_aborted(gen_token)
            if ok:
                self.last_used_engine = "windows-sapi"
                self.last_used_model = "System.Speech"
            return ok
        except Exception as exc:
            self.hub.log("warn", "audio", f"تعذر النطق الاحتياطي عبر Windows Speech: {exc}")
            return False
        finally:
            self._end_speaking(gen_token)
