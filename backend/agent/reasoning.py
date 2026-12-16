"""Autonomous Goal Understanding, Pre-Flight App/Cost Inspection & Interactive Clarification."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from agent.launcher import discover_installed_apps
from config import SoonySettings

_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_ARABIC_INDIC_TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

_CONTINUATION_CUES: tuple[str, ...] = (
    "كمل على",
    "كملي على",
    "كمل علي",
    "كملي علي",
    "كمل البحث",
    "كملي البحث",
    "كمل الملف",
    "كملي الملف",
    "كمل التقرير",
    "كملي التقرير",
    "استكمل",
    "استكملي",
    "استكمال",
    "زود عليه",
    "زودي عليه",
    "زود على",
    "زودي على",
    "زود علي",
    "زودي علي",
    "زود صفحات",
    "زودي صفحات",
    "اضف فصول",
    "اضيفي فصول",
    "اضف فصل",
    "اضيفي فصل",
    "ضف على",
    "ضفي على",
    "ضف علي",
    "ضفي علي",
    "ضيف على",
    "ضيفي على",
    "ضيف عليه",
    "ضيفي عليه",
    "تابع البحث",
    "تابعي البحث",
    "تابع الملف",
    "تابعي الملف",
    "اخر بحث",
    "اخر ملف",
    "اخر تقرير",
    "اخر مستند",
    "البحث اللي فات",
    "الملف اللي فات",
    "التقرير اللي فات",
    "المستند اللي فات",
    "البحث السابق",
    "الملف السابق",
    "التقرير السابق",
    "اللي عملناه",
    "اللي عملتيه",
    "اللي عملته",
    "continue the",
    "continue my",
    "continue research",
    "continue on",
    "extend the",
    "extend my",
    "extend file",
    "extend research",
    "resume my research",
    "resume research",
    "resume the",
    "append to",
    "add chapters",
    "add pages to",
)


def _extract_target_file_hint(
    raw: str,
    paths: list[str],
    quoted: list[str],
    is_continuation: bool,
) -> str:
    """Extracts an explicit path, filename, quoted title, or topic hint for continuing prior files/researches."""
    if paths:
        return paths[0]
    m_fname = re.search(r"([^\s\"'،,;<>|*?]+\.(?:docx?|pdf|md|txt))\b", raw, flags=re.I)
    if m_fname:
        return m_fname.group(1).strip()
    if quoted:
        return quoted[0].strip()
    if not is_continuation:
        return ""

    cleaned = raw.translate(_ARABIC_INDIC_TRANS)
    cleaned = re.sub(r"\[(?:OUT_FORMAT|WEB_APPROVED|APP_APPROVED|DIRECT_EXEC)[^\]]*\]", " ", cleaned, flags=re.I)
    cleaned = re.sub(
        r"(?:ب?فونت\s*\d+|font(?:\s+size)?\s*\d+|"
        r"(?:لحد|الى|إلى|حتى|يوصل|ليصل|to|up\s+to|by|\+)\s*\d{1,4}\s*[-]?\s*(?:صفحه|صفحة|صفحات|ورقه|ورقة|ورقات|pages?|sheets?)|"
        r"\d{1,4}\s*[-]?\s*(?:صفحه|صفحة|صفحات|ورقه|ورقة|ورقات|more\s+pages?|extra\s+pages?|pages?|sheets?|فصل|فصول|chapters?|sections?))",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"(?:^|\s)(?:يا سوني|سوني|من فضلك|لو سمحتي|لو سمحت|ممكن|تقدري|"
        r"و?(?:كملي|كمل|استكملي|استكمل|استكمال|زودي|زود|اضيفي|اضف|أضيفي|أضف|ضفي|ضف|ضيفي|ضيف|تابعي|تابع|وسعي|وسع)|"
        r"عليه|عليها|على|علي|لي|لينا|كمان|اضافية|إضافية|اضافي|جديدة|جديد|اخرى|أخرى|"
        r"اخر|آخر|اللي فات|اللي عملناه|اللي عملتيه|اللي عملته|السابق|السابقة|الاخير|الأخير|"
        r"البحث|بحث|الملف|ملف|التقرير|تقرير|المستند|مستند|الدراسة|دراسة|فصول|فصل|"
        r"وورد|word|pdf|بي دي اف|docx|markdown|ثم|وبعدين|وبعدها|و|"
        r"continue|extend|resume|append|add|plus|more|extra|additional|chapters?|sections?|pages?|"
        r"the|my|last|previous|prior|research|report|document|file|to|on|about|for|by|with|into|and|in)(?=\s|$)",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"^(?:عن|حول|في|بخصوص|من|لـ|ل)\s+", "", cleaned.strip())
    # Run once more to strip chained prefixes left after initial removal
    cleaned = re.sub(
        r"^(?:و?(?:كملي|كمل|زودي|زود|اضيفي|اضف|ضف|ضيف|تابعي|تابع)|عليه|على|عن|حول|في|بخصوص)\s+",
        "",
        cleaned.strip(),
        flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,:-؟?،؛\"'«»")
    return cleaned if len(cleaned) >= 2 else ""


def _norm(text: str) -> str:
    clean = _AR_DIACRITICS_RE.sub("", (text or "").strip().lower())
    return clean.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")


APP_PROFILES: dict[str, dict[str, Any]] = {
    "powerpoint": {
        "display": "Microsoft PowerPoint",
        "role_ar": "تصميم وعرض الشرائح التقديمية",
        "is_paid": True,
        "winget_id": "Microsoft.Office",
        "free_alt_name": "LibreOffice Impress",
        "free_alt_winget": "TheDocumentFoundation.LibreOffice",
        "web_alt_name": "Google Slides / Canva",
        "web_alt_url": "https://slides.new",
    },
    "word": {
        "display": "Microsoft Word",
        "role_ar": "كتابة وتنسيق المستندات والأبحاث",
        "is_paid": True,
        "winget_id": "Microsoft.Office",
        "free_alt_name": "LibreOffice Writer",
        "free_alt_winget": "TheDocumentFoundation.LibreOffice",
        "web_alt_name": "Google Docs",
        "web_alt_url": "https://docs.new",
    },
    "excel": {
        "display": "Microsoft Excel",
        "role_ar": "عمل الجداول الحسابية والبيانات",
        "is_paid": True,
        "winget_id": "Microsoft.Office",
        "free_alt_name": "LibreOffice Calc",
        "free_alt_winget": "TheDocumentFoundation.LibreOffice",
        "web_alt_name": "Google Sheets",
        "web_alt_url": "https://sheets.new",
    },
    "photoshop": {
        "display": "Adobe Photoshop",
        "role_ar": "التصميم الجرافيكي وتعديل الصور",
        "is_paid": True,
        "winget_id": "",
        "free_alt_name": "GIMP / Krita",
        "free_alt_winget": "GIMP.GIMP",
        "web_alt_name": "Photopea / Canva",
        "web_alt_url": "https://www.photopea.com",
    },
    "illustrator": {
        "display": "Adobe Illustrator",
        "role_ar": "تصميم الشعارات والفيكتور",
        "is_paid": True,
        "winget_id": "",
        "free_alt_name": "Inkscape",
        "free_alt_winget": "Inkscape.Inkscape",
        "web_alt_name": "Photopea Vector / Canva",
        "web_alt_url": "https://www.photopea.com",
    },
    "premiere": {
        "display": "Adobe Premiere Pro",
        "role_ar": "مونتاج وتعديل الفيديو",
        "is_paid": True,
        "winget_id": "",
        "free_alt_name": "Kdenlive / Shotcut",
        "free_alt_winget": "KDE.Kdenlive",
        "web_alt_name": "CapCut Web / Clipchamp",
        "web_alt_url": "https://www.capcut.com",
    },
    "canva": {
        "display": "Canva",
        "role_ar": "التصميم الجاهز والعروض التقديمية",
        "is_paid": False,
        "winget_id": "Canva.Canva",
        "free_alt_name": "Canva",
        "free_alt_winget": "Canva.Canva",
        "web_alt_name": "Canva Web",
        "web_alt_url": "https://www.canva.com",
    },
    "figma": {
        "display": "Figma",
        "role_ar": "تصميم الواجهات (UI/UX)",
        "is_paid": False,
        "winget_id": "Figma.Figma",
        "free_alt_name": "Figma",
        "free_alt_winget": "Figma.Figma",
        "web_alt_name": "Figma Web",
        "web_alt_url": "https://www.figma.com",
    },
    "libreoffice": {
        "display": "LibreOffice",
        "role_ar": "المستندات والجداول والعروض مجاناً",
        "is_paid": False,
        "winget_id": "TheDocumentFoundation.LibreOffice",
        "free_alt_name": "LibreOffice",
        "free_alt_winget": "TheDocumentFoundation.LibreOffice",
        "web_alt_name": "Google Docs / Sheets",
        "web_alt_url": "https://sheets.new",
    },
    "gimp": {
        "display": "GIMP",
        "role_ar": "التصميم وتعديل الصور مجاناً",
        "is_paid": False,
        "winget_id": "GIMP.GIMP",
        "free_alt_name": "GIMP",
        "free_alt_winget": "GIMP.GIMP",
        "web_alt_name": "Photopea",
        "web_alt_url": "https://www.photopea.com",
    },
    "blender": {
        "display": "Blender",
        "role_ar": "التصميم ثلاثي الأبعاد والأنيميشن",
        "is_paid": False,
        "winget_id": "BlenderFoundation.Blender",
        "free_alt_name": "Blender",
        "free_alt_winget": "BlenderFoundation.Blender",
        "web_alt_name": "",
        "web_alt_url": "",
    },
    "vlc": {
        "display": "VLC Media Player",
        "role_ar": "تشغيل الفيديو والصوتيات",
        "is_paid": False,
        "winget_id": "VideoLAN.VLC",
        "free_alt_name": "VLC Media Player",
        "free_alt_winget": "VideoLAN.VLC",
        "web_alt_name": "",
        "web_alt_url": "",
    },
    "vscode": {
        "display": "Visual Studio Code",
        "role_ar": "كتابة الأكواد والبرمجة",
        "is_paid": False,
        "winget_id": "Microsoft.VisualStudioCode",
        "free_alt_name": "VS Code",
        "free_alt_winget": "Microsoft.VisualStudioCode",
        "web_alt_name": "VS Code Web",
        "web_alt_url": "https://vscode.dev",
    },
    "chrome": {
        "display": "Google Chrome",
        "role_ar": "تصفح الويب والبحث",
        "is_paid": False,
        "winget_id": "Google.Chrome",
        "free_alt_name": "Microsoft Edge",
        "free_alt_winget": "",
        "web_alt_name": "",
        "web_alt_url": "",
    },
}

_APP_NAME_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("powerpoint", ("powerpoint", "باوربوينت", "بوربوينت", "برزنتيشن", "عرض تقديمي", "سلايدات", "شرائح")),
    ("photoshop", ("photoshop", "فوتوشوب", "الفوتوشوب")),
    ("illustrator", ("illustrator", "اليستريتور", "إليستريتور")),
    ("premiere", ("premiere", "بريمير", "مونتاج", "فيديو")),
    ("canva", ("canva", "كانفا")),
    ("figma", ("figma", "فيجما")),
    ("word", ("word", "وورد", "ورد")),
    ("excel", ("excel", "اكسيل", "اكسل", "جدول حسابات", "ميزانيه")),
    ("libreoffice", ("libreoffice", "ليبر اوفيس")),
    ("gimp", ("gimp", "جيمب")),
    ("blender", ("blender", "بلندر")),
    ("vlc", ("vlc", "في ال سي")),
    ("vscode", ("vscode", "vs code", "في اس كود", "فيس كود")),
)


@dataclass
class PendingClarification:
    id: str
    original_goal: str
    kind: str  # missing_format | missing_app_paid | missing_app_free | web_design_approval | ambiguous_goal
    question: str
    app_key: str = ""
    options: list[dict[str, str]] = field(default_factory=list)
    session_id: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "original_goal": self.original_goal,
            "kind": self.kind,
            "question": self.question,
            "app_key": self.app_key,
            "options": list(self.options),
            "session_id": self.session_id,
        }


def infer_implied_app(goal: str) -> str | None:
    """Infers the desktop/creative app required for a goal even if not named verbatim."""
    norm = _norm(goal)
    if not norm:
        return None
    for app_key, terms in _APP_NAME_HINTS:
        if any(_norm(t) in norm for t in terms):
            return app_key
    if any(k in norm for k in ("صمم", "تصميم", "بوستر", "اعلان", "لوجو", "شعار", "كفر", "ثامبنيل")):
        return "photoshop"
    return None


def inspect_app_readiness(
    app_key_or_name: str,
    find_installed_fn: Callable[[str], str | None],
) -> dict[str, Any]:
    """Checks if an app is installed locally alongside paid/free metadata and winget/web alternatives."""
    raw = (app_key_or_name or "").strip()
    key = raw.lower()
    prof = APP_PROFILES.get(key)
    if prof is None:
        inferred = infer_implied_app(raw)
        if inferred and inferred in APP_PROFILES:
            key = inferred
            prof = APP_PROFILES[key]

    exe_path = find_installed_fn(key) if prof else None
    if not exe_path and raw:
        try:
            q_norm = _norm(raw)
            for item in discover_installed_apps(False):
                nm_norm = _norm(str(item.get("name") or ""))
                if q_norm and (q_norm in nm_norm or nm_norm in q_norm):
                    exe_path = str(item.get("target") or item.get("name"))
                    break
        except Exception:
            pass

    if prof:
        return {
            "canonical_key": key,
            "display": prof["display"],
            "role_ar": prof["role_ar"],
            "installed": bool(exe_path),
            "exe_path": exe_path,
            "is_paid": bool(prof["is_paid"]),
            "winget_id": str(prof["winget_id"]),
            "free_alt_name": str(prof["free_alt_name"]),
            "free_alt_winget": str(prof["free_alt_winget"]),
            "web_alt_name": str(prof["web_alt_name"]),
            "web_alt_url": str(prof["web_alt_url"]),
        }

    return {
        "canonical_key": key,
        "display": raw,
        "role_ar": f"تشغيل {raw}",
        "installed": bool(exe_path),
        "exe_path": exe_path,
        "is_paid": False,
        "winget_id": raw,
        "free_alt_name": "",
        "free_alt_winget": "",
        "web_alt_name": "",
        "web_alt_url": "",
    }


def _extract_research_topic(goal: str) -> str:
    clean = re.sub(
        r"(?:يا سوني|سوني|ممكن|تقدري|اعمل|اعملي|اعمليلي|اعمللي|ابحث|ابحثي|دور|دوري|هات|هاتلي|لينا|لي|بحث عميق|بحث شامل|بحث كامل|بحث|دراسه|عن|علي|في|النت|جوجل|كروم|مواقع)\s*",
        " ",
        goal,
        flags=re.I,
    )
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean or goal.strip()


def _has_explicit_output_choice(goal: str) -> bool:
    norm = _norm(goal)
    low = (goal or "").lower()
    return any(
        k in norm
        for k in (
            "وورد",
            "word",
            "docx",
            "pdf",
            "بي دي اف",
            "باوربوينت",
            "بوربوينت",
            "powerpoint",
            "pptx",
            "برزنتيشن",
            "عرض تقديمي",
            "اكسيل",
            "اكسل",
            "excel",
            "xlsx",
            "markdown",
            "html",
            "ملف",
            "مستند",
            "تقرير",
            "مقال",
            "دراسه",
            "صفحه",
            "صفحات",
            "ورقه",
            "ورقات",
            "pages",
            "في الشات",
            "تلخيص هنا",
            "ملخص هنا",
            "في كروم",
            "جوجل كروم",
            "تلت مصادر",
            "ثلاث مصادر",
            "كذا موقع",
            "مواقع كتير",
            "مواقع مختلفه",
            "save to",
            "save as",
            "احفظ",
            "[out_format:",
        )
    ) or any(ext in low for ext in (".docx", ".pdf", ".pptx", ".xlsx", ".md", ".txt"))


_PATH_RE = re.compile(r'(?:[A-Za-z]:\\[^\r\n"\'،,;<>|*?]+|(?:\./|\.\./)[^\s"\'،,;<>|*?]+)')
_URL_RE = re.compile(r"https?://[^\s\"'،,;)\]]+", flags=re.I)
_QUOTED_RE = re.compile(r'"([^"]+)"|\'([^\']+)\'|«([^»]+)»')
_TRAILING_CLAUSE_STOP_RE = re.compile(
    r"\s+(?:ثم|وبعدين|وبعدها|و|and|then|verify|check|with|using|to|from|wat|واتاكد|وتاكد|وتحقق|واحفظ|واكتب|وشغل|وعدل)\b[\s\S]*$",
    flags=re.I,
)


def extract_paths(text: str) -> list[str]:
    """Extracts filesystem paths (including Windows paths containing spaces like 'Mohamed Adel') cleanly."""
    raw = (text or "").strip()
    if not raw:
        return []
    found: list[str] = []
    seen: set[str] = set()

    def _add(cand: str) -> None:
        c = cand.strip().strip("\"'«».,;")
        if c and c not in seen:
            seen.add(c)
            found.append(c)

    # 1) Quoted paths first
    for m in _QUOTED_RE.finditer(raw):
        lit = next((g for g in m.groups() if g), "")
        if re.match(r"^(?:[A-Za-z]:\\|\./|\.\./)", lit.strip()):
            _add(lit)

    # 2) Unquoted Windows paths (may include spaces up to file extension or clause connector)
    for m in _PATH_RE.finditer(raw):
        cand = m.group(0).strip()
        # If there is a file extension followed by space + natural words, cut right after the extension
        ext_m = re.match(r"^([A-Za-z]:\\[^\r\n\"'،,;<>|*?]*?\.[A-Za-z0-9]{1,8})(?=\s|$)", cand)
        if ext_m:
            _add(ext_m.group(1))
            continue
        # Otherwise trim trailing clause connector words
        trimmed = _TRAILING_CLAUSE_STOP_RE.sub("", cand).strip()
        _add(trimmed or cand)

    return found


def _split_clauses_preserving_literals(text: str) -> list[str]:
    """Splits a multi-step command on connectors outside quotes/URLs/paths."""
    raw = (text or "").strip()
    if not raw:
        return []
    # Protect quoted literals temporarily
    placeholders: dict[str, str] = {}

    def _stash(m: re.Match[str]) -> str:
        tok = f"__Q{len(placeholders)}__"
        placeholders[tok] = m.group(0)
        return tok

    masked = _QUOTED_RE.sub(_stash, raw)
    parts = re.split(
        r"\s*(?:->|;|،\s*(?:ثم|وبعدين|وبعدها)\s+|\s+ثم\s+|\s+وبعدين\s+|\s+وبعدها\s+|,\s*then\s+|\s+and\s+then\s+|\s+then\s+|\s+after\s+that\s+|\n+)\s*",
        masked,
        flags=re.I,
    )
    clauses: list[str] = []
    for p in parts:
        restored = p.strip()
        for tok, orig in placeholders.items():
            restored = restored.replace(tok, orig)
        if restored:
            clauses.append(restored)
    return clauses


def parse_phonetic_hotkey_command(goal: str) -> list[str] | None:
    """Parses spoken/phonetic Arabic or English keyboard hotkey commands into pyautogui key sequences."""
    raw = (goal or "").strip()
    if not raw:
        return None
    norm = _norm(raw)
    # Must look like a short key-press intent (avoid hijacking long essays)
    if len(norm) > 95:
        return None

    direct_phrases: tuple[tuple[tuple[str, ...], list[str]], ...] = (
        (("كنترول بيدج داون", "كنترول بيج داون", "ctrl page down", "ctrl pagedown"), ["ctrl", "pagedown"]),
        (("كنترول بيدج اب", "كنترول بيج اب", "ctrl page up", "ctrl pageup"), ["ctrl", "pageup"]),
        (("الت تاب", "الت تيب", "alt tab"), ["alt", "tab"]),
        (("الت اف 4", "alt f4"), ["alt", "f4"]),
        (("كنترول اس", "كنترول سيف", "ctrl s"), ["ctrl", "s"]),
        (("كنترول سي", "ctrl c"), ["ctrl", "c"]),
        (("كنترول في", "ctrl v"), ["ctrl", "v"]),
        (("كنترول ايه", "ctrl a"), ["ctrl", "a"]),
        (("كنترول زد", "ctrl z"), ["ctrl", "z"]),
        (("كنترول اف", "ctrl f"), ["ctrl", "f"]),
        (("كنترول تاب", "ctrl tab"), ["ctrl", "tab"]),
        (("كنترول شيفت تي", "ctrl shift t"), ["ctrl", "shift", "t"]),
        (("ويندوز دي", "win d"), ["win", "d"]),
        (("ويندوز اي", "win e"), ["win", "e"]),
        (("بيدج داون", "بيج داون", "page down", "pagedown"), ["pagedown"]),
        (("بيدج اب", "بيج اب", "page up", "pageup"), ["pageup"]),
    )
    for cues, keys in direct_phrases:
        if any(c in norm for c in cues):
            return keys

    # Explicit press/hit single key or combo
    m_press = re.match(
        r"^(?:اضغط(?:ي)?|دوس(?:ي)?|اكبس(?:ي)?|press|hit)\s+(?:علي\s+|على\s+|زر\s+|مفتاح\s+)?(.+)$",
        norm,
    )
    body = m_press.group(1).strip() if m_press else ""
    if not body and any(tok in norm for tok in ("انتر", "اسكيب", "تاب ", "ديليت", "enter", "escape", "pagedown", "pageup")):
        if len(norm.split()) <= 4:
            body = norm
    if not body:
        return None

    token_map = {
        "كنترول": "ctrl",
        "كونترول": "ctrl",
        "ctrl": "ctrl",
        "control": "ctrl",
        "الت": "alt",
        "ألت": "alt",
        "alt": "alt",
        "شيفت": "shift",
        "شيف": "shift",
        "shift": "shift",
        "ويندوز": "win",
        "win": "win",
        "بيدج": "page",
        "بيج": "page",
        "page": "page",
        "داون": "down",
        "down": "down",
        "اب": "up",
        "up": "up",
        "انتر": "enter",
        "enter": "enter",
        "return": "enter",
        "تاب": "tab",
        "تيب": "tab",
        "tab": "tab",
        "اسكيب": "esc",
        "escape": "esc",
        "esc": "esc",
        "ديليت": "delete",
        "delete": "delete",
        "del": "delete",
        "باكسبيس": "backspace",
        "backspace": "backspace",
        "سبيس": "space",
        "مسطره": "space",
        "space": "space",
        "هوم": "home",
        "home": "home",
        "اند": "end",
        "end": "end",
    }
    words = [w for w in re.split(r"[\s+]+", body) if w and w not in {"و", "مع", "and", "plus", "زر", "مفتاح"}]
    mapped: list[str] = []
    i = 0
    while i < len(words):
        w = token_map.get(words[i], words[i])
        if w == "page" and i + 1 < len(words):
            nxt = token_map.get(words[i + 1], words[i + 1])
            if nxt in {"down", "up"}:
                mapped.append(f"page{nxt}")
                i += 2
                continue
        if w in {"ctrl", "alt", "shift", "win", "enter", "tab", "esc", "delete", "backspace", "space", "home", "end", "pagedown", "pageup", "left", "right", "up", "down"}:
            mapped.append(w)
        elif re.fullmatch(r"f(?:[1-9]|1[0-2])", w):
            mapped.append(w)
        elif re.fullmatch(r"[a-z0-9]", w):
            mapped.append(w)
        else:
            return None
        i += 1
    return mapped or None


def parse_dialog_click_command(goal: str) -> list[str] | None:
    """Parses requests to click a dialog/UI button like 'اختار Yes', 'اضغط OK', 'اختار No', 'دوس Save'."""
    raw = (goal or "").strip()
    if not raw or len(raw) > 90:
        return None
    norm = _norm(raw)
    m = re.match(
        r"^(?:اختار(?:ي)?|اختر|اضغط(?:ي)?|دوس(?:ي)?|انقر(?:ي)?|كليك|click|select|choose|press)\s+(?:علي\s+|على\s+|زر\s+|خيار\s+)?(.+)$",
        raw,
        flags=re.I,
    )
    if not m:
        return None
    btn_raw = m.group(1).strip().strip('"').strip("'").strip("«»").strip("؟?!.")
    btn_norm = _norm(btn_raw)
    synonyms: dict[str, list[str]] = {
        "yes": ["Yes", "نعم", "أيوة", "موافق", "OK"],
        "نعم": ["Yes", "نعم", "موافق"],
        "ايوه": ["Yes", "نعم", "موافق"],
        "موافق": ["OK", "Yes", "موافق", "حسناً"],
        "ok": ["OK", "حسناً", "موافق", "Yes"],
        "اوك": ["OK", "حسناً", "موافق"],
        "no": ["No", "لا", "Don't Save", "عدم الحفظ"],
        "لا": ["No", "لا", "Don't Save", "عدم الحفظ"],
        "cancel": ["Cancel", "إلغاء", "إلغاء الأمر"],
        "الغاء": ["Cancel", "إلغاء", "إلغاء الأمر"],
        "save": ["Save", "حفظ"],
        "حفظ": ["Save", "حفظ"],
        "dont save": ["Don't Save", "عدم الحفظ", "No"],
        "don't save": ["Don't Save", "عدم الحفظ", "No"],
        "عدم الحفظ": ["Don't Save", "عدم الحفظ", "No"],
        "close": ["Close", "إغلاق", "Cancel"],
        "اغلاق": ["Close", "إغلاق", "Cancel"],
        "allow": ["Allow", "سماح", "Yes"],
        "continue": ["Continue", "متابعة", "Next"],
        "next": ["Next", "التالي", "Continue"],
    }
    if btn_norm in synonyms:
        return synonyms[btn_norm]
    if 1 <= len(btn_raw) <= 32 and re.fullmatch(r"[A-Za-z0-9\u0621-\u064a\s'_-]+", btn_raw):
        # Avoid hijacking keyboard key presses like "انتر" or "اسكيب"
        if btn_norm in {"انتر", "enter", "اسكيب", "esc", "تاب", "tab", "كنترول", "ctrl", "الت", "alt", "ديليت", "delete"}:
            return None
        return [btn_raw]
    return None


def decompose_detailed_goal(goal: str) -> dict[str, Any]:
    """
    Extracts structured specifications from complex multi-clause user commands:
    clauses, explicit file/folder paths, URLs, quoted text literals, target_pages,
    output_format, coding flags, continuation metadata, and verification requirements.
    """
    raw = (goal or "").strip()
    norm = _norm(raw)
    norm_num = norm.translate(_ARABIC_INDIC_TRANS)
    low = raw.lower()

    paths = extract_paths(raw)
    urls = _URL_RE.findall(raw)
    quoted = [
        lit
        for m in _QUOTED_RE.finditer(raw)
        for lit in [next(g for g in m.groups() if g is not None)]
        if not re.match(r"^(?:[A-Za-z]:\\|\./|\.\./)", lit.strip())
    ]
    clauses = _split_clauses_preserving_literals(raw)

    # Detect page count requests up to 300 pages (e.g. "60 صفحة", "120 ورقة", "200 pages", "300 pages")
    target_pages: int | None = None
    min_pages: int | None = None
    m_min_pages = re.search(
        r"(?:على\s+الاقل|علي\s+الاقل|مش\s+اقل\s+من|لا\s+يقل\s+عن|at\s+least|min(?:imum)?)\s*(\d{1,4})\s*[-]?\s*(?:صفحه|صفحة|صفحات|ورقه|ورقة|ورقات|pages?|sheets?)",
        norm_num,
        flags=re.I,
    )
    if m_min_pages:
        min_pages = max(1, min(300, int(m_min_pages.group(1))))
        target_pages = min_pages
    m_pages = re.search(
        r"\b(\d{1,4})\s*[-]?\s*(?:صفحه|صفحة|صفحات|ورقه|ورقة|ورقات|pages?|sheets?)\b",
        norm_num,
        flags=re.I,
    )
    if m_pages:
        val_p = max(1, min(300, int(m_pages.group(1))))
        target_pages = max(target_pages or 0, val_p)
    elif target_pages is None:
        m_pages_rev = re.search(
            r"\b(?:صفحه|صفحة|صفحات|ورقه|ورقة|ورقات|pages?)\s*[:=]?\s*(\d{1,4})\b",
            norm_num,
            flags=re.I,
        )
        if m_pages_rev:
            target_pages = max(1, min(300, int(m_pages_rev.group(1))))

    # Detect continuation / extension page counts ("زود 20 صفحة", "كمل 40 صفحة كمان", "add 25 pages")
    extend_pages: int | None = None
    _ext_unit = r"(?:صفحه|صفحة|صفحات|ورقه|ورقة|ورقات|extra\s+pages?|more\s+pages?|pages?|sheets?)"
    m_ext_direct = re.search(
        rf"(?:زود(?:ي|لي)?|كمل(?:ي|لي)?|استكمل(?:ي)?|اضف|اضيفي|ضف|ضيف(?:ي|لي)?|وسع(?:ي)?|"
        rf"add|extend(?:\s+by)?|append|continue(?:\s+(?:by|for|with))?|plus|\+)\s*"
        rf"(?:عليه|عليها|على|علي|لي|لنا|بـ|ب)?\s*(\d{{1,4}})\s*[-]?\s*{_ext_unit}\b",
        norm_num,
        flags=re.I,
    )
    m_ext_more = re.search(
        rf"\b(\d{{1,4}})\s*[-]?\s*{_ext_unit}\s*(?:كمان|اضافيه|اضافي|زياده|اخرى|اكتر|extra|more|additional)\b",
        norm_num,
        flags=re.I,
    )
    m_ext_after_target = re.search(
        rf"(?:زود(?:ي|لي)?|اضف|اضيفي|ضف|ضيف(?:ي|لي)?|وسع(?:ي)?|كمل(?:ي|لي)?|استكمل(?:ي)?)\s+"
        rf"(?:عليه|عليها|علي|على|البحث|الملف|التقرير|المستند|اللي|اخر|آخر)[^\n\d]{{0,55}}?(?:\bبـ?|\s)?(\d{{1,4}})\s*[-]?\s*{_ext_unit}\b",
        norm_num,
        flags=re.I,
    )
    m_ext_en_by = re.search(
        rf"\b(?:add|extend|append|continue|resume)\b[^\n]{{0,70}}?(?:\b(?:by|with|for)|\+)\s*(\d{{1,4}})\s*[-]?\s*{_ext_unit}\b",
        norm_num,
        flags=re.I,
    )
    m_total_cap = re.search(
        rf"(?:لحد|الى|لـ|حتى|يوصل|ليصل|to|up\s+to|reach)\s*(\d{{1,4}})\s*[-]?\s*{_ext_unit}\b",
        norm_num,
        flags=re.I,
    )
    ext_match = m_ext_direct or m_ext_more or m_ext_en_by or m_ext_after_target
    if ext_match:
        cand_ext = max(1, min(300, int(ext_match.group(1))))
        if not (m_total_cap and int(m_total_cap.group(1)) == cand_ext and not m_ext_direct and not m_ext_more and not m_ext_en_by):
            extend_pages = cand_ext

    # Detect font size, image inclusion & exact sources limit
    font_size: float | None = None
    m_font = re.search(r"(?:فونت|بفونت|حجم\s+الخط|الخط|font(?:\s+size)?|size)\s*(?:يكون|يبقي|يكون\s*مقاس|مقاس|=|:)?\s*(\d{1,2})\b", norm, flags=re.I)
    if m_font:
        f_num = int(m_font.group(1))
        if 8 <= f_num <= 72:
            font_size = float(f_num)

    include_images: bool | None = None
    if any(k in norm for k in ("بدون صور", "من غير صور", "بلا صور", "no images", "without images")):
        include_images = False
    elif any(k in norm for k in ("بالصور", "مع صور", "بصور", "شامل صور", "include images", "with images")):
        include_images = True

    exact_sources_limit: int | None = None
    target_sources: int | None = None
    m_src = re.search(r"\b(\d{1,2})\s*(?:مصادر|مصدر|مواقع|موقع|sources?)\b", norm, flags=re.I)
    if m_src:
        sc = max(1, min(50, int(m_src.group(1))))
        target_sources = sc
        if any(k in norm for k in ("فقط", "بس", "بالضبط", "بالظبط", "exactly", "only")):
            exact_sources_limit = sc

    phonetic_hotkey = parse_phonetic_hotkey_command(raw)
    dialog_click = None if phonetic_hotkey else parse_dialog_click_command(raw)

    is_active_doc_type = any(
        k in norm
        for k in (
            "الصفحه الفاضيه دي",
            "الصفحة الفاضية دي",
            "في الصفحه الفاضيه",
            "في الصفحه المفتوحه",
            "في المستند المفتوح",
            "اكتب في الصفحه",
            "اكتبي في الصفحه",
            "اكتب هنا",
            "type in active",
            "write in active",
            "type into blank",
        )
    )
    is_video_gen = bool(
        (
            re.search(
                r"(?:اعمل(?:ي|لي|يلي)?|صمم(?:ي|لي|يلي)?|انشئ(?:ي|لي)?|ولد(?:ي|لي)?|عايز(?:ه|ة)?|هات(?:ي)?|سوي|generate|create|make)\s+(?:لي\s+)?(?:فيديو|مقطع\s+فيديو|video)\b",
                norm,
                flags=re.I,
            )
            or any(k in norm for k in ("فيديو عن", "فيديو ل", "مقطع فيديو", "video about", "video of"))
        )
        and "يوتيوب" not in norm
        and "youtube" not in norm
    )
    is_image_gen = bool(
        (
            re.search(
                r"(?:اعمل(?:ي|لي|يلي)?|ارسم(?:ي|لي|يلي)?|صمم(?:ي|لي|يلي)?|ولد(?:ي|لي)?|عايز(?:ه|ة)?|هات(?:ي)?|صور(?:لي|يلي)?|generate|create|make|draw)\s+(?:لي\s+)?(?:صوره|صورة|رسمه|رسمة|image|artwork|picture)\b",
                norm,
                flags=re.I,
            )
            or any(
                k in norm
                for k in (
                    "اعمليلي صوره",
                    "اعملي لي صوره",
                    "اعمل لي صوره",
                    "عايز صوره",
                    "عايزة صوره",
                    "عايزه صوره",
                    "هات صوره",
                    "ارسميلي",
                    "صورلي",
                    "صوره عن",
                    "صورة عن",
                    "صوره ل",
                    "generate image",
                    "create image",
                    "make an image",
                )
            )
        )
        and "فوتوشوب" not in norm
        and "photoshop" not in norm
    )
    is_open_last_artifact = any(
        k in norm
        for k in (
            "افتحي الملف",
            "افتح الملف",
            "وريني الملف",
            "افتحي اخر ملف",
            "افتح اخر ملف",
            "وريني اخر ملف",
            "شغلي الفيديو اللي",
            "افتحي الصوره اللي",
            "open the file",
            "show me the file",
            "open last file",
        )
    ) and not paths

    out_fmt = ""
    if "[OUT_FORMAT:word]" in raw or any(k in norm for k in ("وورد", "word", "docx")):
        out_fmt = "docx"
    elif "[OUT_FORMAT:pdf]" in raw or "pdf" in low or "بي دي اف" in norm:
        out_fmt = "pdf"
    elif "[OUT_FORMAT:ppt]" in raw or any(k in norm for k in ("باوربوينت", "بوربوينت", "powerpoint", "pptx")):
        out_fmt = "pptx"
    elif any(k in norm for k in ("اكسيل", "اكسل", "excel", "xlsx")):
        out_fmt = "xlsx"
    elif "markdown" in low or ".md" in low:
        out_fmt = "md"

    requires_verification = any(
        k in norm
        for k in (
            "اتاكد",
            "تاكد",
            "تحقق",
            "فحص النتيجه",
            "اتاكدي",
            "تاكدي",
            "تحققي",
            "verify",
            "validate",
            "make sure",
            "confirm it",
            "check that",
        )
    )

    is_coding = any(
        k in norm
        for k in (
            "pytest",
            "py_compile",
            "vitest",
            "tsc",
            "refactor",
            "codebase",
            "debug",
            "patch",
            "عدل الكود",
            "عدلي الكود",
            "صلح الكود",
            "صلحي الكود",
            "افحص الكود",
            "افحصي الكود",
            "ابحث في الكود",
            "ابحثي في الكود",
            "شغل الاختبارات",
            "شغلي الاختبارات",
            "اختبارات",
        )
    ) or any(ext in low for ext in (".py", ".ts", ".tsx", ".js", ".jsx", ".cjs", ".json", ".css", ".html"))

    is_multi_clause = len(clauses) >= 2 or (
        sum(
            1
            for tok in (
                "افتح", "افتحي", "open ",
                "اكتب", "اكتبي", "write ", "type ",
                "احفظ", "احفظي", "save ",
                "ابحث", "ابحثي", "search ",
                "عدل", "عدلي", "edit ", "patch ",
                "شغل", "شغلي", "run ",
                "تحقق", "تاكد", "اتاكد", "verify",
                "ارسم", "ارسمي", "draw ",
            )
            if tok in norm
        )
        >= 2
    )

    has_cont_verb = bool(
        re.search(
            r"(?:كمل(?:ي)?|استكمل(?:ي)?|استكمال|زود(?:ي|لي)?|اضف|اضيفي|ضف|ضيف(?:ي|لي)?|تابع(?:ي)?|وسع(?:ي)?|"
            r"continue|extend|resume|append|add\s+(?:chapters?|sections?|pages?))",
            norm_num,
            flags=re.I,
        )
    )
    is_continuation = bool(
        (
            any(cue in norm_num for cue in _CONTINUATION_CUES)
            or extend_pages is not None
            or re.search(
                r"(?:زود(?:ي|لي)?|اضف|اضيفي|ضف|ضيف(?:ي|لي)?|كمل(?:ي)?|استكمل(?:ي)?|وسع(?:ي)?|add|extend|append|continue|resume)\s+"
                r"(?:فصل|فصول|اقسام|صفحات|chapters?|sections?|pages?)",
                norm_num,
                flags=re.I,
            )
        )
        and not (is_open_last_artifact and not has_cont_verb and extend_pages is None)
    )
    target_file_hint = _extract_target_file_hint(raw, paths, quoted, is_continuation)

    return {
        "raw": raw,
        "clauses": clauses,
        "paths": paths,
        "urls": urls,
        "quoted_texts": quoted,
        "target_pages": target_pages,
        "min_pages": min_pages,
        "font_size": font_size,
        "include_images": include_images,
        "target_sources": target_sources,
        "exact_sources_limit": exact_sources_limit,
        "output_format": out_fmt,
        "requires_verification": requires_verification,
        "is_coding": is_coding,
        "is_multi_clause": is_multi_clause,
        "phonetic_hotkey": phonetic_hotkey,
        "dialog_click": dialog_click,
        "is_active_doc_type": is_active_doc_type,
        "is_video_gen": is_video_gen,
        "is_image_gen": is_image_gen,
        "is_open_last_artifact": is_open_last_artifact,
        "is_continuation": is_continuation,
        "extend_pages": extend_pages,
        "target_file_hint": target_file_hint,
    }


async def analyze_goal_before_execution(
    goal: str,
    *,
    settings: SoonySettings,
    router: Any,
    find_installed_fn: Callable[[str], str | None],
    session_id: str = "",
) -> dict[str, Any]:
    """
    Reasons autonomously before execution:
    - Detects missing/paid apps & asks before installing or opening online design tools.
    - Detects ambiguous research/output goals & asks the user which deliverable they prefer.
    - Returns {"needs_clarification": False, "resolved_goal": goal} when clear to execute directly.
    """
    raw = (goal or "").strip()
    if not raw:
        return {"needs_clarification": False, "resolved_goal": raw}

    # Skip re-clarifying already-resolved goals or explicit simple commands
    if any(tag in raw for tag in ("[WEB_APPROVED]", "[OUT_FORMAT:", "[APP_APPROVED]", "[DIRECT_EXEC]")):
        return {"needs_clarification": False, "resolved_goal": raw}

    norm = _norm(raw)

    # 1) Explicit install / download / system repair / coding / image gen / skill learning -> proceed cleanly
    if any(k in norm for k in ("نزل ", "نزلي ", "ثبت ", "ثبتي ", "سطب ", "سطبي ", "download ", "install ")):
        return {"needs_clarification": False, "resolved_goal": raw}

    details = decompose_detailed_goal(raw)
    if (
        details["is_coding"]
        or details.get("phonetic_hotkey")
        or details.get("dialog_click")
        or details.get("is_active_doc_type")
        or details.get("is_video_gen")
        or details.get("is_image_gen")
        or details.get("is_open_last_artifact")
        or details.get("is_continuation")
    ):
        return {"needs_clarification": False, "resolved_goal": raw}
    if any(
        k in norm
        for k in (
            "اتعلمي مهاره",
            "احفظي مهاره",
            "learn skill",
            "self reflect",
            "اعملي صوره",
            "اعمليلي صوره",
            "عايز صوره",
            "عايزه صوره",
            "ارسميلي",
            "اعمل صوره",
            "ارسم صوره",
            "ارسمي صوره",
            "ارسملي صوره",
            "generate image",
            "create image",
            "بيسحب من الرام",
            "بيسحب رام",
            "شغال وبيسحب",
            "درجه الحراره",
            "حاله الطقس",
            "الطقس النهارده",
            "وطي الصوت",
            "ارفع الصوت",
            "قاعده البيانات",
            "البرامج المتثبته",
        )
    ):
        return {"needs_clarification": False, "resolved_goal": raw}

    if any(
        k in norm
        for k in (
            "صلح",
            "صلحي",
            "صلحلي",
            "عالج",
            "عالجي",
            "تشخيص",
            "مشكله",
            "مشكلة",
            "عطل",
            "بيهنج",
            "مهنج",
            "تنظيف",
            "نظف",
            "نظفي",
            "نضف",
            "نضفي",
            "سرع",
            "سرعي",
            "اعدادات",
            "ويندوز",
            "windows",
            "ريجستري",
            "باورشيل",
            "powershell",
            "troubleshoot",
            "repair",
            "diagnose",
            "fix ",
        )
    ):
        return {"needs_clarification": False, "resolved_goal": raw}

    # 2) Pre-flight check if goal implies a desktop creative/office app or named site tool
    implied_app = infer_implied_app(raw)
    explicit_web_design = any(k in norm for k in ("علي كانفا", "علي موقع", "اونلاين", "في الموقع", "canva", "photopea", "slides.new"))
    if explicit_web_design and any(k in norm for k in ("صمم", "تصميم", "برزنتيشن", "بوستر", "اعلان", "لوجو")):
        site_label = "Canva" if "canva" in norm or "كانفا" in norm else "Google Slides" if "slide" in norm or "برزنتيشن" in norm else "Photopea"
        site_url = (
            "https://www.canva.com"
            if site_label == "Canva"
            else "https://slides.new"
            if site_label == "Google Slides"
            else "https://www.photopea.com"
        )
        cid = f"clarify-{int(time.time() * 1000)}"
        return {
            "needs_clarification": True,
            "clarification": PendingClarification(
                id=cid,
                original_goal=raw,
                kind="web_design_approval",
                app_key=implied_app or site_label.lower(),
                session_id=session_id,
                question=f"هفتحلك موقع {site_label} ({site_url}) على المتصفح عشان أصمملك الفكرة أونلاين قدامك — موافق أبدأ وأفتحه دلوقتي ولا إيه رأيك؟",
                options=[
                    {
                        "id": "approve_web",
                        "label": f"أيوة موافق، افتحي {site_label} وابدأي",
                        "resolved_goal": f"{raw} عبر موقع {site_url} [WEB_APPROVED]",
                    },
                    {
                        "id": "save_local",
                        "label": "لأ، جهزيه في ملف على جهازي بدل الموقع",
                        "resolved_goal": f"{raw} واحفظه في ملف على جهازي [APP_APPROVED]",
                    },
                ],
            ),
        }

    if implied_app and implied_app not in {"word", "excel"}:
        # Check whether target app (e.g., PowerPoint, Photoshop, Illustrator, Premiere, Figma...) is installed
        info = inspect_app_readiness(implied_app, find_installed_fn)
        wants_web_fallback = not info["installed"]
        if wants_web_fallback:
            cid = f"clarify-{int(time.time() * 1000)}"
            if info["is_paid"]:
                q_txt = (
                    f"تطبيق {info['display']} اللي بيعمل {info['role_ar']} ده مدفوع ومش متثبت عندك على الجهاز دلوقتي. "
                    f"تحب نحاول ننزله، ولا ندور على بديل مجاني يتثبت ({info['free_alt_name']})، "
                    f"ولا تحب أدخل على موقع {info['web_alt_name']} ({info['web_alt_url']}) نعمله عليه أونلاين؟"
                )
            else:
                q_txt = (
                    f"أنت معندكش تطبيق {info['display']} اللي بيعمل {info['role_ar']} متثبت على الجهاز. "
                    f"تحب أنزلهولك مجاناً على الجهاز، ولا تحب نعمله على البديل ({info['web_alt_name'] or info['free_alt_name']})؟"
                )

            opts: list[dict[str, str]] = []
            if info["web_alt_url"]:
                opts.append(
                    {
                        "id": "use_web",
                        "label": f"دخول موقع {info['web_alt_name']} أونلاين",
                        "resolved_goal": f"ادخلي موقع {info['web_alt_url']} ونفذي: {raw} [WEB_APPROVED]",
                    }
                )
            if info["is_paid"] and info["free_alt_name"]:
                opts.append(
                    {
                        "id": "install_free",
                        "label": f"تنزيل بديل مجاني ({info['free_alt_name']})",
                        "resolved_goal": f"نزل {info['free_alt_winget'] or info['free_alt_name']}",
                    }
                )
            if info["winget_id"]:
                opts.append(
                    {
                        "id": "install_app",
                        "label": f"تنزيل وتثبيت {info['display']}",
                        "resolved_goal": f"نزل {info['winget_id']}",
                    }
                )
            if implied_app == "powerpoint":
                opts.append(
                    {
                        "id": "generate_file",
                        "label": "ابحثي وصممي ملف عرض (.pptx) جاهز على جهازي",
                        "resolved_goal": f"{raw} [APP_APPROVED]",
                    }
                )
            return {
                "needs_clarification": True,
                "clarification": PendingClarification(
                    id=cid,
                    original_goal=raw,
                    kind="missing_app_paid" if info["is_paid"] else "missing_app_free",
                    app_key=info["canonical_key"],
                    session_id=session_id,
                    question=q_txt,
                    options=opts,
                ),
            }

    # Check if user explicitly asks to open/work in a specific named app that is NOT installed (word/excel/custom)
    m_named = re.search(
        r"(?:افتح|افتحي|شغل|شغلي|استخدم|استخدمي|ادخل|ادخلي)\s+(?:برنامج\s+|تطبيق\s+)?([A-Za-z0-9_+.-]{3,}|[أ-ي]{3,})",
        raw,
        flags=re.I,
    )
    if implied_app in {"word", "excel"}:
        info = inspect_app_readiness(implied_app, find_installed_fn)
        if not info["installed"]:
            cid = f"clarify-{int(time.time() * 1000)}"
            q_txt = (
                f"برنامج {info['display']} مدفوع ومش متثبت عندك دلوقتي ({info['role_ar']}). "
                f"تحب ندور على بديل مجاني زي {info['free_alt_name']}، ولا نشتغل على موقع {info['web_alt_name']} ({info['web_alt_url']}) أونلاين؟"
            )
            return {
                "needs_clarification": True,
                "clarification": PendingClarification(
                    id=cid,
                    original_goal=raw,
                    kind="missing_app_paid",
                    app_key=implied_app,
                    session_id=session_id,
                    question=q_txt,
                    options=[
                        {
                            "id": "use_web",
                            "label": f"استخدام {info['web_alt_name']} أونلاين",
                            "resolved_goal": f"ادخلي موقع {info['web_alt_url']} ونفذي: {raw} [WEB_APPROVED]",
                        },
                        {
                            "id": "install_free",
                            "label": f"تنزيل البديل المجاني {info['free_alt_name']}",
                            "resolved_goal": f"نزل {info['free_alt_winget']}",
                        },
                    ],
                ),
            }
    elif m_named and not implied_app:
        candidate = m_named.group(1).strip()
        skip_words = {
            "برنامج",
            "تطبيق",
            "ملف",
            "فولدر",
            "مجلد",
            "درايف",
            "القرص",
            "موقع",
            "مواقع",
            "الرابط",
            "رابط",
            "صفحه",
            "صفحة",
            "مشروع",
            "الكود",
            "كود",
            "سكربت",
            "الاختبارات",
            "اختبارات",
            "تيرمينال",
            "terminal",
            "جهازي",
            "الجهاز",
            "الكمبيوتر",
            "الشاشه",
            "النت",
            "الشبكه",
            "الواي فاي",
            "الواي",
            "الصوت",
            "الاعدادات",
            "اعدادات",
            "الويندوز",
            "ويندوز",
            "مشكله",
            "المشكله",
            "التاسك",
            "الطابعه",
            "التحديثات",
            "الحاسبه",
            "الاله",
            "المفكره",
            "الرسام",
            "الملف",
            "وريني",
            "الفيديو",
            "الصوره",
            "المستند",
            "التقرير",
            "الشيت",
        }
        if _norm(candidate) not in skip_words:
            cand_info = inspect_app_readiness(candidate, find_installed_fn)
            if not cand_info["installed"] and _norm(candidate) not in {"كروم", "chrome", "edge", "ايدج", "جوجل", "google", "explorer", "notepad", "نوتباد", "المفكرة", "powershell", "باورشيل", "باور", "cmd", "paint", "الرسام", "mspaint", "calc", "calculator", "taskmgr", "settings", "control", "regedit"}:
                cid = f"clarify-{int(time.time() * 1000)}"
                return {
                    "needs_clarification": True,
                    "clarification": PendingClarification(
                        id=cid,
                        original_goal=raw,
                        kind="missing_app_free",
                        app_key=candidate,
                        session_id=session_id,
                        question=f"أنت معندكش تطبيق «{candidate}» متثبت على الجهاز — تحب أدور عليه وأنزلهولك، ولا تحب ندور على بديل مجاني أو موقع يقوم بنفس الوظيفة؟",
                        options=[
                            {
                                "id": "install_app",
                                "label": f"تنزيل وتثبيت {candidate}",
                                "resolved_goal": f"نزل {candidate}",
                            },
                            {
                                "id": "search_alt",
                                "label": f"ابحثي عن بديل مجاني لـ {candidate}",
                                "resolved_goal": f"اعملي بحث عميق في مواقع كتير عن أفضل بديل مجاني لبرنامج {candidate} ولخصيلي هنا [OUT_FORMAT:chat]",
                            },
                        ],
                    ),
                }

    # 3) Research requested WITHOUT deliverable format -> ask whether Word / PDF / PowerPoint / Chat summary
    is_research_request = any(
        k in norm for k in ("بحث عن", "اعملي بحث", "اعملي لي بحث", "اعمل بحث", "دور عن", "دوري عن", "دوريلي عن", "ابحثي عن", "ابحث عن")
    )
    if is_research_request and not _has_explicit_output_choice(raw):
        topic = _extract_research_topic(raw)
        cid = f"clarify-{int(time.time() * 1000)}"
        return {
            "needs_clarification": True,
            "clarification": PendingClarification(
                id=cid,
                original_goal=raw,
                kind="missing_format",
                app_key="",
                session_id=session_id,
                question=f"فهمت إنك عايزني أفتح كروم وأبحث وأقرأ المواقع عن «{topic[:55]}» وألخصهولك — تحب أعملهولك في ملف إيه بالظبط؟ (Word ولا PDF ولا PowerPoint ولا ملخص هنا؟)",
                options=[
                    {
                        "id": "word",
                        "label": "ملف Word (.docx) منسق",
                        "resolved_goal": f"اعملي بحث عميق عن {topic} واكتبيه في ملف وورد منسق [OUT_FORMAT:word]",
                    },
                    {
                        "id": "pdf",
                        "label": "ملف PDF جاهز",
                        "resolved_goal": f"اعملي بحث عميق عن {topic} واحفظيه في ملف PDF [OUT_FORMAT:pdf]",
                    },
                    {
                        "id": "ppt",
                        "label": "عرض PowerPoint (.pptx)",
                        "resolved_goal": f"اعملي بحث عميق عن {topic} وصممي بيه عرض باوربوينت [OUT_FORMAT:ppt]",
                    },
                    {
                        "id": "chat",
                        "label": "ملخص بالمصادر هنا فقط",
                        "resolved_goal": f"اعملي بحث عميق في مواقع كتير عن {topic} ولخصيلي النتيجة هنا بالمصادر [OUT_FORMAT:chat]",
                    },
                ],
            ),
        }

    # 4) Optional fast LLM ambiguity check when an open-ended action request lacks specifics (only if online API key set)
    is_open_vague = (
        any(k in norm for k in ("اعمليلي حاجه", "اعملي حاجه", "ظبطلي الجهاز", "رتبلي", "نضفلي", "اعمل خطه", "اعملي خطه"))
        and len(raw.split()) <= 7
        and getattr(settings, "gemini_api_key", "").strip()
        and router is not None
    )
    if is_open_vague:
        prompt = (
            "حلل طلب المستخدم التالي كمساعد ذكي على نظام ويندوز.\n"
            f"الطلب: {raw}\n"
            "هل الطلب واضح وكافي للتنفيذ مباشرة أم ينقصه تحديد مهم (مثل اسم مجلد/نوع ملف/تفاصيل)؟\n"
            "أعد JSON فقط بهذه الصيغة:\n"
            '{"clarity":"clear|ambiguous","question_ar":"سؤال مصري قصير واضح لو غامض","options":[{"label":"خيار 1","resolved_goal":"الطلب الواضح بعد الاختيار"}]}'
        )
        try:
            rep = await router.generate(prompt, settings=settings, speed_override="fast")
            m = re.search(r"\{[\s\S]*\}", rep.text)
            if m:
                parsed = json.loads(m.group(0))
                if str(parsed.get("clarity")).lower() == "ambiguous" and parsed.get("question_ar"):
                    opts = [
                        {
                            "id": f"opt_{i}",
                            "label": str(o.get("label") or ""),
                            "resolved_goal": str(o.get("resolved_goal") or raw),
                        }
                        for i, o in enumerate((parsed.get("options") or [])[:4], start=1)
                        if isinstance(o, dict) and o.get("label")
                    ]
                    if not opts:
                        opts = [{"id": "proceed", "label": "نفّذي الأنسب قدامي", "resolved_goal": f"{raw} [DIRECT_EXEC]"}]
                    return {
                        "needs_clarification": True,
                        "clarification": PendingClarification(
                            id=f"clarify-{int(time.time() * 1000)}",
                            original_goal=raw,
                            kind="ambiguous_goal",
                            session_id=session_id,
                            question=str(parsed["question_ar"]).strip(),
                            options=opts,
                        ),
                    }
        except Exception:
            pass

    return {"needs_clarification": False, "resolved_goal": raw}


def resolve_clarification_reply(
    pending: PendingClarification,
    user_reply: str,
) -> dict[str, Any]:
    """
    Resolves user answer to a PendingClarification cleanly.
    Returns {"action": "cancel" | "execute", "resolved_goal": str, "reply_text": str}
    """
    raw = (user_reply or "").strip()
    norm = _norm(raw)
    if not norm:
        return {"action": "cancel", "resolved_goal": "", "reply_text": "تم إلغاء الطلب."}

    # Check explicit cancellation / decline without offering replacement
    if any(norm == c or norm.startswith(c + " ") for c in ("لأ خلاص", "لا خلاص", "بلاش", "الغي", "مش عايز", "كنسل", "cancel", "no")):
        if not any(k in norm for k in ("بديل", "موقع", "مجاني", "وورد", "pdf", "نزل")):
            return {"action": "cancel", "resolved_goal": "", "reply_text": "حاضر، وقّفت الطلب ده ومش هفتح حاجة."}

    opts = pending.options or []

    # 1) Exact id or label click from UI
    for opt in opts:
        if raw == opt.get("id") or _norm(raw) == _norm(opt.get("label", "")):
            return {"action": "execute", "resolved_goal": opt["resolved_goal"], "chosen_label": opt["label"]}

    # 2) Numeric selection ("1", "الأول", "تاني", ...)
    num_map = {"1": 0, "اول": 0, "الاول": 0, "الاولى": 0, "2": 1, "تاني": 1, "التاني": 1, "الثاني": 1, "3": 2, "تالت": 2, "التالت": 2, "الثالث": 2, "4": 3, "رابع": 3, "الرابع": 3}
    for tok, idx in num_map.items():
        if tok in norm and idx < len(opts):
            return {"action": "execute", "resolved_goal": opts[idx]["resolved_goal"], "chosen_label": opts[idx]["label"]}

    # 3) Natural Arabic preference matching
    keyword_matches: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
        (("وورد", "word", "docx"), ("word", "وورد")),
        (("pdf", "بي دي اف"), ("pdf",)),
        (("بوربوينت", "باوربوينت", "powerpoint", "pptx", "برزنتيشن"), ("ppt", "powerpoint", "generate_file")),
        (("شات", "ملخص", "هنا فقط"), ("chat",)),
        (("مجاني", "بديل", "libreoffice", "gimp", "inkscape"), ("install_free", "search_alt")),
        (("موقع", "اونلاين", "كانفا", "canva", "photopea", "slides", "جوجل"), ("use_web", "approve_web")),
        (("نزل", "ثبت", "سطب", "تطبيق"), ("install_app", "install_free")),
    ]
    for user_kws, opt_ids in keyword_matches:
        if any(k in norm for k in user_kws):
            for opt in opts:
                if opt.get("id") in opt_ids or any(k in _norm(opt.get("label", "")) for k in user_kws):
                    return {"action": "execute", "resolved_goal": opt["resolved_goal"], "chosen_label": opt["label"]}

    # 4) General approval ("موافق", "أيوة", "ماشي", "تمام", "اشتغلي", "يلا") -> default option 0
    if any(k in norm for k in ("موافق", "ايوه", "ايوة", "ماشي", "تمام", "يلا", "اشتغل", "ابدأ", "ابدا", "نفذ", "yes", "ok")):
        if opts:
            return {"action": "execute", "resolved_goal": opts[0]["resolved_goal"], "chosen_label": opts[0]["label"]}

    # 5) If user clearly changed the topic / asked an unrelated question, release clarification cleanly instead of hijacking chat
    is_new_topic = (
        "؟" in raw
        or "?" in raw
        or any(
            k in norm
            for k in (
                "اصلك",
                "مين عمل",
                "التيم ليدر",
                "قدمي نفسك",
                "عرفي نفسك",
                "عامله ايه",
                "ازيك",
                "اقفلي يا سوني",
                "اقفل يا سوني",
            )
        )
        or norm.startswith(("انتي ", "انت ", "مين ", "ايه ", "ليه ", "ازاي ", "امتى ", "what ", "who ", "how ", "why ", "tell me ", "explain "))
    )
    if is_new_topic:
        return {"action": "none", "resolved_goal": "", "reply_text": ""}

    # 6) Free-form clarification detail from user -> merge directly with original goal
    merged = f"{pending.original_goal} — {raw} [DIRECT_EXEC]"
    return {"action": "execute", "resolved_goal": merged, "chosen_label": raw}
