from __future__ import annotations

import asyncio
import gc
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable

import urllib.parse

from agent.chrome_cdp import (
    _glide_os_mouse_sync,
    chrome_human_research_journey,
    chrome_visible_google_search,
)
from agent.creative import (
    continue_existing_document,
    design_on_photoshop,
    design_powerpoint_deck,
    format_document_studio,
    generate_image_file,
    generate_video_file,
    type_into_active_document,
    write_researched_excel_workbook,
    write_word_document,
)
from agent.deep_research import run_deep_research
from agent.downloader import download_file_from_url, install_winget_package
from agent.launcher import open_anything_on_device
from agent.reasoning import (
    PendingClarification,
    analyze_goal_before_execution,
    decompose_detailed_goal,
    extract_paths,
    inspect_app_readiness,
    parse_dialog_click_command,
    parse_phonetic_hotkey_command,
    resolve_clarification_reply,
)
from agent.safety import SafetyGate, is_path_allowed, requires_confirmation
from agent.skills import SkillRegistry
from agent.troubleshooter import troubleshoot_and_fix
from agent.web_search import analyze_and_craft_search_query, web_search_and_fact_check
from config import SoonySettings, get_data_dir, get_outputs_dir
from logging_hub import EventHub, trim_process_working_set
from powershell import open_powershell_visible, run_powershell_capture
from router.llm_router import LLMRouter, _LANG_LABELS, resolve_reply_language
from storage.db import SoonyDB
from vision.camera import capture_webcam_frame
from vision.capture import capture_active_screen, list_visible_windows
from vision.privacy import check_screen_privacy
from vision.ui_auto import (
    click_control,
    find_control_center,
    focus_window,
    get_active_monitor_bounds,
    get_ui_context_summary,
)
from workspace.memory_engine import (
    arun_learned_skill,
    build_learning_context_for_prompt,
    learn_from_execution,
    match_learned_skill,
)

APP_CATALOG: dict[str, dict[str, Any]] = {
    "word": {
        "display": "Microsoft Word",
        "paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        ],
        "winget_id": "Microsoft.Office",
        "web_fallback_name": "Google Docs",
        "web_fallback_url": "https://docs.new",
    },
    "excel": {
        "display": "Microsoft Excel",
        "paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\EXCEL.EXE",
        ],
        "winget_id": "Microsoft.Office",
        "web_fallback_name": "Google Sheets",
        "web_fallback_url": "https://sheets.new",
    },
    "powerpoint": {
        "display": "Microsoft PowerPoint",
        "paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE",
        ],
        "winget_id": "Microsoft.Office",
        "web_fallback_name": "Google Slides",
        "web_fallback_url": "https://slides.new",
    },
    "chrome": {
        "display": "Google Chrome",
        "paths": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
        ],
        "winget_id": "Google.Chrome",
        "web_fallback_name": "Microsoft Edge",
        "web_fallback_url": "",
    },
    "edge": {
        "display": "Microsoft Edge",
        "paths": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ],
        "winget_id": "Microsoft.Edge",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "notepad": {
        "display": "Notepad",
        "paths": [r"C:\Windows\System32\notepad.exe"],
        "winget_id": "",
        "web_fallback_name": "Google Docs",
        "web_fallback_url": "https://docs.new",
    },
    "libreoffice": {
        "display": "LibreOffice",
        "paths": [r"C:\Program Files\LibreOffice\program\soffice.exe"],
        "winget_id": "TheDocumentFoundation.LibreOffice",
        "web_fallback_name": "Google Docs / Sheets",
        "web_fallback_url": "https://sheets.new",
    },
    "powershell": {
        "display": "Windows PowerShell",
        "paths": [
            r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
            r"C:\Program Files\PowerShell\7\pwsh.exe",
        ],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "cmd": {
        "display": "Command Prompt",
        "paths": [r"C:\Windows\System32\cmd.exe"],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "explorer": {
        "display": "File Explorer",
        "paths": [r"C:\Windows\explorer.exe"],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "photoshop": {
        "display": "Adobe Photoshop",
        "paths": [
            r"C:\Program Files\Adobe\Adobe Photoshop 2025\Photoshop.exe",
            r"C:\Program Files\Adobe\Adobe Photoshop 2024\Photoshop.exe",
            r"E:\app for work\Adobe Photoshop 2025\Photoshop.exe",
        ],
        "winget_id": "",
        "web_fallback_name": "Photopea",
        "web_fallback_url": "https://www.photopea.com",
    },
    "illustrator": {
        "display": "Adobe Illustrator",
        "paths": [
            r"C:\Program Files\Adobe\Adobe Illustrator 2025\Support Files\Contents\Windows\Illustrator.exe",
            r"E:\app for work\Adobe Illustrator 2025\Support Files\Contents\Windows\Illustrator.exe",
        ],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "paint": {
        "display": "Microsoft Paint",
        "paths": [r"C:\Windows\System32\mspaint.exe"],
        "winget_id": "",
        "web_fallback_name": "JS Paint",
        "web_fallback_url": "https://jspaint.app",
    },
    "vscode": {
        "display": "Visual Studio Code",
        "paths": [
            r"E:\app for work\Microsoft VS Code\Code.exe",
            str(Path.home() / r"AppData\Local\Programs\Microsoft VS Code\Code.exe"),
            r"C:\Program Files\Microsoft VS Code\Code.exe",
        ],
        "winget_id": "Microsoft.VisualStudioCode",
        "web_fallback_name": "vscode.dev",
        "web_fallback_url": "https://vscode.dev",
    },
    "cursor": {
        "display": "Cursor",
        "paths": [
            r"E:\app for work\cursor\Cursor.exe",
            str(Path.home() / r"AppData\Local\Programs\cursor\Cursor.exe"),
        ],
        "winget_id": "Anysphere.Cursor",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "antigravity": {
        "display": "Antigravity",
        "paths": [
            str(Path.home() / r"AppData\Local\Programs\AYO\Antigravity.exe"),
            str(Path.home() / r"AppData\Local\Programs\Antigravity\Antigravity.exe"),
        ],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "indesign": {
        "display": "Adobe InDesign 2025",
        "paths": [r"E:\app for work\Adobe InDesign 2025\InDesign.exe"],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "premiere": {
        "display": "Adobe Premiere Pro 2025",
        "paths": [r"E:\app for work\Adobe Premiere Pro 2025\Adobe Premiere Pro.exe"],
        "winget_id": "",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "obs": {
        "display": "OBS Studio",
        "paths": [
            r"E:\app for work\obs-studio\bin\64bit\obs64.exe",
            r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
        ],
        "winget_id": "OBSProject.OBSStudio",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
    "winrar": {
        "display": "WinRAR",
        "paths": [
            r"E:\app for work\winrar\WinRAR.exe",
            r"C:\Program Files\WinRAR\WinRAR.exe",
        ],
        "winget_id": "RARLab.WinRAR",
        "web_fallback_name": "",
        "web_fallback_url": "",
    },
}


APP_EXE_NAMES: dict[str, str] = {
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "notepad": "notepad.exe",
    "libreoffice": "soffice.exe",
    "powershell": "powershell.exe",
    "cmd": "cmd.exe",
    "explorer": "explorer.exe",
    "photoshop": "Photoshop.exe",
    "illustrator": "Illustrator.exe",
    "indesign": "InDesign.exe",
    "premiere": "Adobe Premiere Pro.exe",
    "paint": "mspaint.exe",
    "vscode": "Code.exe",
    "cursor": "Cursor.exe",
    "antigravity": "Antigravity.exe",
    "obs": "obs64.exe",
    "winrar": "WinRAR.exe",
}

_APP_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("excel", ("excel", "اكسيل", "إكسيل", "اكسل", "جوجل شيت", "sheets")),
    ("word", ("word", "وورد", "ورد")),
    ("powerpoint", ("powerpoint", "باوربوينت", "بوربوينت")),
    ("photoshop", ("photoshop", "فوتوشوب", "الفوتوشوب")),
    ("illustrator", ("illustrator", "اليستريتور", "إليستريتور")),
    ("indesign", ("indesign", "انديزاين", "ان ديزاين")),
    ("premiere", ("premiere", "بريمير")),
    ("paint", ("mspaint", "paint", "الرسام")),
    ("vscode", ("vscode", "vs code", "في اس كود", "فيس كود")),
    ("cursor", ("cursor", "كيرسور", "كورسور")),
    ("antigravity", ("antigravity", "انتجراف", "انتجرافيتي")),
    ("obs", ("obs", "اوبس", "او بي اس")),
    ("winrar", ("winrar", "وينرار", "وين رار")),
    ("powershell", ("powershell", "باورشيل", "باور شيل", "بور شيل")),
    ("cmd", ("cmd", "command prompt", "terminal", "invite de commandes", "موجه الاوامر", "الطرفية")),
    ("explorer", ("explorer", "file explorer", "explorateur de fichiers", "explorador de archivos", "dosya gezgini", "مستكشف الملفات", "الملفات")),
    ("chrome", ("chrome", "كروم", "كورم", "جوجل كروم")),
    ("edge", ("edge", "إيدج", "ايدج")),
    ("notepad", ("notepad", "bloc-notes", "bloc notes", "bloc de notas", "not defteri", "نوتباد", "المفكرة")),
    ("libreoffice", ("libreoffice", "ليبر أوفيس", "ليبر اوفيس")),
)

_CONTENT_WORK_KEYWORDS = (
    "اكتب",
    "تكتب",
    "اكتبي",
    "تكتبي",
    "اكتبلي",
    "جدول",
    "صمم",
    "تصمم",
    "صممي",
    "تصميم",
    "بوستر",
    "اعلان",
    "إعلان",
    "لوجو",
    "شعار",
    "سلايد",
    "شرائح",
    "عرض تقديمي",
    "برزنتيشن",
    "ارسم",
    "ارسمي",
    "أنشئ",
    "انشئ",
    "اعمل ",
    "اعملي ",
    "نظم",
    "رتب",
    "انقل",
    "انسخ",
    "احذف",
    "امسح",
    "حرك",
    "اضغط",
    "دوس",
    "اسحب",
    "عدل",
    "غيّر",
    "غير ",
    "اضبط",
    "ظبط",
    "ابعت",
    "ارسل",
    "احفظ",
    "سجل",
    "ابحث",
    "ابحثي",
    "بحث",
    "دور",
    "دوري",
    "تدور",
    "تدوري",
    "اقرا",
    "اقري",
    "هات",
    "شوف ",
    "شوفي ",
    "مستند عن",
    "تقرير",
    "ملخص",
    "صفحه",
    "صفحة",
    "صفحات",
    "دراسه",
    "دراسة",
    "مقال",
    "مصادر",
    "مصدر",
    "بحث عميق",
    "بحث كامل",
    "بحث شامل",
    "مواقع",
    "فونت",
    "نسق",
    "نسقي",
    "تنسيق",
    "شياكه",
    "شكلها حلو",
    "منسق",
    "write ",
    "type ",
    "draft ",
    "design ",
    "create ",
    "draw ",
    "click ",
    "drag ",
    "search ",
    "find ",
    "table",
    "spreadsheet",
    "presentation",
    "slides",
    "écris",
    "ecris",
    "rédige",
    "redige",
    "cherche",
    "escribe",
    "busca",
    "schreibe",
    "suche",
    "rapport",
    "informe",
    "bericht",
)


_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")


def _normalize_ar(text: str) -> str:
    clean = _ARABIC_DIACRITICS_RE.sub("", text.strip().lower())
    return clean.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")


_INTL_TARGET_ALIASES: dict[str, str] = {
    "calculadora": "calculator",
    "calculatrice": "calculator",
    "taschenrechner": "calculator",
    "rechner": "calculator",
    "calcolatrice": "calculator",
    "hesap makinesi": "calculator",
    "hesap makinesini": "calculator",
    "калькулятор": "calculator",
    "bloc-notes": "notepad",
    "bloc notes": "notepad",
    "bloc de notas": "notepad",
    "not defteri": "notepad",
    "not defterini": "notepad",
    "blocco note": "notepad",
    "блокнот": "notepad",
    "paramètres": "settings",
    "parametres": "settings",
    "réglages": "settings",
    "reglages": "settings",
    "configuración": "settings",
    "configuracion": "settings",
    "ajustes": "settings",
    "einstellungen": "settings",
    "impostazioni": "settings",
    "ayarlar": "settings",
    "configurações": "settings",
    "настройки": "settings",
    "explorateur": "explorer",
    "explorateur de fichiers": "explorer",
    "explorador": "explorer",
    "explorador de archivos": "explorer",
    "datei-explorer": "explorer",
    "dosya gezgini": "explorer",
    "caméra": "camera",
    "cámara": "camera",
    "kamera": "camera",
    "téléchargements": "downloads",
    "telechargements": "downloads",
    "descargas": "downloads",
    "bureau": "desktop",
    "escritorio": "desktop",
    "schreibtisch": "desktop",
    "masaüstü": "desktop",
    "masaustu": "desktop",
    "documentos": "documents",
    "dokumente": "documents",
    "belgeler": "documents",
    "gestionnaire des tâches": "taskmgr",
    "administrador de tareas": "taskmgr",
    "task-manager": "taskmgr",
    "görev yöneticisi": "taskmgr",
}

_INSTALL_OR_DL_PREFIX_RE = re.compile(
    r"^(?:يا سوني[\s،,!]+|سوني[\s،,!]+|hey\s+soony[\s,]+|soony[\s,]+)?"
    r"(?:ممكن\s+|تقدري?\s+|please\s+|can\s+you\s+|could\s+you\s+|peux-tu\s+|tu\s+peux\s+|puedes\s+|kannst\s+du\s+|bitte\s+|por\s+favor\s+)?"
    r"(?:نزل|نزلي|حمل|حملي|ثبت|ثبتي|سطب|سطبي|install|download|setup|télécharge|telecharge|télécharger|telecharger|"
    r"installe|installer|descarga|descargar|instala|instalar|baja|bajar|installiere|installieren|herunterladen|"
    r"scarica|scaricare|baixa|baixar|indir|yükle|yukle|kur)\b"
    r"(?:\s+(?:لي|لينا|برنامج|تطبيق|اداة|أداة|the|a|an|app|application|program|software|package|tool|"
    r"l'application|le\s+logiciel|le\s+programme|la\s+aplicación|el\s+programa|das\s+programm|die\s+app))?\s+(.+)$",
    flags=re.I,
)

_OPEN_PREFIX_RE = re.compile(
    r"^(?:يا سوني[\s،,!]+|سوني[\s،,!]+|hey\s+soony[\s,]+|soony[\s,]+)?"
    r"(?:ممكن\s+|تقدري?\s+|تعرفي?\s+|لو سمحتي?\s+|please\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|"
    r"peux-tu\s+|tu\s+peux\s+|s'il\s+te\s+pla[îi]t\s+|s'il\s+vous\s+pla[îi]t\s+|"
    r"puedes\s+|por\s+favor\s+|kannst\s+du\s+|bitte\s+|puoi\s+|per\s+favore\s+|voc[êe]\s+pode\s+)?"
    r"(?:افتح|افتحي|شغل|شغلي|روح|روحي|افتحلي|شغليلي|open|launch|start|run|go\s+to|"
    r"ouvre|ouvrir|lance|lancer|démarre|demarre|démarrer|demarrer|"
    r"abre|abrir|inicia|iniciar|ejecuta|ejecutar|"
    r"öffne|oeffne|öffnen|oeffnen|starte|starten|"
    r"apri|aprire|avvia|avviare|aç|ac|başlat|baslat|çalıştır|calistir)\s+(.+)$",
    flags=re.I,
)

_OPEN_SUFFIX_RE = re.compile(
    r"^(?:hey\s+soony[\s,]+|soony[\s,]+)?(?:kannst\s+du\s+(?:bitte\s+)?)?(.+?)\s+"
    r"(?:öffnen|oeffnen|starten|aç|ac|başlat|baslat|çalıştır|calistir)\s*[?.!]*$",
    flags=re.I,
)


def _normalize_intl_target(target: str) -> str:
    clean = (target or "").strip().strip("؟?!.,\"'«»")
    clean = re.sub(r"^(?:l'|the\s+|a\s+|an\s+|le\s+|la\s+|les\s+|un\s+|une\s+|el\s+|los\s+|las\s+|una\s+|der\s+|die\s+|das\s+|den\s+|ein\s+|eine\s+|il\s+|lo\s+|لي\s+|لينا\s+|على\s+|في\s+|برنامج\s+|تطبيق\s+|ملف\s+|مجلد\s+|فولدر\s+|app\s+|program\s+|folder\s+|file\s+)", "", clean, flags=re.I).strip()
    clean = re.sub(r"\s+(?:please|s'il\s+te\s+pla[îi]t|s'il\s+vous\s+pla[îi]t|svp|por\s+favor|bitte|lütfen|lutfen|قدامي|دلوقتي|على الجهاز|عادي)$", "", clean, flags=re.I).strip()
    clean = re.sub(r"'(?:ı|i|u|ü|yı|yi|yu|yü)$", "", clean, flags=re.I).strip()
    mapped = _INTL_TARGET_ALIASES.get(clean.lower())
    return mapped or clean


def _term_in_text(term: str, low: str) -> bool:
    norm_t = _normalize_ar(term)
    if not norm_t:
        return False
    if re.fullmatch(r"[a-z0-9\s._-]+", norm_t):
        if norm_t == "notepad":
            return bool(re.search(r"(?<![a-z0-9_])notepad(?![a-z0-9_+])", low))
        return bool(re.search(rf"(?<![a-z0-9_]){re.escape(norm_t)}(?![a-z0-9_])", low))
    return norm_t in low


def _has_open_intent(goal: str) -> bool:
    raw = (goal or "").strip()
    low = _normalize_ar(raw)
    if _OPEN_PREFIX_RE.match(raw) or _OPEN_SUFFIX_RE.match(raw):
        return True
    if any(
        v in low
        for v in (
            "افتح", "افتحي", "تفتح", "نفتح", "شغل", "شغلي", "تشغل",
            "open ", "launch ", "start ", "ouvre ", "ouvrir ", "abre ", "abrir ",
            "öffne ", "oeffne ", "öffnen", "oeffnen", "apri ", "aprire ", " aç",
        )
    ):
        return True
    # Bare app name (e.g. "chrome" or "word") without question words
    words = [w for w in re.split(r"\s+", low) if w]
    return len(words) <= 2 and "?" not in raw and "؟" not in raw


def _has_multi_step_connectors(goal: str) -> bool:
    raw = (goal or "").strip()
    low = _normalize_ar(raw)
    if any(
        sep in low
        for sep in (
            " ثم ", " وبعدين ", " وبعدها ", " وبعد كده ", " then ", " and then ",
            " after that ", " -> ", ";", "\n", "، ثم ", "، وبعدين ",
        )
    ):
        return True
    if any(
        k in low
        for k in (
            "واكتب", "واحفظ", "واضغط", "وشغل", "وعدل", "وتحقق", "واتاكد", "وتاكد", "وارسم",
            "وابحث", "ودور", "وافتح",
            "and write", "and type", "and save", "and verify", "and check", "and run",
            "and edit", "and draw", "and search", "and open",
            "save to ", "save as ", "احفظه في", "احفظيه في", "احفظ في",
        )
    ):
        return True
    return False


def _detect_simple_app_open(goal: str) -> str | None:
    """Returns canonical app_key when goal simply asks to open/launch a catalog app without drafting content."""
    low = _normalize_ar(goal)
    if _has_multi_step_connectors(goal):
        return None
    if any(_normalize_ar(k) in low for k in _CONTENT_WORK_KEYWORDS):
        return None
    if any(
        k in low
        for k in (
            "نزل", "نزلي", "حمل", "حملي", "ثبت", "ثبتي", "سطب", "سطبي",
            "download", "install", "télécharge", "telecharge", "installe",
            "descarga", "instala", "herunterladen", "installier", "indir", "yükle", "yukle",
            "صلح", "صلحي", "عالج", "fix ", "repair", "troubleshoot", "diagnose",
            "what is ", "how does ", "how to ", "explain ", "why ",
        )
    ):
        return None
    if not _has_open_intent(goal):
        return None
    for app_key, terms in _APP_KEYWORDS:
        if any(_term_in_text(t, low) for t in terms):
            return app_key
    return None


def _detect_download_or_install_goal(goal: str) -> tuple[str, str] | None:
    """Detects direct URL download or app/package download/install goal across world languages."""
    raw = goal.strip()
    url_m = re.search(r"(https?://\S+)", raw, flags=re.I)
    low = _normalize_ar(raw)
    if url_m and any(
        k in low
        for k in (
            "نزل", "حمل", "هات", "download", "save", "fetch",
            "télécharge", "telecharge", "enregistre", "descarga", "baja", "guarda",
            "herunterladen", "lade", "scarica", "baixa", "indir", "kaydet", "скачай",
        )
    ):
        return "download_file", url_m.group(1).rstrip(".,;)]}")
    m_inst = _INSTALL_OR_DL_PREFIX_RE.match(raw)
    if m_inst:
        target = re.sub(
            r"^(?:لي|لينا|برنامج|تطبيق|اداة|أداة|the|a|an|app|application|program|software|package|tool|"
            r"l'application|le\s+logiciel|le\s+programme|la\s+aplicación|el\s+programa|das\s+programm|die\s+app)\s+",
            "",
            m_inst.group(1).strip(),
            flags=re.I,
        )
        target = re.sub(
            r"\s+(?:على الجهاز|قدامي|من النت|عادي|please|on\s+my\s+pc|for\s+me|svp|por\s+favor|bitte|lütfen)$",
            "",
            target.rstrip("?.!"),
            flags=re.I,
        ).strip()
        if target:
            return "install_app", target
    m_tr = re.match(
        r"^(?:hey\s+soony[\s,]+|soony[\s,]+)?(.+?)\s+(?:indir|yükle|yukle|kur|herunterladen|installieren)\s*[?.!]*$",
        raw,
        flags=re.I,
    )
    if m_tr:
        target = m_tr.group(1).strip()
        if target:
            return "install_app", target
    return None


def _detect_generic_open_goal(goal: str) -> str | None:
    """Matches open/launch requests in any world language for installed apps, folders, files, or sites."""
    raw = goal.strip()
    low = _normalize_ar(raw)
    if _has_multi_step_connectors(raw):
        return None
    if any(_normalize_ar(k) in low for k in _CONTENT_WORK_KEYWORDS):
        return None
    if any(
        k in low
        for k in (
            "ابحث", "بحث", "دور", "نزل", "حمل", "ثبت", "باور شيل", "powershell",
            " وشغل", " وافتح", " واكتب", " واضغط", " وحرك", " وسجل",
            "download", "install", "télécharge", "telecharge", "installe",
            "descarga", "instala", "herunterladen", "installier", "indir", "yükle", "yukle",
            " and search", " and write", " and type", " and click",
            " et cherche", " et écris", " et ecris", " y busca", " y escribe",
            " und suche", " und schreibe", " ve ara", " ve yaz",
        )
    ):
        return None
    m = _OPEN_PREFIX_RE.match(raw) or _OPEN_SUFFIX_RE.match(raw)
    if not m:
        return None
    target = _normalize_intl_target(m.group(1))
    return target or None


def _detect_troubleshoot_goal(goal: str) -> bool:
    """Detects natural requests to diagnose, repair, clean, speed up, or fix PC/Windows issues."""
    low = _normalize_ar(goal)
    if not low:
        return False
    cues = (
        "صلح",
        "صلحي",
        "صلحلي",
        "عالج",
        "عالجي",
        "تشخيص",
        "مشكله في",
        "مشكلة في",
        "عندي مشكله",
        "عندي مشكلة",
        "عطل في",
        "اي مشكله",
        "فيه مشكله",
        "بايظ",
        "مش شغال",
        "مش شغاله",
        "مش بيتصل",
        "بيهنج",
        "مهنج",
        "بطيء",
        "بطئ",
        "تقيل",
        "نظف الجهاز",
        "نظفي الجهاز",
        "نضف الجهاز",
        "نضفي الجهاز",
        "تنظيف الجهاز",
        "تنظيف الملفات المؤقته",
        "فضي مساحه",
        "فرغ مساحه",
        "سرع الجهاز",
        "سرعي الجهاز",
        "افحص الجهاز",
        "افحصي الجهاز",
        "افحص الكمبيوتر",
        "النت فصل",
        "النت قطع",
        "الصوت فاصل",
        "شريط المهام معلق",
        "troubleshoot",
        "diagnose",
        "repair windows",
        "fix windows",
        "fix network",
        "fix wifi",
        "fix internet",
        "fix audio",
        "fix sound",
        "fix my pc",
        "slow pc",
        "clean temp",
    )
    if any(k in low for k in cues):
        return True
    # Catch generic "مشكلة ... صلحها" / "فيه خطأ ... عالجه"
    has_problem_word = any(k in low for k in ("مشكله", "عطل", "ايرور", "error", "فصل", "وقع", "hang", "freeze"))
    has_pc_word = any(k in low for k in ("جهاز", "كمبيوتر", "ويندوز", "windows", "نت", "واي فاي", "صوت", "شاشه", "قرص", "رام", "نظام", "طابعه", "كارت"))
    return has_problem_word and has_pc_word


def _detect_format_goal(goal: str) -> bool:
    """Matches requests asking to format/style/adjust fonts on an existing open Word doc or .docx file."""
    low = _normalize_ar(goal)
    fmt_cues = (
        "نسق",
        "نسقي",
        "تنسيق",
        "ظبط الفونت",
        "ظبطي الفونت",
        "ضبط الفونت",
        "كبر الخط",
        "كبري الخط",
        "صغر الخط",
        "صغري الخط",
        "غير الفونت",
        "غيري الفونت",
        "غير الخط",
        "غيري الخط",
        "عدل التنسيق",
        "عدلي التنسيق",
        "رتب الملف",
        "رتبي الملف",
    )
    if not any(k in low for k in fmt_cues):
        return False
    # If user is also asking to research/draft/create a new document on a topic, build + format handles both
    creation_cues = ("ابحث", "بحث", "دور", "مصادر", "اكتب", "اعملي", "اعمل ", "انشئ", "تقرير عن", "مستند عن", "صفحه")
    return not any(k in low for k in creation_cues)


def find_installed_app(app_key: str) -> str | None:
    key = app_key.lower().strip()
    entry = APP_CATALOG.get(key)
    if not entry:
        return None
    for p in entry["paths"]:
        if os.path.exists(p):
            return p

    exe_name = APP_EXE_NAMES.get(key, "")
    if exe_name:
        if sys.platform == "win32":
            try:
                import winreg

                for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        with winreg.OpenKey(
                            hive,
                            rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
                        ) as rk:
                            val, _ = winreg.QueryValueEx(rk, "")
                            cleaned = str(val or "").strip().strip('"')
                            if cleaned and os.path.exists(cleaned):
                                return cleaned
                    except OSError:
                        continue
            except Exception:
                pass
        which_path = shutil.which(exe_name)
        if which_path and os.path.exists(which_path):
            return which_path
    try:
        from agent.app_catalog import get_app_recipe

        rec = get_app_recipe(app_key)
        if rec and rec.get("exe_path") and os.path.exists(str(rec["exe_path"])):
            return str(rec["exe_path"])
    except Exception:
        pass
    return None


def _resolve_screen_xy(x: Any, y: Any, coord_space: str = "pixel") -> tuple[int, int]:
    """Converts either 0..1000 normalized Vision coords or raw screen pixels into active monitor desktop pixels."""
    left, top, width, height = get_active_monitor_bounds()
    fx = float(x or 0)
    fy = float(y or 0)
    if coord_space == "norm1000":
        fx = max(0.0, min(1000.0, fx))
        fy = max(0.0, min(1000.0, fy))
        return left + int(round((fx / 1000.0) * max(1, width - 1))), top + int(round((fy / 1000.0) * max(1, height - 1)))
    return int(round(fx)), int(round(fy))


def _paste_unicode_sync(text: str) -> None:
    """Reliably types Arabic + English Unicode text naturally (direct Unicode keystrokes for short text, safe paste for large text)."""
    from agent.human_input import human_type_sync

    human_type_sync(text, press_enter=False)


def _type_rows_into_sheet_sync(rows: list[list[str]]) -> None:
    import pyautogui
    from agent.human_input import human_type_sync

    for row in rows:
        for c_idx, cell in enumerate(row):
            human_type_sync(str(cell), press_enter=False)
            if c_idx < len(row) - 1:
                pyautogui.press("tab")
                time.sleep(0.05)
        pyautogui.press("enter")
        time.sleep(0.06)


def _mouse_glide_and_act_sync(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    duration: float = 0.44,
) -> None:
    from agent.human_input import human_click_sync, human_move_mouse_sync

    if clicks > 0:
        human_click_sync(int(x), int(y), button=button, clicks=clicks, duration=duration)
    else:
        human_move_mouse_sync(int(x), int(y), duration=duration)


def _glide_to_focused_window_sync() -> None:
    """Visibly moves cursor onto the newly opened/focused foreground window along a natural Bezier curve."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes
        from agent.human_input import human_move_mouse_sync

        rect = wintypes.RECT()
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if hwnd and ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            cx = int((rect.left + rect.right) // 2)
            cy = int(rect.top + max(60, (rect.bottom - rect.top) * 0.36))
            if rect.right - rect.left > 120 and rect.bottom - rect.top > 120:
                human_move_mouse_sync(cx, cy, duration=0.45)
    except Exception:
        pass


def _mouse_drag_sync(x1: int, y1: int, x2: int, y2: int, *, button: str = "left", duration: float = 0.55) -> None:
    from agent.human_input import human_drag_sync

    human_drag_sync(int(x1), int(y1), int(x2), int(y2), button=button, duration=duration)


_SCAN_CODES: dict[str, int] = {
    "esc": 0x01, "escape": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06,
    "tab": 0x0F, "q": 0x10, "w": 0x11, "e": 0x12, "r": 0x13, "t": 0x14, "y": 0x15, "u": 0x16, "i": 0x17, "o": 0x18, "p": 0x19,
    "enter": 0x1C, "ctrl": 0x1D, "a": 0x1E, "s": 0x1F, "d": 0x20, "f": 0x21, "g": 0x22, "h": 0x23, "j": 0x24, "k": 0x25, "l": 0x26,
    "shift": 0x2A, "z": 0x2C, "x": 0x2D, "c": 0x2E, "v": 0x2F, "b": 0x30, "n": 0x31, "m": 0x32,
    "alt": 0x38, "space": 0x39, "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E, "f5": 0x3F,
    "up": 0xC8, "left": 0xCB, "right": 0xCD, "down": 0xD0,
}


def sendinput_key_hold_sync(key: str, duration_sec: float = 0.2) -> bool:
    """Hardware-level DirectInput ScanCode key hold/press working in games, fullscreen apps, and desktop."""
    if sys.platform != "win32":
        return False
    import ctypes

    k = (key or "").strip().lower()
    sc = _SCAN_CODES.get(k)
    if sc is None:
        try:
            import pyautogui
            pyautogui.press(k)
            return True
        except Exception:
            return False

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 28)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

    ext = 0x0001 if (sc & 0x80) else 0x0000
    sc_base = sc & 0x7F
    flags_down = 0x0008 | ext  # KEYEVENTF_SCANCODE
    flags_up = 0x0008 | 0x0002 | ext  # KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP
    extra = ctypes.c_ulong(0)

    inp_down = _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(0, sc_base, flags_down, 0, ctypes.pointer(extra))))
    inp_up = _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(0, sc_base, flags_up, 0, ctypes.pointer(extra))))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(_INPUT))
    time.sleep(max(0.04, min(4.0, float(duration_sec))))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(_INPUT))
    return True


def sendinput_mouse_rel_sync(dx: int, dy: int) -> bool:
    """Hardware-level relative mouse delta move (essential for 3D game camera/aim control)."""
    if sys.platform != "win32":
        return False
    import ctypes

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("pad", ctypes.c_byte * 28)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

    extra = ctypes.c_ulong(0)
    inp = _INPUT(0, _INPUT_UNION(mi=_MOUSEINPUT(int(dx), int(dy), 0, 0x0001, 0, ctypes.pointer(extra))))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
    return True


_CONTINUABLE_DOC_EXTS = {".docx", ".pdf", ".md", ".txt"}


def _resolve_continuable_document_sync(
    hint: str = "",
    *,
    last_output_path: str = "",
    db_conn: Any = None,
    outputs_dir: str | Path | None = None,
) -> str:
    """Finds the best existing .docx/.pdf/.md/.txt file to continue across restarts."""
    raw_hint = str(hint or "").strip().strip('"').strip("'")
    if raw_hint:
        hp = Path(raw_hint)
        if hp.exists() and hp.is_file() and hp.suffix.lower() in _CONTINUABLE_DOC_EXTS:
            return str(hp)

    hint_tokens = [
        tok
        for tok in re.split(r"[\s_\-./\\]+", _normalize_ar(raw_hint))
        if len(tok) >= 2 and tok not in {"docx", "pdf", "md", "txt", "doc", "file", "ملف", "بحث"}
    ]
    req_ext = ""
    for ext in (".docx", ".pdf", ".md", ".txt"):
        if ext in raw_hint.lower():
            req_ext = ext
            break

    def _matches_hint(candidate_text: str) -> int:
        if not hint_tokens:
            return 1
        norm_c = _normalize_ar(candidate_text)
        return sum(1 for tok in hint_tokens if tok in norm_c)

    if last_output_path:
        lp = Path(last_output_path)
        if lp.exists() and lp.is_file() and lp.suffix.lower() in _CONTINUABLE_DOC_EXTS:
            if not hint_tokens or _matches_hint(lp.stem) > 0:
                return str(lp)

    # Prefer @long-research-scale's find_latest_continuable_document when available
    try:
        import agent.deep_research as _dr_mod

        finder = getattr(_dr_mod, "find_latest_continuable_document", None)
        if callable(finder):
            sig = inspect.signature(finder).parameters
            f_kwargs: dict[str, Any] = {}
            if "outputs_dir" in sig:
                f_kwargs["outputs_dir"] = Path(outputs_dir) if outputs_dir else get_outputs_dir()
            if "db" in sig and db_conn is not None:
                f_kwargs["db"] = db_conn
            found = finder(raw_hint, **f_kwargs) if sig else finder(raw_hint)
            if found and Path(found).exists() and Path(found).is_file():
                return str(Path(found))
    except Exception:
        pass

    ext_rank = {".docx": 4, ".md": 3, ".pdf": 2, ".txt": 1}

    # Check persistent SQLite media_artifacts (survives restarts)
    close_db = False
    active_db = db_conn
    if active_db is None:
        env_dir = os.environ.get("SOONY_DATA_DIR", "").strip()
        if env_dir or not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                db_base = Path(env_dir) if env_dir else get_data_dir()
                db_file = db_base / "soony.db"
                if db_file.exists():
                    active_db = SoonyDB(db_file)
                    close_db = True
            except Exception:
                active_db = None

    candidates: list[tuple[int, int, float, Path]] = []
    if active_db is not None:
        try:
            for row in active_db.list_media_artifacts(limit=40):
                ap_str = str(row.get("path") or "").strip()
                if not ap_str:
                    continue
                ap = Path(ap_str)
                if not ap.exists() or not ap.is_file() or ap.suffix.lower() not in _CONTINUABLE_DOC_EXTS:
                    continue
                score = _matches_hint(f"{row.get('title', '')} {row.get('prompt', '')} {ap.stem}")
                if hint_tokens and score <= 0:
                    continue
                ext_score = 10 if (req_ext and ap.suffix.lower() == req_ext) else ext_rank.get(ap.suffix.lower(), 0)
                try:
                    mtime = ap.stat().st_mtime
                except Exception:
                    mtime = 0.0
                candidates.append((score, ext_score, mtime, ap))
        except Exception:
            pass
        finally:
            if close_db:
                try:
                    active_db.close()
                except Exception:
                    pass

    base = Path(outputs_dir) if outputs_dir else get_outputs_dir()
    if base.exists():
        try:
            for p in base.rglob("*"):
                if not p.is_file() or p.suffix.lower() not in _CONTINUABLE_DOC_EXTS:
                    continue
                score = _matches_hint(p.stem)
                if hint_tokens and score <= 0:
                    continue
                ext_score = 10 if (req_ext and p.suffix.lower() == req_ext) else ext_rank.get(p.suffix.lower(), 0)
                try:
                    mtime = p.stat().st_mtime
                except Exception:
                    mtime = 0.0
                candidates.append((score, ext_score, mtime, p))
        except Exception:
            pass

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[2], item[1]), reverse=True)
        return str(candidates[0][3])
    return ""


def _build_continuation_plan_steps(
    agent_obj: Any,
    goal: str,
    details: dict[str, Any],
    *,
    outputs_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Builds a non-destructive continuation plan (deep_research or word_design/continue_document)."""
    norm = _normalize_ar(goal)
    ext_pages = details.get("extend_pages")
    tgt_pages = details.get("target_pages")
    min_pages = details.get("min_pages")
    out_fmt = str(details.get("output_format") or "").strip().lower()
    hint = str(details.get("target_file_hint") or "").strip()

    if agent_obj is not None and hasattr(agent_obj, "_find_latest_continuable_document"):
        continue_from = agent_obj._find_latest_continuable_document(hint=hint, outputs_dir=outputs_dir)
    else:
        continue_from = _resolve_continuable_document_sync(hint, outputs_dir=outputs_dir)

    target_ext = Path(continue_from).suffix.lower() if continue_from else ""
    has_research_cue = any(
        k in norm
        for k in (
            "بحث",
            "ابحث",
            "مصادر",
            "مصدر",
            "مراجع",
            "مواقع",
            "اخر بحث",
            "البحث اللي فات",
            "البحث السابق",
            "تابع البحث",
            "research",
            "sources",
            "deep research",
        )
    )
    is_large_page_req = (ext_pages or 0) >= 5 or (tgt_pages or 0) >= 5
    is_explicit_doc_edit = (
        not has_research_cue
        and not is_large_page_req
        and (
            target_ext in {".txt", ".docx", ".md"}
            or out_fmt in {"docx", "md"}
            or any(k in norm for k in ("وورد", "word", "مستند", "ملف", "فقره", "فقرة", "اضف فصل", "ضف على", "append to"))
        )
    )

    if is_explicit_doc_edit:
        if target_ext == ".docx" or out_fmt == "docx" or any(k in norm for k in ("وورد", "word")):
            return [
                {
                    "action": "word_design",
                    "params": {
                        "topic": goal,
                        "existing_path": continue_from,
                        "hint": hint,
                        "append_mode": True,
                        "extend_pages": ext_pages,
                        "font_size": details.get("font_size"),
                        "visible": True,
                    },
                    "description": "استكمال مستند Word الحالي وإضافة الأقسام الجديدة دون مسح المحتوى الأصلي",
                }
            ]
        return [
            {
                "action": "continue_document",
                "params": {
                    "existing_path": continue_from,
                    "hint": hint,
                    "instruction": goal,
                    "append_mode": True,
                    "extend_pages": ext_pages,
                    "font_size": details.get("font_size"),
                    "visible": True,
                },
                "description": "استكمال الملف الحالي وإضافة المحتوى الجديد دون مسح الأصل",
            }
        ]

    dr_params: dict[str, Any] = {
        "query": goal,
        "continue_from": continue_from,
        "is_continuation": True,
        "hint": hint,
    }
    if ext_pages:
        dr_params["extend_pages"] = ext_pages
    elif tgt_pages:
        dr_params["target_pages"] = tgt_pages
    if min_pages and not ext_pages:
        dr_params["min_pages"] = min_pages
    if details.get("font_size"):
        dr_params["font_size"] = details["font_size"]
    if details.get("include_images") is not None:
        dr_params["include_images"] = details["include_images"]
    if details.get("target_sources"):
        dr_params["sources_count"] = details["target_sources"]
    if details.get("exact_sources_limit"):
        dr_params["exact_sources_limit"] = details["exact_sources_limit"]
    if out_fmt:
        dr_params["out_format"] = out_fmt

    steps: list[dict[str, Any]] = [
        {
            "action": "deep_research",
            "params": dr_params,
            "description": "استكمال البحث السابق وإضافة فصول ومصادر جديدة بدون تكرار أو مسح الأصل",
        }
    ]
    if out_fmt == "pdf" or target_ext == ".pdf":
        steps.append(
            {
                "action": "pdf_design",
                "params": {
                    "topic": goal,
                    "content": "{{LAST_RESEARCH}}",
                    "append_mode": True,
                    "existing_path": continue_from,
                    "reuse_research_file": True,
                },
                "description": "تحديث وفتح ملف PDF المستكمل أمامك",
            }
        )
    elif out_fmt == "docx" or target_ext == ".docx" or any(k in norm for k in ("وورد", "word", "مستند")):
        steps.append(
            {
                "action": "word_design",
                "params": {
                    "topic": goal,
                    "content": "{{LAST_RESEARCH}}",
                    "append_mode": True,
                    "existing_path": continue_from,
                    "reuse_research_file": True,
                    "font_size": details.get("font_size"),
                },
                "description": "تحديث وفتح مستند Word المستكمل أمامك",
            }
        )
    return steps


class ComputerUseAgent:
    """Visible desktop automation agent with Office/Browser fallback and Enter/Esc Safety Gate."""

    def __init__(
        self,
        hub: EventHub,
        router: LLMRouter,
        safety: SafetyGate,
        on_skill_used: Callable[[str], None] | None = None,
        db: SoonyDB | None = None,
    ) -> None:
        self.hub = hub
        self.router = router
        self.safety = safety
        self.skills = SkillRegistry()
        self._on_skill_used = on_skill_used
        self._db: SoonyDB | None = db
        self._cancel = asyncio.Event()
        self._running = False
        self._last_research_text: str = ""
        self._last_research_meta: dict[str, Any] = {}
        self._status_state: str = "idle"
        self._current_goal: str = ""
        self._current_step_desc: str = ""
        self._last_result_text: str = ""
        self._last_error: str = ""
        self._last_output_path: str = ""
        self._last_steps: list[str] = []
        self._last_updated_at: float = 0.0
        self.pending_clarification: PendingClarification | None = None

    def set_db(self, db: SoonyDB | None) -> None:
        self._db = db

    def _resolve_db(self) -> tuple[SoonyDB | None, bool]:
        if self._db is not None:
            return self._db, False
        env_dir = os.environ.get("SOONY_DATA_DIR", "").strip()
        if env_dir:
            try:
                return SoonyDB(Path(env_dir) / "soony.db"), True
            except Exception:
                return None, False
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                return SoonyDB(get_data_dir() / "soony.db"), True
            except Exception:
                return None, False
        return None, False

    def _get_learning_context(self, goal: str, max_chars: int = 750) -> str:
        db_conn, should_close = self._resolve_db()
        if db_conn is None:
            return ""
        try:
            return build_learning_context_for_prompt(db_conn, goal, max_chars=max_chars)
        finally:
            if should_close:
                try:
                    db_conn.close()
                except Exception:
                    pass

    def _record_media_artifact(
        self,
        kind: str,
        path: str,
        *,
        title: str = "",
        prompt: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        clean_p = str(path or "").strip()
        if not clean_p:
            return
        db_conn, should_close = self._resolve_db()
        if db_conn is None:
            return
        try:
            db_conn.upsert_media_artifact(
                kind,
                clean_p,
                title=title or Path(clean_p).name,
                prompt=prompt or self._current_goal or "",
                metadata=metadata or {},
            )
        except Exception:
            pass
        finally:
            if should_close:
                try:
                    db_conn.close()
                except Exception:
                    pass

    def _find_latest_artifact(self, kind: str = "all", outputs_dir: str | Path | None = None) -> str:
        ext_map = {
            "video": {".mp4", ".mov", ".mkv", ".avi", ".webm"},
            "image": {".png", ".jpg", ".jpeg", ".webp"},
            "docx": {".docx", ".doc"},
            "pdf": {".pdf"},
            "xlsx": {".xlsx", ".xls", ".csv"},
        }
        allowed_exts = ext_map.get(kind)
        if self._last_output_path:
            lp = Path(self._last_output_path)
            if lp.exists() and lp.is_file() and (not allowed_exts or lp.suffix.lower() in allowed_exts):
                return str(lp)
        db_conn, should_close = self._resolve_db()
        if db_conn is not None:
            try:
                for art in db_conn.list_media_artifacts(kind=kind, limit=40):
                    ap = str(art.get("path") or "").strip()
                    if ap and Path(ap).exists():
                        return ap
            except Exception:
                pass
            finally:
                if should_close:
                    try:
                        db_conn.close()
                    except Exception:
                        pass
        base = Path(outputs_dir) if outputs_dir else get_outputs_dir()
        if base.exists():
            try:
                files = [
                    p for p in base.rglob("*")
                    if p.is_file()
                    and p.suffix.lower() in {".docx", ".pdf", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".mp4", ".md", ".txt"}
                    and (not allowed_exts or p.suffix.lower() in allowed_exts)
                ]
                if files:
                    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                    return str(files[0])
            except Exception:
                pass
        return ""

    def _find_latest_continuable_document(
        self,
        hint: str = "",
        *,
        outputs_dir: str | Path | None = None,
    ) -> str:
        """Resolves the latest or hint-matched continuable research/document across session, DB, and outputs_dir."""
        db_conn, should_close = self._resolve_db()
        try:
            return _resolve_continuable_document_sync(
                hint,
                last_output_path=self._last_output_path,
                db_conn=db_conn,
                outputs_dir=outputs_dir,
            )
        finally:
            if should_close and db_conn is not None:
                try:
                    db_conn.close()
                except Exception:
                    pass

    def _record_learning(
        self,
        goal: str,
        *,
        succeeded: bool,
        outcome_summary: str = "",
        action_kind: str = "",
        steps: list[Any] | None = None,
        error: str = "",
    ) -> None:
        db_conn, should_close = self._resolve_db()
        if db_conn is None:
            return
        try:
            learn_from_execution(
                db_conn,
                goal=goal,
                succeeded=succeeded,
                outcome_summary=outcome_summary,
                action_kind=action_kind,
                steps=steps,
                error=error,
            )
        except Exception:
            pass
        finally:
            if should_close:
                try:
                    db_conn.close()
                except Exception:
                    pass

    async def analyze_for_clarification(
        self, goal: str, settings: SoonySettings, session_id: str = ""
    ) -> PendingClarification | None:
        """Reasons autonomously about a goal and returns a clarifying question when apps/format/sites need confirmation."""
        res = await analyze_goal_before_execution(
            goal,
            settings=settings,
            router=self.router,
            find_installed_fn=find_installed_app,
            session_id=session_id,
        )
        if res.get("needs_clarification") and isinstance(res.get("clarification"), PendingClarification):
            self.pending_clarification = res["clarification"]
            return self.pending_clarification
        return None

    def resolve_pending_clarification(self, reply: str) -> dict[str, Any]:
        """Resolves & clears active pending clarification from user text/voice/UI click."""
        if not self.pending_clarification:
            return {"action": "none", "resolved_goal": "", "reply_text": ""}
        pending = self.pending_clarification
        self.pending_clarification = None
        return resolve_clarification_reply(pending, reply)

    def get_status_summary(self) -> dict[str, Any]:
        """Returns real verified execution state so UI and chat never fabricate unverified completion."""
        return {
            "state": self._status_state,
            "running": self._running,
            "goal": self._current_goal,
            "current_step": self._current_step_desc,
            "result": self._last_result_text,
            "error": self._last_error,
            "output_path": self._last_output_path,
            "steps": list(self._last_steps[-5:]),
            "updated_at": self._last_updated_at,
        }

    def format_status_for_prompt(self) -> str:
        """Formats current/latest real execution outcome concisely for LLM ground-truth injection."""
        if self._status_state == "idle" and not self._current_goal:
            return ""
        state_ar = {
            "running": "شغالة الآن بالفعل",
            "succeeded": "اكتملت فعلاً",
            "failed": "فشلت / متوقفة بسبب خطأ",
            "cancelled": "اتلغت بناءً على طلب المستخدم",
        }.get(self._status_state, self._status_state)
        lines = [
            f"- الحالة الفعلية الآن: {state_ar}",
            f"- آخر مهمة: {self._current_goal[:120] or 'لا يوجد'}",
        ]
        if self._current_step_desc and self._running:
            lines.append(f"- الخطوة الحالية الجارية: {self._current_step_desc[:120]}")
        if self._last_output_path:
            lines.append(f"- مسار الملف الحقيقي الناتج: {self._last_output_path}")
        if self._last_error:
            lines.append(f"- الخطأ الحقيقي: {self._last_error[:200]}")
        elif self._last_result_text and self._status_state == "succeeded":
            lines.append(f"- ملخص النتيجة الفعلية: {self._last_result_text[:260]}")
        return "\n".join(lines)

    async def execute_skill(
        self,
        skill_id: str,
        args: dict[str, Any] | None,
        settings: SoonySettings,
    ) -> dict[str, Any]:
        spec = self.skills.get_spec(skill_id)
        if not spec:
            return {"ok": False, "skill_id": skill_id, "text": f"المهارة غير معروفة: {skill_id}"}
        p = args or {}
        need_confirm, reason = requires_confirmation(
            "run_skill", {"skill_id": skill_id, "args": p}, settings
        )
        if not need_confirm and skill_id == "agent.run_learned_skill" and getattr(settings, "agent_confirm_mode", "") != "full_autonomous":
            target_sk = str(p.get("skill") or p.get("skill_id") or p.get("id") or p.get("target") or p.get("name") or p.get("input") or "").split("|", 1)[0].strip()
            db_conn, should_close = self._resolve_db()
            if db_conn is not None and target_sk:
                try:
                    sk_row = db_conn.get_learned_skill(target_sk)
                    if sk_row and sk_row.get("safety_level") != "safe":
                        need_confirm = True
                        reason = f"المهارة المكتسبة «{sk_row.get('name', target_sk)}» تتطلب موافقتك قبل التشغيل."
                finally:
                    if should_close:
                        db_conn.close()
        if need_confirm:
            approved = await self.safety.request_confirmation(
                action_type="run_skill",
                summary=f"تنفيذ مهارة: {spec.title_ar} ({skill_id})",
                detail=f"{reason}\nالمعاملات: {json.dumps(p, ensure_ascii=False)}",
            )
            if not approved:
                self.hub.log("warn", "agent", f"تم رفض تنفيذ المهارة: {skill_id}")
                return {"ok": False, "skill_id": skill_id, "text": "تم إلغاء تنفيذ المهارة بناءً على رفضك."}

        res = await asyncio.to_thread(self.skills.execute, skill_id, p, settings)
        if res.get("ok"):
            if self._on_skill_used:
                try:
                    self._on_skill_used(skill_id)
                except Exception:
                    pass
            self.hub.log("ai", "skills", f"تم تنفيذ مهارة {skill_id}: {str(res.get('text', ''))[:120]}")
        else:
            self.hub.log("warn", "skills", f"تعذر تنفيذ {skill_id}: {res.get('text', '')}")
        return res

    @property
    def is_running(self) -> bool:
        return self._running

    def cancel(self) -> None:
        self._cancel.set()
        self.safety.deny_all()
        self.hub.log("warn", "agent", "تم إيقاف مهمة الوكيل فوراً")

    async def execute_goal(self, goal: str, settings: SoonySettings) -> dict[str, Any]:
        if self._running:
            return {"ok": False, "message": "في مهمة وكيل شغالة حالياً، استنى تخلص أو ألغيها الأول."}

        self._running = True
        self._cancel.clear()
        self._status_state = "running"
        self._current_goal = goal
        self._current_step_desc = "تخطيط خطوات المهمة"
        self._last_error = ""
        self._last_result_text = ""
        self._last_research_meta = {}
        self._last_steps = []
        self._last_updated_at = time.time()
        goal_details = decompose_detailed_goal(goal)
        if not _detect_format_goal(goal) and not goal_details.get("is_open_last_artifact") and not goal_details.get("is_continuation"):
            self._last_output_path = ""

        self.hub.set_phase("thinking", f"تخطيط مهمة: {goal[:45]}")
        logs: list[str] = []

        try:
            low_norm = _normalize_ar(goal)
            target_lang, _ = resolve_reply_language(goal, history=None)
            is_compound_or_design = (
                _detect_format_goal(goal)
                or goal_details["is_multi_clause"]
                or goal_details["is_coding"]
                or bool(goal_details.get("is_continuation"))
                or any(
                    k in low_norm
                    for k in (
                        "مصادر",
                        "مصدر",
                        "بحث",
                        "بحث عميق",
                        "بحث كامل",
                        "بحث شامل",
                        "صفحات",
                        "ورقه",
                        "ورقة",
                        "ورقات",
                        "دراسه",
                        "دراسة",
                        "تقرير",
                        "مواقع كتير",
                        "مواقع مختلفه",
                        "فونت",
                        "وورد",
                        "word",
                        "باوربوينت",
                        "بوربوينت",
                        "powerpoint",
                        "فوتوشوب",
                        "photoshop",
                        "الرسام",
                        "mspaint",
                        "كروم",
                        "chrome",
                        "تدوري",
                        "دوري في",
                        "ابحثي في",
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
                        "troubleshoot",
                        "repair",
                        "diagnose",
                        "search google",
                        "google search",
                        "cherche sur google",
                        "busca en google",
                        "suche bei google",
                        "google'da ara",
                    )
                )
            )
            # Check dynamic self-learned skills first when goal directly triggers one
            if not is_compound_or_design:
                db_conn, should_close = self._resolve_db()
                learned_hit = None
                if db_conn is not None:
                    try:
                        learned_hit = match_learned_skill(db_conn, goal)
                    finally:
                        if should_close:
                            db_conn.close()
                if learned_hit is not None:
                    ls_name = str(learned_hit.get("name") or learned_hit.get("skill_id"))
                    if learned_hit.get("safety_level") != "safe" and getattr(settings, "agent_confirm_mode", "") != "full_autonomous":
                        approved = await self.safety.request_confirmation(
                            action_type="run_skill",
                            summary=f"تشغيل مهارة مكتسبة: {ls_name}",
                            detail=f"المهارة «{ls_name}» ({learned_hit.get('kind')}) تحتاج موافقتك.",
                        )
                        if not approved:
                            self._status_state = "cancelled"
                            return {"ok": False, "message": "تم إلغاء تشغيل المهارة المكتسبة بناءً على رفضك."}
                    lres = await self._run_learned_skill_async(str(learned_hit["skill_id"]), {"input": goal}, settings)
                    ok_l = bool(lres.get("ok"))
                    msg_l = str(lres.get("text") or "تم")
                    self._status_state = "succeeded" if ok_l else "failed"
                    self._last_result_text = msg_l if ok_l else ""
                    self._last_error = "" if ok_l else msg_l
                    self._last_steps = [f"[1/1] {learned_hit['skill_id']} -> {msg_l}"]
                    self._current_step_desc = ""
                    self._last_updated_at = time.time()
                    return {
                        "ok": ok_l,
                        "skill_id": learned_hit["skill_id"],
                        "message": msg_l,
                        "output_path": self._last_output_path,
                        "steps": self._last_steps,
                    }

            matched_skill = None if is_compound_or_design else self.skills.match_natural_goal(goal)
            if matched_skill:
                skill_id, skill_args = matched_skill
                spec = self.skills.get_spec(skill_id)
                desc = spec.title_ar if spec else skill_id
                self._current_step_desc = f"[1/1] {desc}"
                self.hub.broadcast(
                    "agent_step",
                    {"step": 1, "total": 1, "action": "run_skill", "description": desc},
                )
                sres = await self.execute_skill(skill_id, skill_args, settings)
                ok = bool(sres.get("ok"))
                msg = str(sres.get("text") or "تم")
                logs = [f"[1/1] {skill_id} -> {msg}"]
                self._status_state = "succeeded" if ok else "failed"
                if ok:
                    self._last_result_text = msg
                else:
                    self._last_error = msg
                if sres.get("path"):
                    self._last_output_path = str(sres["path"])
                self._last_steps = list(logs)
                self._current_step_desc = ""
                self._last_updated_at = time.time()
                return {
                    "ok": ok,
                    "skill_id": skill_id,
                    "message": msg,
                    "output_path": self._last_output_path,
                    "steps": logs,
                }

            steps = await self._plan_steps(goal, settings)
            if not steps:
                msg = (
                    "مقدرتش أطلع خطوات واضحة للمهمة دي."
                    if target_lang == "ar"
                    else "I couldn't build clear executable steps for that request. Please clarify the target app, file, or action."
                )
                self._status_state = "failed"
                self._last_error = msg
                self._current_step_desc = ""
                self._last_updated_at = time.time()
                return {"ok": False, "message": msg}

            plan_items = [
                {
                    "step": idx,
                    "action": str(st.get("action", "")),
                    "description": str(st.get("description", st.get("action", ""))),
                }
                for idx, st in enumerate(steps, start=1)
            ]
            self.hub.broadcast(
                "agent_plan",
                {
                    "goal": goal,
                    "understanding": f"فهمت طلبك ({goal[:60]}) — دي خطة التنفيذ خطوة بخطوة:",
                    "steps": plan_items,
                },
            )
            self.hub.log(
                "ai",
                "agent",
                f"خطة العمل ({len(steps)} خطوات): " + " ← ".join(p["description"] for p in plan_items),
            )
            if len(steps) == 1 and str(steps[0].get("action", "")).lower() == "visual_loop":
                vres = await self._run_visual_agent_loop(goal, settings)
                self._status_state = "succeeded" if vres.get("ok") else ("cancelled" if self._cancel.is_set() else "failed")
                if vres.get("ok"):
                    self._last_result_text = str(vres.get("message") or "")
                else:
                    self._last_error = str(vres.get("message") or "")
                self._last_steps = list(vres.get("steps") or [])[-6:]
                self._current_step_desc = ""
                self._last_updated_at = time.time()
                if self._status_state != "cancelled":
                    self._record_learning(
                        goal,
                        succeeded=bool(vres.get("ok")),
                        outcome_summary=str(vres.get("message") or ""),
                        action_kind="visual_loop",
                        steps=self._last_steps,
                        error=self._last_error,
                    )
                return vres

            if len(steps) == 1 and str(steps[0].get("action", "")).lower() == "coding_loop":
                cres = await self._run_coding_agent_loop(goal, settings)
                self._status_state = "succeeded" if cres.get("ok") else ("cancelled" if self._cancel.is_set() else "failed")
                if cres.get("ok"):
                    self._last_result_text = str(cres.get("message") or "")
                else:
                    self._last_error = str(cres.get("message") or "")
                self._last_steps = list(cres.get("steps") or [])[-6:]
                self._current_step_desc = ""
                self._last_updated_at = time.time()
                if self._status_state != "cancelled":
                    self._record_learning(
                        goal,
                        succeeded=bool(cres.get("ok")),
                        outcome_summary=str(cres.get("message") or ""),
                        action_kind="coding",
                        steps=self._last_steps,
                        error=self._last_error,
                    )
                return cres

            executed_steps = 0
            for idx, step in enumerate(steps, start=1):
                if self._cancel.is_set():
                    logs.append("تم إلغاء المهمة بواسطة المستخدم.")
                    self._status_state = "cancelled"
                    self._last_error = "تم إلغاء المهمة."
                    self._last_steps = list(logs[-6:])
                    self._current_step_desc = ""
                    self._last_updated_at = time.time()
                    return {"ok": False, "message": "تم إلغاء المهمة.", "steps": logs}

                action = step.get("action", "")
                params = step.get("params", {}) or {}
                desc = step.get("description", action)
                self._current_step_desc = f"[{idx}/{len(steps)}] {desc}"
                self._last_updated_at = time.time()
                self.hub.set_phase(
                    "researching" if action == "deep_research" else "thinking",
                    f"[{idx}/{len(steps)}] {desc}"[:70],
                )
                self.hub.broadcast(
                    "agent_step",
                    {"step": idx, "total": len(steps), "action": action, "description": desc},
                )

                # Safety Gate check
                need_confirm, reason = self._check_step_safety(action, params, settings)
                if need_confirm:
                    approved = await self.safety.request_confirmation(
                        action_type=action,
                        summary=desc,
                        detail=f"{reason}\nالتفاصيل: {json.dumps(params, ensure_ascii=False)}",
                    )
                    if not approved:
                        logs.append(f"تم رفض الخطوة {idx}: {desc}")
                        self.hub.log("warn", "agent", f"تم تخطي الخطوة بالرفض: {desc}")
                        continue

                try:
                    executed_steps += 1
                    res = await self._run_single_step(action, params, settings)
                except Exception as exc:
                    err_msg = f"تعذر إكمال «{desc}»: {exc}"
                    logs.append(f"[{idx}/{len(steps)}] {err_msg}")
                    self.hub.log("error", "agent", err_msg)
                    self._status_state = "failed"
                    self._last_error = err_msg
                    self._last_steps = list(logs[-6:])
                    self._current_step_desc = ""
                    self._last_updated_at = time.time()
                    return {"ok": False, "message": err_msg, "output_path": self._last_output_path, "steps": logs}

                res_low = str(res or "").lower()
                critical_fail = action in {
                    "open_any",
                    "open_or_fallback_app",
                    "install_app",
                    "download_file",
                    "write_file",
                    "move_file",
                    "delete_file",
                    "read_file",
                    "focus_window",
                    "game_key_hold",
                    "game_mouse_move",
                    "verify_file",
                    "verify_window",
                    "verify_command",
                    "code_inspect",
                    "code_patch",
                    "code_multi_edit",
                    "code_run_tests",
                    "generate_image",
                    "paint_draw",
                    "excel_design",
                    "continue_document",
                    "learn_skill",
                    "run_learned_skill",
                } and any(
                    bad in res_low
                    for bad in ("تعذر", "ملقيتش", "غير موجود", "غير صالح", "فشل", "خطأ syntax", "not found", "verification failed")
                )
                logs.append(f"[{idx}/{len(steps)}] {desc} -> {res}")
                if critical_fail:
                    self._status_state = "failed"
                    self._last_error = str(res)
                    self._last_steps = list(logs[-6:])
                    self._current_step_desc = ""
                    self._last_updated_at = time.time()
                    self._record_learning(
                        goal,
                        succeeded=False,
                        outcome_summary=str(res),
                        action_kind=action,
                        steps=logs,
                        error=str(res),
                    )
                    return {
                        "ok": False,
                        "message": str(res),
                        "output_path": self._last_output_path,
                        "steps": logs,
                    }

            if executed_steps == 0:
                deny_msg = "تم رفض أو تخطي كل خطوات المهمة ولم يتم تنفيذ أي إجراء فعلي."
                self._status_state = "cancelled"
                self._last_error = deny_msg
                self._last_steps = list(logs[-6:])
                self._current_step_desc = ""
                self._last_updated_at = time.time()
                return {"ok": False, "message": deny_msg, "output_path": self._last_output_path, "steps": logs}

            final_msg = logs[-1] if logs else "تم تنفيذ المهمة بنجاح."
            self._status_state = "succeeded"
            self._last_result_text = final_msg
            self._last_steps = list(logs[-6:])
            self._current_step_desc = ""
            self._last_updated_at = time.time()
            self._record_learning(
                goal,
                succeeded=True,
                outcome_summary=final_msg,
                action_kind="multi_step",
                steps=logs,
            )
            return {"ok": True, "message": final_msg, "output_path": self._last_output_path, "steps": logs}
        except Exception as exc:
            err_msg = f"حصل خطأ غير متوقع أثناء تنفيذ المهمة: {exc}"
            self.hub.log("error", "agent", err_msg)
            self._status_state = "failed"
            self._last_error = err_msg
            self._current_step_desc = ""
            self._last_updated_at = time.time()
            return {"ok": False, "message": err_msg, "steps": logs}
        finally:
            self._running = False
            self._current_step_desc = ""
            if self.hub.phase in {"thinking", "researching"}:
                self.hub.set_phase("standby")
            self.hub.broadcast(
                "agent_finished",
                {
                    "ok": self._status_state == "succeeded",
                    "state": self._status_state,
                    "output_path": self._last_output_path,
                    "message": self._last_error or self._last_result_text or (logs[-1] if logs else "انتهت مهمة الوكيل"),
                },
            )
            gc.collect()
            trim_process_working_set()

    async def _run_visual_agent_loop(
        self, goal: str, settings: SoonySettings, max_steps: int = 16
    ) -> dict[str, Any]:
        """Iterative See -> Think -> Act -> Verify visual control loop for any app or task on Windows."""
        logs: list[str] = []
        history_notes: list[str] = []
        mon_l, mon_t, mon_w, mon_h = get_active_monitor_bounds()
        last_sig = ""
        repeat_count = 0

        for turn in range(1, max_steps + 1):
            if self._cancel.is_set():
                logs.append("تم إلغاء المهمة بواسطة المستخدم.")
                return {"ok": False, "message": "تم إلغاء المهمة.", "steps": logs}

            privacy = check_screen_privacy(settings)
            if not privacy.allowed:
                msg = f"توقف مؤقت لحماية الخصوصية: {privacy.reason}"
                self.hub.log("warn", "privacy", msg)
                self.hub.broadcast("privacy_notice", {"reason": privacy.reason})
                return {"ok": False, "message": msg, "steps": logs}

            snapshot = await asyncio.to_thread(
                capture_active_screen,
                active_process=privacy.active_process,
                window_title=privacy.window_title,
                max_width=1024,
            )
            open_wins = list_visible_windows(8)
            ui_ctx = await get_ui_context_summary(20)
            hist_block = "\n".join(f"- {h}" for h in history_notes[-7:]) or "لا توجد خطوات منفذة بعد."

            step_prompt = (
                "أنت وكيل تحكم ذكي ومفكر في نظام ويندوز (Computer Use AI Agent). أمامك لقطة شاشة حية الآن.\n"
                "فكّر بواقعية كإنسان حقيقي: ما الذي ظهر على الشاشة بعد آخر خطوة؟ هل المهمة تحققت فعلاً أم لا؟ وإن تعذر شيء فغيّر الأسلوب أو الكلمات أو المكان.\n"
                f"الهدف النهائي المطلوب تحقيقه قدام المستخدم: {goal}\n"
                f"مقاس الشاشة النشطة بالبكسل: {mon_w}x{mon_h} | النافذة النشطة: {privacy.active_process} ({privacy.window_title})\n"
                f"النوافذ المفتوحة: {', '.join(open_wins)}\n"
                f"عناصر التحكم الممكن النقر عليها بالإحداثيات الدقيقة (UI Automation): {ui_ctx or 'غير متاح'}\n"
                f"الخطوات المنفذة حتى الآن:\n{hist_block}\n\n"
                "[GROUNDED_HONESTY & ZERO_HALLUCINATION]:\n"
                "- انقل فقط ما رصدته فعلياً في لقطة الشاشة الحالية، وعناصر UI Automation، ونتائج الخطوات المنفذة فقط!\n"
                "- ممنوع تماماً اختراع نجاح أي خطوة، أو اختلاق نصوص/أزرار لم تظهر على الشاشة، أو تخمين مسارات ملفات غير مؤكدة!\n"
                "- لا تقل `done` إلا إذا تأكدت فعلاً من لقطة الشاشة أو نتيجة أداة التحقق أن الهدف اكتمل، واذكر في `summary` ما تم رصده وتنفيذه فعلياً فقط.\n"
                "أعد JSON فقط من خطوة واحدة بهذه الصيغة:\n"
                '{"thought": "تحليلي القصير للوضع الحالي وهل الخطوة السابقة نجحت", "action": "...", "params": {...}, "description": "..."}\n'
                "الأوامر المتاحة:\n"
                '- {"action": "open_any", "params": {"target": "..."}, "description": "..."}\n'
                '- {"action": "focus_window", "params": {"title": "..."}, "description": "..."}\n'
                '- {"action": "click_ui_control", "params": {"keywords": ["..."]}, "description": "..."}\n'
                '- {"action": "mouse_move", "params": {"x": 500, "y": 500, "coord_space": "norm1000"}, "description": "..."}\n'
                '- {"action": "mouse_click", "params": {"x": 500, "y": 500, "button": "left|right", "clicks": 1, "coord_space": "norm1000"}, "description": "x و y من 0 إلى 1000 نسبة للصورة"}\n'
                '- {"action": "mouse_drag", "params": {"x1": 200, "y1": 300, "x2": 700, "y2": 600, "coord_space": "norm1000"}, "description": "سحب الماوس أو الرسم أو تحديد منطقة"}\n'
                '- {"action": "mouse_scroll", "params": {"x": 500, "y": 500, "clicks": -4, "coord_space": "norm1000"}, "description": "سكرول لأعلى (+) أو لأسفل (-)"}\n'
                '- {"action": "type_text", "params": {"text": "...", "enter": false}, "description": "كتابة نص عربي أو إنجليزي في المكان النشط"}\n'
                '- {"action": "press_keys", "params": {"keys": ["ctrl", "s"]}, "description": "اختصار كيبورد أو مفتاح"}\n'
                '- {"action": "deep_research", "params": {"query": "..."}, "description": "بحث عميق عبر مواقع متعددة بالماوس وقراءتها وتلخيصها"}\n'
                '- {"action": "photoshop_design", "params": {"goal": "..."}, "description": "تصميم متكامل بطبقات حية داخل Photoshop"}\n'
                '- {"action": "powerpoint_design", "params": {"topic": "...", "slides_count": 6}, "description": "إنشاء عرض PowerPoint احترافي وفتحه"}\n'
                '- {"action": "word_design", "params": {"topic": "..."}, "description": "إنشاء مستند Word منسق وفتحه"}\n'
                '- {"action": "chrome_google_search", "params": {"query": "..."}, "description": "بحث مباشر في جوجل كروم وفتح أفضل نتيجة"}\n'
                '- {"action": "run_powershell", "params": {"command": "...", "visible": false}, "description": "تنفيذ PowerShell لتحقيق مهام النظام/الملفات/التحقق"}\n'
                '- {"action": "wait", "params": {"seconds": 1.5}, "description": "انتظار تحميل التطبيق"}\n'
                '- {"action": "done", "params": {"summary": "..."}, "description": "اكتمل الهدف بالكامل وتأكدت منه فعلاً"}\n'
            )

            reply = await self.router.generate(
                step_prompt,
                settings=settings,
                screen=snapshot,
                speed_override="deep" if turn == 1 else "balanced",
            )
            m = re.search(r"\{[\s\S]*\}", reply.text)
            if not m:
                return {
                    "ok": False,
                    "message": "تعذر تحليل خطوة التحكم البصري التالية من نموذج الذكاء.",
                    "steps": logs,
                }
            try:
                step = json.loads(m.group(0))
            except Exception:
                return {
                    "ok": False,
                    "message": "تعذر قراءة صيغة خطوة الوكيل (JSON).",
                    "steps": logs,
                }

            action = str(step.get("action") or "").strip().lower()
            params = step.get("params") or {}
            desc = str(step.get("description") or action)
            thought = str(step.get("thought") or "").strip()
            if not action or action == "done":
                if turn == 1 and not history_notes and not params.get("verified"):
                    # Guard against premature single-turn "done" without inspecting/acting when no external action happened yet
                    history_notes.append("⚠️ مينفعش تقول done في أول خطوة من غير ما تنفذ أو تتحقق على الشاشة.")
                    continue
                if history_notes and "⚠️" in history_notes[-1] and not params.get("verified"):
                    if turn < max_steps:
                        history_notes.append("⚠️ آخر خطوة لم تكتمل بنجاح — ممنوع ادعاء الإتمام قبل التحقق الفعلي من التنفيذ.")
                        continue
                    fail_msg = f"تعذر تأكيد إتمام المهمة بعد فشل الخطوة الأخيرة: {logs[-1] if logs else 'لا يوجد'}"
                    logs.append(f"[✗] {fail_msg}")
                    return {"ok": False, "message": fail_msg, "output_path": self._last_output_path, "steps": logs}
                summary = str(params.get("summary") or desc or "تم تنفيذ المهمة بنجاح والتحقق منها على الشاشة.")
                logs.append(f"[✓] {summary}")
                return {"ok": True, "message": summary, "output_path": self._last_output_path, "steps": logs}

            sig = f"{action}:{json.dumps(params, sort_keys=True, ensure_ascii=False)}"
            if sig == last_sig:
                repeat_count += 1
            else:
                last_sig = sig
                repeat_count = 0

            if "coord_space" not in params and action in {"mouse_move", "mouse_click", "mouse_move_click", "mouse_drag", "mouse_scroll"}:
                params["coord_space"] = "norm1000"

            self.hub.broadcast(
                "agent_step",
                {"step": turn, "total": max_steps, "action": action, "description": desc},
            )
            need_confirm, reason = self._check_step_safety(action, params, settings)
            if need_confirm:
                approved = await self.safety.request_confirmation(
                    action_type=action,
                    summary=desc,
                    detail=f"{reason}\nالتفاصيل: {json.dumps(params, ensure_ascii=False)}",
                )
                if not approved:
                    logs.append(f"تم رفض الخطوة {turn}: {desc}")
                    return {"ok": False, "message": f"توقف بناءً على رفضك للخطوة: {desc}", "steps": logs}

            res = await self._run_single_step(action, params, settings)
            logs.append(f"[{turn}/{max_steps}] {desc} -> {res}")
            note = f"{turn}. {action}({json.dumps(params, ensure_ascii=False)[:120]}) => {res[:160]}"
            if thought:
                note = f"{note} | تفكير: {thought[:90]}"
            if "تعذر" in res or "فشل" in res or "غير موجود" in res or repeat_count >= 1:
                note += " ⚠️ [هذه المحاولة لم تكتمل/تكررت — غيّر الكلمات أو المسار أو استخدم أداة بديلة في الخطوة التالية!]"
            history_notes.append(note)
            await asyncio.sleep(1.2 if action in {"open_any", "open_or_fallback_app"} else 0.5)

        return {
            "ok": False,
            "message": f"خلصت خطوات المحاولة ({max_steps} خطوات) قبل تأكيد اكتمال المهمة بالكامل. آخر نتيجة: {logs[-1] if logs else 'لا يوجد'}",
            "output_path": self._last_output_path,
            "steps": logs,
        }

    def _check_step_safety(self, action: str, params: dict[str, Any], settings: SoonySettings) -> tuple[bool, str]:
        need_confirm, reason = requires_confirmation(action, params, settings)
        if need_confirm:
            return True, reason
        if getattr(settings, "agent_confirm_mode", "") == "full_autonomous":
            return False, ""
        if action == "code_patch":
            return requires_confirmation("write_file", {"path": str(params.get("path") or "")}, settings)
        if action == "code_multi_edit":
            edits = params.get("edits") or []
            if isinstance(edits, list):
                for item in edits:
                    if isinstance(item, dict):
                        nc, rsn = requires_confirmation("write_file", {"path": str(item.get("path") or "")}, settings)
                        if nc:
                            return True, rsn
        if action == "run_learned_skill":
            target_sk = str(params.get("skill") or params.get("skill_id") or params.get("id") or params.get("name") or "").strip()
            db_conn, should_close = self._resolve_db()
            if db_conn is not None and target_sk:
                try:
                    sk_row = db_conn.get_learned_skill(target_sk)
                    if sk_row and sk_row.get("safety_level") != "safe":
                        return True, f"المهارة المكتسبة «{sk_row.get('name', target_sk)}» تتطلب موافقتك قبل التشغيل."
                finally:
                    if should_close:
                        db_conn.close()
        return False, ""

    async def _run_learned_skill_async(
        self, skill_id_or_name: str, args: dict[str, Any] | None, settings: SoonySettings
    ) -> dict[str, Any]:
        db_conn, should_close = self._resolve_db()
        if db_conn is None:
            return {"ok": False, "text": "قاعدة البيانات غير متاحة لتشغيل المهارة المكتسبة."}
        try:
            return await arun_learned_skill(
                db_conn,
                skill_id_or_name,
                args=args,
                settings=settings,
                skill_executor=lambda sid, sargs, scfg: self.execute_skill(sid, sargs, scfg),
                async_step_executor=self._run_single_step,
            )
        finally:
            if should_close:
                try:
                    db_conn.close()
                except Exception:
                    pass

    async def _run_coding_agent_loop(
        self, goal: str, settings: SoonySettings, max_steps: int = 12
    ) -> dict[str, Any]:
        """Antigravity-style autonomous coding engineer loop: Search -> Inspect -> Patch/Multi-Edit -> Test/Compile -> Verify."""
        logs: list[str] = []
        history_notes: list[str] = []
        details = decompose_detailed_goal(goal)
        has_ai = bool(
            getattr(settings, "gemini_api_key", "").strip()
            or getattr(settings, "groq_api_key", "").strip()
            or getattr(settings, "openrouter_api_key", "").strip()
            or getattr(settings, "ollama_enabled", False)
        )

        # Deterministic offline coding workflow if no LLM key is configured
        if not has_ai:
            target_p = details["paths"][0] if details["paths"] else str(Path.cwd())
            if Path(target_p).is_file():
                r_insp = await self._run_single_step("code_inspect", {"path": target_p}, settings)
                logs.append(f"[1/2] قراءة الكود -> {r_insp[:300]}")
                r_test = await self._run_single_step("code_run_tests", {"path": target_p, "runner": "py_compile" if target_p.endswith(".py") else "pytest"}, settings)
                logs.append(f"[2/2] فحص الكود -> {r_test[:300]}")
                ok_c = not any(b in r_test.lower() for b in ("تعذر", "فشل", "exit=1", "exit=2"))
                return {"ok": ok_c, "message": logs[-1], "steps": logs}
            r_srch = await self._run_single_step("code_search", {"path": target_p, "query": (goal.split()[0] if goal.strip() else "def")}, settings)
            logs.append(f"[1/1] بحث في المشروع -> {r_srch[:300]}")
            return {"ok": True, "message": r_srch[:500], "steps": logs}

        learning_ctx = self._get_learning_context(goal, max_chars=550)
        last_step_failed = False
        for turn in range(1, max_steps + 1):
            if self._cancel.is_set():
                logs.append("تم إلغاء المهمة البرمجية بواسطة المستخدم.")
                return {"ok": False, "message": "تم إلغاء المهمة.", "steps": logs}

            hist_block = "\n".join(f"- {h}" for h in history_notes[-7:]) or "لم تبدأ أي خطوة بعد."
            coding_prompt = (
                "أنت مهندس برمجيات خبير على جهاز المستخدم (On-PC Coding Agent مثل Antigravity).\n"
                "اقرأ الكود وابحث فيه أولاً قبل أي تعديل، عدّل بدقة، وبعد أي تعديل شغل الاختبارات/py_compile وتحقق من النتيجة الحقيقية.\n"
                f"الهدف البرمجي: {goal}\n"
                f"المسارات المذكورة: {', '.join(details['paths']) or str(Path.cwd())}\n"
                + (f"{learning_ctx}\n" if learning_ctx else "")
                + f"الخطوات المنفذة:\n{hist_block}\n\n"
                "[GROUNDED_HONESTY & ZERO_HALLUCINATION]:\n"
                "- انقل فقط ما رصدته فعلياً من مخرجات الأدوات (أسماء الملفات، أرقام الأسطر، ونتائج الاختبارات الحقيقية) ولا تخمّن مسارات أو أسماء دوال لم تقرأها.\n"
                "- ممنوع تماماً اختراع نجاح خطوة أو نتيجة اختبار أو مسار ملف غير مؤكد! لو آخر اختبار أو أمر فشل ممنوع تقول `done`؛ أصلح المشكلة أو انقل الفشل الحقيقي بصراحة.\n"
                "- ممنوع تقول `done` في أول خطوة بدون تنفيذ/تحقق فعلي، واذكر في `summary` الملفات والنتائج المؤكدة فقط.\n"
                "أعد JSON فقط من خطوة واحدة:\n"
                '{"thought": "...", "action": "...", "params": {...}, "description": "..."}\n'
                "الأدوات المتاحة:\n"
                '- {"action": "code_search", "params": {"path": "...", "query": "..."}, "description": "بحث في ملفات المشروع"}\n'
                '- {"action": "code_inspect", "params": {"path": "...", "start_line": 1, "end_line": 160}, "description": "قراءة ملف كود واستخراج الدوال"}\n'
                '- {"action": "code_patch", "params": {"path": "...", "old": "...", "new": "..."}, "description": "تعديل دقيق في ملف"}\n'
                '- {"action": "code_multi_edit", "params": {"edits": [{"path": "...", "old": "...", "new": "..."}]}, "description": "تعديل ذري عبر عدة ملفات"}\n'
                '- {"action": "write_file", "params": {"path": "...", "content": "..."}, "description": "إنشاء ملف جديد"}\n'
                '- {"action": "code_run_tests", "params": {"path": "...", "runner": "pytest|py_compile|tsc|vitest"}, "description": "تشغيل اختبارات أو فحص Syntax"}\n'
                '- {"action": "verify_file", "params": {"path": "...", "contains": "..."}, "description": "التحقق من وجود الملف ومحتواه"}\n'
                '- {"action": "run_powershell", "params": {"command": "..."}, "description": "تشغيل أمر في المشروع"}\n'
                '- {"action": "done", "params": {"summary": "...", "verified": true}, "description": "انتهى وتم التحقق"}\n'
            )
            reply = await self.router.generate(coding_prompt, settings=settings, speed_override="deep" if turn == 1 else "balanced")
            m = re.search(r"\{[\s\S]*\}", reply.text)
            if not m:
                return {"ok": False, "message": "تعذر قراءة خطوة وكيل البرمجة.", "steps": logs}
            try:
                step = json.loads(m.group(0))
            except Exception:
                return {"ok": False, "message": "صيغة JSON غير صالحة من وكيل البرمجة.", "steps": logs}

            action = str(step.get("action") or "").strip().lower()
            params = step.get("params") or {}
            desc = str(step.get("description") or action)
            if not action or action == "done":
                if turn == 1 and not history_notes:
                    history_notes.append("⚠️ لازم تفحص أو تنفذ خطوة فعلية قبل done.")
                    continue
                if last_step_failed and not params.get("verified"):
                    if turn < max_steps:
                        history_notes.append("⚠️ آخر خطوة/اختبار فشل — ممنوع إنهاء المهمة بنجاح قبل الإصلاح والتحقق الفعلي.")
                        continue
                    return {
                        "ok": False,
                        "message": f"تعذر تأكيد نجاح المهمة البرمجية بعد فشل آخر خطوة: {logs[-1] if logs else ''}",
                        "output_path": self._last_output_path,
                        "steps": logs,
                    }
                summary = str(params.get("summary") or desc or "تم تنفيذ المهمة البرمجية والتحقق منها.")
                logs.append(f"[✓] {summary}")
                return {"ok": True, "message": summary, "output_path": self._last_output_path, "steps": logs}

            self.hub.broadcast("agent_step", {"step": turn, "total": max_steps, "action": action, "description": desc})
            need_confirm, reason = self._check_step_safety(action, params, settings)
            if need_confirm:
                approved = await self.safety.request_confirmation(
                    action_type=action,
                    summary=desc,
                    detail=f"{reason}\nالتفاصيل: {json.dumps(params, ensure_ascii=False)}",
                )
                if not approved:
                    return {"ok": False, "message": f"توقف بناءً على رفضك للخطوة: {desc}", "steps": logs}

            res = await self._run_single_step(action, params, settings)
            res_low_c = str(res or "").lower()
            last_step_failed = any(
                bad in res_low_c
                for bad in ("فشل", "تعذر", "غير موجود", "exit=1", "exit=2", "خطأ syntax", "verification failed")
            )
            logs.append(f"[{turn}/{max_steps}] {desc} -> {res[:240]}")
            history_notes.append(f"{turn}. {action} => {res[:220]}")

        return {
            "ok": False,
            "message": f"انتهت خطوات البرمجة ({max_steps}) قبل التأكيد النهائي: {logs[-1] if logs else ''}",
            "output_path": self._last_output_path,
            "steps": logs,
        }

    def _synthesize_deterministic_multi_clause_plan(
        self, goal: str, details: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Decomposes explicit detailed multi-clause PC commands deterministically when LLM fails or is offline."""
        norm = _normalize_ar(goal)
        paths = details.get("paths") or []
        quoted = details.get("quoted_texts") or []
        steps: list[dict[str, Any]] = []

        # Pattern 1: Open editor/Notepad + write text + save to path + verify
        target_app = ""
        for cand in ("notepad", "word", "excel", "paint", "vscode", "chrome", "powershell"):
            terms = next((t for k, t in _APP_KEYWORDS if k == cand), ())
            if any(_term_in_text(t, norm) for t in terms):
                target_app = cand
                break

        if target_app in {"notepad", "vscode"} and (quoted or paths):
            steps.append(
                {
                    "action": "open_or_fallback_app",
                    "params": {"app": target_app},
                    "description": f"فتح {APP_CATALOG[target_app]['display']}",
                }
            )
            steps.append({"action": "wait", "params": {"seconds": 1.2}, "description": "انتظار تجهيز النافذة"})
            text_body = quoted[0] if quoted else goal
            if target_app == "notepad" and quoted:
                steps.append(
                    {
                        "action": "type_text",
                        "params": {"text": text_body, "enter": False},
                        "description": "كتابة النص المطلوب داخل التطبيق",
                    }
                )
            if paths:
                steps.append(
                    {
                        "action": "write_file",
                        "params": {"path": paths[0], "content": text_body},
                        "description": f"حفظ المحتوى بدقة في {paths[0]}",
                    }
                )
                steps.append(
                    {
                        "action": "verify_file",
                        "params": {"path": paths[0], "contains": text_body[:80] if quoted else ""},
                        "description": f"التحقق من حفظ الملف ومحتواه في {paths[0]}",
                    }
                )
            return steps

        # Pattern 2: Paint drawing
        if target_app == "paint" or any(k in norm for k in ("الرسام", "mspaint")):
            steps.append(
                {
                    "action": "paint_draw",
                    "params": {"goal": goal, "save_path": paths[0] if paths else ""},
                    "description": "فتح الرسام وتنفيذ الرسم بالماوس وحفظه",
                }
            )
            if paths:
                steps.append(
                    {
                        "action": "verify_file",
                        "params": {"path": paths[0]},
                        "description": f"التحقق من وجود ملف الرسم في {paths[0]}",
                    }
                )
            return steps

        # Pattern 2b / 2c: AI Video or Image generation (even inside multi-clause prompts like "اعمل فيديو وبعدين افتحه")
        if details.get("is_video_gen") and not details.get("is_coding"):
            vis_v = any(k in norm for k in ("افتح", "شغل", "اعرض", "وريني", "open", "play", "show"))
            v_steps: list[dict[str, Any]] = [
                {
                    "action": "generate_video",
                    "params": {"prompt": goal, "visible": True if vis_v or not details.get("is_multi_clause") else True},
                    "description": "توليد فيديو HD بالذكاء الاصطناعي وحفظه وتشغيله",
                }
            ]
            if paths:
                v_steps.append({"action": "verify_file", "params": {"path": paths[0]}, "description": f"التحقق من ملف الفيديو في {paths[0]}"})
            return v_steps

        if details.get("is_image_gen") and "فوتوشوب" not in norm and "photoshop" not in norm:
            i_steps: list[dict[str, Any]] = [
                {
                    "action": "generate_image",
                    "params": {"prompt": goal, "output_path": paths[0] if paths else "", "visible": True},
                    "description": "توليد صورة عالية الجودة بالذكاء الاصطناعي وحفظها وعرضها",
                }
            ]
            if paths:
                i_steps.append({"action": "verify_file", "params": {"path": paths[0]}, "description": f"التحقق من ملف الصورة في {paths[0]}"})
            return i_steps

        # Pattern 3: Coding engineer deterministic steps when paths or test runner requested
        if details.get("is_coding") and (paths or any(k in norm for k in ("pytest", "py_compile", "vitest", "tsc"))):
            target_p = paths[0] if paths else str(Path.cwd())
            if Path(target_p).is_file():
                steps.append({"action": "code_inspect", "params": {"path": target_p}, "description": f"فحص {Path(target_p).name}"})
            else:
                steps.append({"action": "list_dir", "params": {"path": target_p}, "description": f"استعراض {target_p}"})
            if any(k in norm for k in ("pytest", "py_compile", "vitest", "tsc", "اختبار", "test")):
                runner = "py_compile" if "py_compile" in norm else ("vitest" if "vitest" in norm else ("tsc" if "tsc" in norm else "pytest"))
                steps.append({"action": "code_run_tests", "params": {"path": target_p, "runner": runner}, "description": f"تشغيل {runner} والتحقق"})
            return steps

        # Pattern 3b: Resuming / continuing prior researches or documents (never overwrite original!)
        if details.get("is_continuation"):
            return _build_continuation_plan_steps(self, goal, details)

        # Pattern 3c: Multi-clause or >50 page deep research -> reuse generated .docx/.pdf without overwriting
        low = goal.lower()
        wants_dr_multi = any(
            k in norm
            for k in (
                "بحث عميق", "بحث شامل", "بحث كامل", "بحث طويل", "دراسه", "دراسة",
                "مصادر", "مراجع", "مواقع كتير", "deep research",
            )
        ) or (details.get("target_pages") or 0) >= 5
        if wants_dr_multi and not details.get("is_coding"):
            dr_multi_params: dict[str, Any] = {"query": goal}
            if details.get("target_pages"):
                dr_multi_params["target_pages"] = details["target_pages"]
            if details.get("min_pages"):
                dr_multi_params["min_pages"] = details["min_pages"]
            if details.get("font_size"):
                dr_multi_params["font_size"] = details["font_size"]
            if details.get("include_images") is not None:
                dr_multi_params["include_images"] = details["include_images"]
            if details.get("target_sources"):
                dr_multi_params["sources_count"] = details["target_sources"]
            if details.get("exact_sources_limit"):
                dr_multi_params["exact_sources_limit"] = details["exact_sources_limit"]
            if details.get("output_format"):
                dr_multi_params["out_format"] = details["output_format"]
            dr_steps: list[dict[str, Any]] = [
                {
                    "action": "deep_research",
                    "params": dr_multi_params,
                    "description": "رحلة بحث عميق متدرجة وتصدير الملف الكامل",
                }
            ]
            out_fmt = str(details.get("output_format") or "").strip().lower()
            if out_fmt == "pdf" or ("pdf" in low or "بي دي اف" in norm):
                dr_steps.append(
                    {
                        "action": "pdf_design",
                        "params": {"topic": goal, "content": "{{LAST_RESEARCH}}", "reuse_research_file": True},
                        "description": "تصدير أو فتح ملف PDF البحثي الكامل أمامك",
                    }
                )
            elif out_fmt == "docx" or any(k in norm for k in ("وورد", "word", "مستند", "تقرير", "صفحه", "صفحة", "صفحات", "ورقه", "ورقة", "ورقات")):
                dr_steps.append(
                    {
                        "action": "word_design",
                        "params": {
                            "topic": goal,
                            "content": "{{LAST_RESEARCH}}",
                            "reuse_research_file": True,
                            "font_size": details.get("font_size"),
                        },
                        "description": "فتح أو إنشاء مستند Word البحثي الكامل أمامك",
                    }
                )
            return dr_steps

        # Pattern 4: Sequential clause-by-clause decomposition
        clauses = details.get("clauses") or []
        if len(clauses) >= 2:
            for cl in clauses[:8]:
                cl_norm = _normalize_ar(cl)
                cl_paths = extract_paths(cl)
                cl_urls = re.findall(r"https?://\S+", cl, flags=re.I)
                if cl_urls:
                    steps.append({"action": "open_url", "params": {"url": cl_urls[0].rstrip(".,;)]}")}, "description": f"فتح {cl_urls[0][:40]}"})
                    continue
                cl_hk = parse_phonetic_hotkey_command(cl)
                if cl_hk:
                    steps.append({"action": "press_keys", "params": {"keys": cl_hk}, "description": f"تنفيذ اختصار {'+'.join(cl_hk)}"})
                    continue
                cl_btn = parse_dialog_click_command(cl)
                if cl_btn:
                    steps.append(
                        {
                            "action": "click_ui_control",
                            "params": {"keywords": cl_btn, "control_types": ["Button", "MenuItem", "Hyperlink", "ListItem"], "prefer_uia_invoke": True},
                            "description": f"اختيار {cl_btn[0]}",
                        }
                    )
                    continue
                if any(k in cl_norm for k in ("اتاكد", "تاكد", "تحقق", "verify", "check that")):
                    if paths:
                        steps.append({"action": "verify_file", "params": {"path": paths[-1], "contains": quoted[0][:60] if quoted else ""}, "description": f"التحقق من {paths[-1]}"})
                    elif target_app:
                        steps.append({"action": "verify_window", "params": {"title": target_app}, "description": f"التحقق من فتح {target_app}"})
                    continue
                if any(k in cl_norm for k in ("احفظ", "احفظه", "save to", "save as")) and (cl_paths or paths):
                    sp = cl_paths[0] if cl_paths else paths[-1]
                    txt = quoted[0] if quoted else "{{LAST_RESEARCH}}"
                    steps.append({"action": "write_file", "params": {"path": sp, "content": txt}, "description": f"حفظ في {sp}"})
                    continue
                if any(k in cl_norm for k in ("اكتب", "اكتبي", "type ", "write ")):
                    q_m = re.search(r'"([^"]+)"|\'([^\']+)\'|«([^»]+)»', cl)
                    txt = next((g for g in q_m.groups() if g), "") if q_m else (quoted[0] if quoted else cl)
                    steps.append({"action": "type_text", "params": {"text": txt}, "description": "كتابة النص المطلوب"})
                    continue
                if _detect_simple_app_open(cl):
                    ak = _detect_simple_app_open(cl)
                    steps.append({"action": "open_or_fallback_app", "params": {"app": ak}, "description": f"فتح {ak}"})
                    steps.append({"action": "wait", "params": {"seconds": 1.2}, "description": "انتظار فتح البرنامج"})
                    continue
                if _detect_generic_open_goal(cl):
                    tgt = _detect_generic_open_goal(cl)
                    steps.append({"action": "open_any", "params": {"target": tgt}, "description": f"فتح {tgt}"})
                    steps.append({"action": "wait", "params": {"seconds": 1.0}, "description": "انتظار فتح الهدف"})
                    continue
                if _detect_troubleshoot_goal(cl):
                    steps.append({"action": "troubleshoot_and_fix", "params": {"issue": cl}, "description": "تشخيص وإصلاح المشكلة"})
                    continue
            if details.get("requires_verification") and paths and not any(s.get("action") == "verify_file" for s in steps):
                steps.append({"action": "verify_file", "params": {"path": paths[-1]}, "description": f"التحقق النهائي من {paths[-1]}"})
            if len(steps) >= 2:
                return steps

        return []

    async def _plan_steps(self, goal: str, settings: SoonySettings) -> list[dict[str, Any]]:
        """Generates a clean JSON list of UI/OS automation steps via LLM (with deterministic & creative fast-paths)."""
        details = decompose_detailed_goal(goal)
        norm_goal = _normalize_ar(goal)

        if details.get("is_open_last_artifact") and not details.get("is_video_gen"):
            kind_req = (
                "video"
                if any(k in norm_goal for k in ("فيديو", "video"))
                else "image"
                if any(k in norm_goal for k in ("صوره", "صورة", "image"))
                else "xlsx"
                if any(k in norm_goal for k in ("اكسيل", "اكسل", "شيت", "excel"))
                else "docx"
                if any(k in norm_goal for k in ("وورد", "word", "مستند"))
                else "pdf"
                if "pdf" in norm_goal
                else "all"
            )
            return [
                {
                    "action": "open_last_artifact",
                    "params": {"kind": kind_req},
                    "description": "فتح آخر ملف تم إنشاؤه وعرضه قدامك",
                }
            ]

        if details.get("phonetic_hotkey") and not details.get("is_multi_clause"):
            hk = details["phonetic_hotkey"]
            return [
                {
                    "action": "press_keys",
                    "params": {"keys": hk},
                    "description": f"تنفيذ اختصار الكيبورد {' + '.join(hk)}",
                }
            ]

        if details.get("dialog_click") and not details.get("is_multi_clause"):
            btns = details["dialog_click"]
            return [
                {
                    "action": "click_ui_control",
                    "params": {
                        "keywords": btns,
                        "control_types": ["Button", "MenuItem", "Hyperlink", "ListItem"],
                        "prefer_uia_invoke": True,
                    },
                    "description": f"النقر على زر «{btns[0]}» في النافذة الحالية",
                }
            ]

        if details.get("is_active_doc_type") and not details.get("is_multi_clause"):
            return [
                {
                    "action": "type_active_doc",
                    "params": {
                        "goal": goal,
                        "text": (details.get("quoted_texts") or [""])[0],
                        "font_size": details.get("font_size"),
                    },
                    "description": "الكتابة مباشرة داخل الصفحة المفتوحة أمامك",
                }
            ]

        if details.get("is_video_gen") and not details.get("is_coding"):
            return [
                {
                    "action": "generate_video",
                    "params": {"prompt": goal, "visible": True},
                    "description": "توليد فيديو HD بالذكاء الاصطناعي وحفظه وتشغيله",
                }
            ]

        if details.get("is_continuation") and not details.get("is_coding"):
            return _build_continuation_plan_steps(
                self,
                goal,
                details,
                outputs_dir=getattr(settings, "outputs_dir", None),
            )

        simple_app = _detect_simple_app_open(goal)
        if simple_app:
            display = APP_CATALOG[simple_app]["display"]
            return [
                {
                    "action": "open_or_fallback_app",
                    "params": {"app": simple_app},
                    "description": f"فتح {display} أمامك",
                }
            ]

        dl_hit = _detect_download_or_install_goal(goal)
        if dl_hit:
            act_kind, target = dl_hit
            if act_kind == "download_file":
                return [
                    {
                        "action": "download_file",
                        "params": {"url": target},
                        "description": f"تنزيل الملف من {target[:50]}",
                    }
                ]
            return [
                {
                    "action": "install_app",
                    "params": {"package": target, "visible": False},
                    "description": f"تنزيل وتثبيت {target} على الجهاز",
                }
            ]

        any_open = _detect_generic_open_goal(goal)
        if any_open:
            return [
                {
                    "action": "open_any",
                    "params": {"target": any_open},
                    "description": f"فتح «{any_open}» على الجهاز",
                }
            ]

        if _detect_format_goal(goal):
            return [
                {
                    "action": "format_document",
                    "params": {"goal": goal},
                    "description": "تنسيق المستند الحالي احترافياً أمامك",
                }
            ]

        if _detect_troubleshoot_goal(goal):
            return [
                {
                    "action": "troubleshoot_and_fix",
                    "params": {"issue": goal},
                    "description": "تشخيص المشكلة على الكمبيوتر وإصلاحها تلقائياً والتحقق من النتيجة",
                }
            ]

        # Fast-path creative studio, deep research, and Office document automation
        low = goal.lower()
        norm = norm_goal
        has_search = any(
            k in norm
            for k in (
                "ابحث", "بحث", "دور", "google", "جوجل", "كروم", "كورم", "chrome",
                "search ", "look up", "find info", "cherche ", "chercher ",
                "busca ", "buscar ", "suche ", "suchen ", "google'da ara", "ara ",
            )
        )
        is_explicit_chrome_type = (
            "جوجل كروم" in norm or "google chrome" in low
        ) and not any(
            k in norm
            for k in ("مصادر", "مصدر", "بحث عميق", "فونت", "نسق", "تنسيق", "شكلها حلو", "تلت", "كذا موقع")
        )
        wants_paint = any(k in norm for k in ("الرسام", "mspaint")) or (
            "paint" in low and "photoshop" not in low and "فوتوشوب" not in norm
        )
        wants_photoshop = any(k in norm for k in ("فوتوشوب", "photoshop")) or (
            any(k in norm for k in ("صمم", "تصميم", "بوستر", "اعلان", "لوجو", "شعار", "كفر", "ثامبنيل"))
            and not any(k in norm for k in ("باوربوينت", "بوربوينت", "powerpoint", "سلايد", "شرائح", "برزنتيشن"))
        )
        wants_ppt = any(
            k in norm for k in ("باوربوينت", "بوربوينت", "powerpoint", "برزنتيشن", "عرض تقديمي", "سلايدات", "شرائح")
        )
        if any(k in low for k in ("excel", "اكسيل", "إكسيل", "جدول")) and not any(k in norm for k in ("وورد", "word", "تقرير", "صفحه", "ورقه", "ورقة")):
            app_key = "excel"
        elif any(k in low for k in ("word", "وورد", "ورد")):
            app_key = "word"
        else:
            app_key = ""

        wants_deep_research = any(
            k in norm
            for k in (
                "بحث عميق",
                "مصادر",
                "تلت مصادر",
                "ثلاث مصادر",
                "كذا موقع",
                "اكتر من موقع",
                "أكثر من موقع",
                "مواقع مختلفه",
                "مواقع كتير",
                "اقرا المواقع",
                "تصفح المواقع",
                "مراجع",
                "بمصادر",
                "بحث شامل",
                "دوري فيهم",
                "تدوري فيهم",
                "ابحث بعمق",
                "deep research",
            )
        ) or (
            has_search
            and not details["is_coding"]
            and not is_explicit_chrome_type
            and not any(k in norm for k in ("فوتوشوب", "photoshop", "excel", "اكسيل"))
        )

        # Direct explicit web-approved design/task navigation (`[WEB_APPROVED]` + URL)
        url_web_m = re.search(r"(https?://\S+)", goal)
        if "[WEB_APPROVED]" in goal and url_web_m:
            web_u = url_web_m.group(1).rstrip(".,;)]}")
            steps_web: list[dict[str, Any]] = [
                {
                    "action": "open_url",
                    "params": {"url": web_u},
                    "description": f"فتح الموقع الموافق عليه ({web_u[:42]}) في المتصفح",
                },
                {
                    "action": "wait",
                    "params": {"seconds": 2.5},
                    "description": "انتظار تحميل الموقع بالكامل أمامك",
                },
            ]
            has_ai_key = bool(
                getattr(settings, "gemini_api_key", "").strip()
                or getattr(settings, "groq_api_key", "").strip()
                or getattr(settings, "openrouter_api_key", "").strip()
                or getattr(settings, "ollama_enabled", False)
            )
            if has_ai_key:
                steps_web.append(
                    {
                        "action": "visual_loop",
                        "params": {"goal": goal},
                        "description": "التفاعل داخل الموقع بالماوس والكيبورد لتنفيذ المطلوب",
                    }
                )
            return steps_web

        wants_pdf_out = "[OUT_FORMAT:pdf]" in goal or (
            ("pdf" in low or "بي دي اف" in norm) and any(k in norm for k in ("بحث", "تقرير", "ملف", "دراسه", "دراسة", "صفحه", "ورقه"))
        )
        wants_chat_only = "[OUT_FORMAT:chat]" in goal
        dr_params: dict[str, Any] = {"query": goal}
        if details.get("target_pages"):
            dr_params["target_pages"] = details["target_pages"]
        if details.get("min_pages"):
            dr_params["min_pages"] = details["min_pages"]
        if details.get("font_size"):
            dr_params["font_size"] = details["font_size"]
        if details.get("include_images") is not None:
            dr_params["include_images"] = details["include_images"]
        if details.get("target_sources"):
            dr_params["sources_count"] = details["target_sources"]
        if details.get("exact_sources_limit"):
            dr_params["exact_sources_limit"] = details["exact_sources_limit"]
        if details.get("output_format"):
            dr_params["out_format"] = details["output_format"]

        if wants_deep_research or wants_pdf_out:
            if wants_chat_only:
                return [
                    {
                        "action": "deep_research",
                        "params": dr_params,
                        "description": "رحلة بحث عميق في مواقع متعددة وتلخيص النتيجة بالمصادر",
                    }
                ]
            if wants_pdf_out:
                steps_pdf = [
                    {
                        "action": "deep_research",
                        "params": dr_params,
                        "description": "رحلة بحث عميق عبر عدة مصادر ومواقع حقيقية",
                    },
                    {
                        "action": "pdf_design",
                        "params": {"topic": goal, "content": "{{LAST_RESEARCH}}", "reuse_research_file": True},
                        "description": "تصدير البحث المنسق في ملف PDF وفتحه قدامك",
                    },
                ]
                return steps_pdf
            if wants_ppt:
                return [
                    {
                        "action": "deep_research",
                        "params": dr_params,
                        "description": "إجراء بحث عميق عبر عدة مصادر موثوقة",
                    },
                    {
                        "action": "powerpoint_design",
                        "params": {"topic": goal, "content": "{{LAST_RESEARCH}}", "slides_count": 6},
                        "description": "تصميم عرض PowerPoint بالنتائج البحثية وفتحه قدامك",
                    },
                ]
            if app_key == "word" or any(
                k in norm
                for k in (
                    "وورد",
                    "word",
                    "مستند",
                    "تقرير",
                    "صفحه",
                    "صفحة",
                    "صفحات",
                    "ورقه",
                    "ورقة",
                    "ورقات",
                    "بحث كامل",
                    "دراسه",
                    "دراسة",
                    "مقال",
                    "فونت",
                    "ملف",
                )
            ):
                return [
                    {
                        "action": "deep_research",
                        "params": dr_params,
                        "description": "رحلة بحث عميق عبر عدة مصادر ومواقع حقيقية",
                    },
                    {
                        "action": "word_design",
                        "params": {"topic": goal, "content": "{{LAST_RESEARCH}}", "reuse_research_file": True, "font_size": details.get("font_size")},
                        "description": "كتابة وتنسيق النتائج والمصادر جوه Microsoft Word",
                    },
                ]
            return [
                {
                    "action": "deep_research",
                    "params": dr_params,
                    "description": "إجراء بحث عميق متعدد المصادر وصياغة تقرير موثق",
                }
            ]

        if wants_paint and any(k in norm for k in ("ارسم", "رسم", "draw", "شكل", "دايره", "بيت", "مربع", "paint")):
            paint_steps = [
                {
                    "action": "paint_draw",
                    "params": {"goal": goal, "save_path": details["paths"][0] if details.get("paths") else ""},
                    "description": "فتح Microsoft Paint والرسم خطوة بخطوة بالماوس",
                }
            ]
            if details.get("paths") and details.get("requires_verification"):
                paint_steps.append(
                    {
                        "action": "verify_file",
                        "params": {"path": details["paths"][0]},
                        "description": f"التحقق من حفظ الرسم في {details['paths'][0]}",
                    }
                )
            return paint_steps

        if not wants_photoshop and not wants_paint and (
            details.get("is_image_gen")
            or any(
                k in norm
                for k in (
                    "اعملي صوره", "اعمليلي صوره", "اعملي لي صوره", "اعمل صوره", "اعمل لي صوره",
                    "عايز صوره", "عايزة صوره", "عايزه صوره", "هات صوره", "ارسم صوره", "ارسمي صوره",
                    "ارسملي صوره", "ارسميلي", "صورلي", "ولد صوره", "generate image", "create image",
                    "generate an image", "make an image", "draw an image",
                )
            )
        ):
            img_steps: list[dict[str, Any]] = [
                {
                    "action": "generate_image",
                    "params": {
                        "prompt": goal,
                        "output_path": details["paths"][0] if details.get("paths") else "",
                        "visible": True,
                    },
                    "description": "توليد صورة عالية الجودة بالذكاء الاصطناعي وفتحها",
                }
            ]
            if details.get("paths") and details.get("requires_verification"):
                img_steps.append(
                    {
                        "action": "verify_file",
                        "params": {"path": details["paths"][0]},
                        "description": f"التحقق من حفظ الصورة في {details['paths'][0]}",
                    }
                )
            return img_steps

        if wants_photoshop and not has_search:
            return [
                {
                    "action": "photoshop_design",
                    "params": {"goal": goal},
                    "description": "فتح Adobe Photoshop وتنفيذ التصميم بطبقات حية قدامك",
                }
            ]

        if wants_ppt:
            # Automatically research topic in Chrome first, then design the PowerPoint presentation!
            clean_ppt_topic = re.sub(
                r"(?:اعملي?|اعمل|صممي?|صمم|جهزي?|جهز|لي|برزنتيشن|عرض تقديمي|باوربوينت|بوربوينت|powerpoint|عن)\s*",
                " ",
                goal,
                flags=re.I,
            ).strip()
            if len(clean_ppt_topic) >= 3:
                return [
                    {
                        "action": "deep_research",
                        "params": {"query": clean_ppt_topic},
                        "description": f"فتح Chrome والبحث عن «{clean_ppt_topic[:35]}» وتجميع المادة العلمية",
                    },
                    {
                        "action": "powerpoint_design",
                        "params": {"topic": goal, "content": "{{LAST_RESEARCH}}", "slides_count": 6},
                        "description": "فتح PowerPoint وتصميم العرض التقديمي بالمحتوى والنتائج",
                    },
                ]
            return [
                {
                    "action": "powerpoint_design",
                    "params": {"topic": goal, "slides_count": 6},
                    "description": "تصميم عرض PowerPoint احترافي وفتحه قدامك",
                }
            ]

        # Direct Word writing & styling (no Start-Screen freeze; uses live Word COM + font/RTL styling)
        wants_doc_build = (
            app_key == "word"
            and not has_search
            and not any(k in norm for k in ("الصفحه المفتوحه", "المكان ده", "اكتب هنا"))
            and any(k in norm for k in ("مستند", "تقرير", "ملف", "ابني", "انشئ", "صمم", "اعمل", "اكتب", "فونت", "نسق", "صفحه", "صفحة"))
        )
        if wants_doc_build:
            return [
                {
                    "action": "word_design",
                    "params": {"topic": goal, "font_size": details.get("font_size")},
                    "description": "كتابة وتنسيق مستند Word احترافي وفتحه قدامك",
                }
            ]

        wants_excel_build = (
            app_key == "excel"
            and not details.get("is_coding")
            and any(k in norm for k in ("شيت", "جدول", "ملف", "واردات", "صادرات", "مبيعات", "احصائيات", "بيانات", "اسعار", "تقرير", "sheet", "workbook", "table", "acmel", "اعمل", "اعملي", "جهز", "صمم"))
        )
        if wants_excel_build:
            if wants_deep_research:
                return [
                    {
                        "action": "deep_research",
                        "params": dr_params,
                        "description": "البحث عن بيانات حقيقية حديثة لبناء ملف الإكسيل",
                    },
                    {
                        "action": "excel_design",
                        "params": {"topic": goal, "content": "{{LAST_RESEARCH}}", "visible": True},
                        "description": "إنشاء شيت Excel احترافي منسق بالبيانات والمعادلات والرسوم البيانية",
                    },
                ]
            return [
                {
                    "action": "excel_design",
                    "params": {"topic": goal, "content": "", "visible": True},
                    "description": "بحث وتجهيز شيت Excel احترافي متعدد الجداول والمعادلات وفتحه قدامك",
                }
            ]

        # Ask LLM to synthesize multi-step plan OR hand off interactive GUI goals to visual_loop
        privacy = check_screen_privacy(settings)
        snapshot = (
            capture_active_screen(privacy.active_process, privacy.window_title)
            if privacy.allowed
            else None
        )
        open_wins = list_visible_windows(8)
        ui_ctx = await get_ui_context_summary(10)
        learning_ctx = self._get_learning_context(goal, max_chars=700)
        win_ctx = f"\nالنوافذ المفتوحة حالياً: {', '.join(open_wins)}" if open_wins else ""
        if ui_ctx:
            win_ctx += f"\nعناصر التحكم الظاهرة على الشاشة: {ui_ctx}"
        if learning_ctx:
            win_ctx += f"\n{learning_ctx}"
        details_ctx = ""
        if details["clauses"] or details["paths"] or details["quoted_texts"]:
            details_ctx = (
                f"\nتفاصيل مستخرجة من الطلب يجب تنفيذها كلها بدقة:\n"
                f"- الخطوات المطلوبة: {json.dumps(details['clauses'], ensure_ascii=False)}\n"
                f"- مسارات محددة: {json.dumps(details['paths'], ensure_ascii=False)}\n"
                f"- نصوص حرفية مطلوبة: {json.dumps(details['quoted_texts'], ensure_ascii=False)}\n"
                f"- يتطلب تحققاً نهائياً: {details['requires_verification']}\n"
            )
        planner_prompt = (
            "حوّل طلب المستخدم التالي إلى خطة خطوات JSON صالحة فقط بدون أي نص إضافي خارج JSON.\n"
            "الأوامر المتاحة:\n"
            '- {"action": "visual_loop", "params": {"goal": "..."}, "description": "استخدمه فقط لو المهمة تحتاج تفاعل بصري متكرر خطوة بخطوة مع واجهة تطبيق/فوتوشوب/متصفح/لعبة/ماوس وكيبورد على الشاشة"}\n'
            '- {"action": "coding_loop", "params": {"goal": "..."}, "description": "وكيل هندسة برمجيات متكامل (بحث في المشروع -> قراءة كود -> تعديل -> تشغيل اختبارات/py_compile -> تحقق)"}\n'
            '- {"action": "generate_image", "params": {"prompt": "...", "output_path": "", "visible": true}, "description": "توليد صورة بالذكاء الاصطناعي وحفظها وفتحها فوراً"}\n'
            '- {"action": "paint_draw", "params": {"goal": "...", "save_path": ""}, "description": "فتح Microsoft Paint والرسم بالماوس وحفظ الملف"}\n'
            '- {"action": "game_key_hold", "params": {"key": "w|space|shift|enter|up|...", "duration_sec": 0.4}, "description": "إدخال أوامر ألعاب وبرامج DirectInput (ضغط أو مسك زر فعلي لمدة محددة)"}\n'
            '- {"action": "game_mouse_move", "params": {"dx": 150, "dy": -30}, "description": "تحريك نسبي للكاميرا أو الماوس جوه الألعاب"}\n'
            '- {"action": "photoshop_design", "params": {"goal": "..."}, "description": "تصميم متكامل بطبقات حية داخل Adobe Photoshop"}\n'
            '- {"action": "powerpoint_design", "params": {"topic": "...", "slides_count": 6}, "description": "بناء وفتح عرض PowerPoint احترافي"}\n'
            '- {"action": "word_design", "params": {"topic": "..."}, "description": "بناء وفتح مستند Word احترافي"}\n'
            '- {"action": "excel_design", "params": {"topic": "...", "content": "..."}, "description": "إنشاء وفتح ملف Excel منسق (.xlsx)"}\n'
            '- {"action": "pdf_design", "params": {"topic": "...", "content": "..."}, "description": "إنشاء وفتح ملف PDF منسق"}\n'
            '- {"action": "deep_research", "params": {"query": "...", "target_pages": 10, "continue_from": "", "extend_pages": null}, "description": "بحث عميق عبر عدة مصادر حقيقية وكتابة تقرير موثق حتى 300 صفحة مع إمكانية استكمال ملف سابق"}\n'
            '- {"action": "continue_document", "params": {"existing_path": "", "hint": "", "instruction": "...", "extend_pages": null}, "description": "استكمال ملف أو بحث سابق وإضافة فصول وصفحات جديدة دون مسح المحتوى الأصلي"}\n'
            '- {"action": "format_document", "params": {"goal": "..."}, "description": "تنسيق مستند Word المفتوح أو المحدد (فونت/محاذاة/عناوين/جداول)"}\n'
            '- {"action": "chrome_google_search", "params": {"query": "..."}, "description": "فتح Google Chrome والبحث واستخلاص النتائج"}\n'
            '- {"action": "open_any", "params": {"target": "..."}, "description": "فتح أي برنامج أو مجلد أو ملف"}\n'
            '- {"action": "focus_window", "params": {"title": "..."}, "description": "إبراز نافذة مفتوحة للمقدمة"}\n'
            '- {"action": "open_or_fallback_app", "params": {"app": "word|excel|powerpoint|photoshop|illustrator|vscode|paint|chrome|edge|notepad|libreoffice|powershell|cmd|explorer"}, "description": "..."}\n'
            '- {"action": "click_ui_control", "params": {"keywords": ["..."]}, "description": "النقر على زر أو عنصر واجهة عبر UI Automation"}\n'
            '- {"action": "type_into_ui_control", "params": {"keywords": ["..."], "text": "...", "enter": false}, "description": "تحديد حقل كتابة بالواجهة والكتابة فيه"}\n'
            '- {"action": "download_file", "params": {"url": "https://...", "filename": ""}, "description": "تنزيل ملف من رابط إلى Downloads"}\n'
            '- {"action": "install_app", "params": {"package": "اسم البرنامج", "visible": false}, "description": "تنزيل وتثبيت برنامج عبر winget"}\n'
            '- {"action": "camera_capture", "params": {"prompt": "..."}, "description": "التقاط صورة بالكاميرا"}\n'
            '- {"action": "open_url", "params": {"url": "https://..."}, "description": "..."}\n'
            '- {"action": "wait", "params": {"seconds": 2.5}, "description": "..."}\n'
            '- {"action": "type_text", "params": {"text": "... (أو {{LAST_RESEARCH}} للكتابة من نتيجة البحث)"}, "description": "..."}\n'
            '- {"action": "type_table", "params": {"rows": [["col1","col2"],["a","b"]]}, "description": "..."}\n'
            '- {"action": "press_keys", "params": {"keys": ["enter"]}, "description": "..."}\n'
            '- {"action": "mouse_move", "params": {"x": 500, "y": 400, "coord_space": "norm1000"}, "description": "..."}\n'
            '- {"action": "mouse_click", "params": {"x": 500, "y": 400, "button": "left", "clicks": 1, "coord_space": "norm1000"}, "description": "..."}\n'
            '- {"action": "mouse_drag", "params": {"x1": 200, "y1": 300, "x2": 700, "y2": 600, "coord_space": "norm1000"}, "description": "..."}\n'
            '- {"action": "mouse_scroll", "params": {"x": 500, "y": 500, "clicks": -4, "coord_space": "norm1000"}, "description": "..."}\n'
            '- {"action": "run_powershell", "params": {"command": "...", "visible": false}, "description": "تشغيل أمر PowerShell لتحكم كامل في النظام والملفات والإعدادات"}\n'
            '- {"action": "troubleshoot_and_fix", "params": {"issue": "..."}, "description": "تشخيص أي مشكلة في الكمبيوتر أو الويندوز أو الشبكة أو الصوت أو الأداء وإصلاحها تلقائياً"}\n'
            '- {"action": "code_search", "params": {"path": "...", "query": "..."}, "description": "بحث داخل ملفات الكود"}\n'
            '- {"action": "code_inspect", "params": {"path": "...", "start_line": 1, "end_line": 160}, "description": "قراءة ملف كود بأرقام الأسطر والدوال"}\n'
            '- {"action": "code_patch", "params": {"path": "...", "old": "...", "new": "..."}, "description": "تعديل ملف كود مع فحص Syntax"}\n'
            '- {"action": "code_multi_edit", "params": {"edits": [{"path": "...", "old": "...", "new": "..."}]}, "description": "تعديل عدة ملفات ذرياً"}\n'
            '- {"action": "code_run_tests", "params": {"path": "...", "runner": "pytest|py_compile|tsc|vitest"}, "description": "تشغيل الاختبارات أو فحص الصياغة"}\n'
            '- {"action": "learn_skill", "params": {"name": "...", "kind": "workflow|python_playbook", "triggers": ["..."], "definition": {...}}, "description": "تعلم وحفظ مهارة جديدة"}\n'
            '- {"action": "run_learned_skill", "params": {"skill": "...", "args": {}}, "description": "تشغيل مهارة مكتسبة مسبقاً"}\n'
            '- {"action": "verify_file", "params": {"path": "...", "contains": ""}, "description": "التحقق الحقيقي من وجود الملف ومحتواه على القرص"}\n'
            '- {"action": "verify_window", "params": {"title": "..."}, "description": "التحقق من أن نافذة التطبيق مفتوحة وظاهرة"}\n'
            '- {"action": "verify_command", "params": {"command": "...", "contains": ""}, "description": "التحقق من حالة النظام بأمر PowerShell"}\n'
            '- {"action": "run_skill", "params": {"skill_id": "...", "args": {"input": "..."}}, "description": f"تشغيل أي مهارة من الـ {self.skills.count} مهارة المتاحة"}\n'
            '- {"action": "read_file", "params": {"path": "..."}, "description": "..."}\n'
            '- {"action": "list_dir", "params": {"path": "..."}, "description": "..."}\n'
            '- {"action": "write_file", "params": {"path": "...", "content": "..."}, "description": "..."}\n'
            '- {"action": "move_file", "params": {"src": "...", "dst": "..."}, "description": "..."}\n'
            '- {"action": "delete_file", "params": {"path": "..."}, "description": "..."}\n'
            "قواعد مهمة:\n"
            "1. نفّذ كل جزء في طلب المستخدم بالتفصيل المحدد (التطبيق، النص، مسار الحفظ، وخطوة التحقق verify_file/verify_window في النهاية عند الطلب).\n"
            "2. لو طلب فتح كروم والبحث والكتابة في Word مباشرة، حط chrome_google_search وبعدها open_or_fallback_app لـ word وبعدها wait وبعدها enter وبعدها type_text بمحتوى {{LAST_RESEARCH}}.\n"
            "3. لو المهمة تعديل/تصليح كود غير محدد الأسطر، استخدم coding_loop أو code_search -> code_inspect -> code_patch -> code_run_tests.\n"
            "4. ممنوع تخمين إحداثيات ماوس عشوائية لشيء مش ظاهر؛ استخدم click_ui_control أو visual_loop.\n"
            "5. [GROUNDED_HONESTY & ZERO_HALLUCINATION]: اعتمد فقط على النوافذ المفتوحة، وعناصر الواجهة المرصودة، والمسارات الحقيقية المذكورة في الطلب أو الملتقطة فعلياً من الشاشة/الأدوات؛ ممنوع تماماً اختراع مسارات ملفات أو أسماء برامج/أدوات أو نصوص شاشة غير مؤكدة أو افتراض نجاح خطوة بدون أداة تحقق حقيقية (verify_file / verify_window / verify_command / code_run_tests).\n"
            "6. لو المهمة تحتاج قراءة ملف/مجلد أو فحص حالة حية غير ظاهرة قدامك، خطط لخطوة فحص حقيقية أولاً (read_file / list_dir / code_search / verify_command / run_powershell / visual_loop) ولا تملأ الخطوات ببيانات مخترعة.\n"
            f"7. [MULTILINGUAL EXECUTION]: افهم الهدف بأي لغة عالمية (Arabic, English, French, German, Spanish, Turkish, etc.) وخطط لتنفيذه فعلياً بدون رفض. اكتب حقل description بنفس لغة المستخدم ({_LANG_LABELS.get(resolve_reply_language(goal)[0], 'ar')}).\n"
            f"{win_ctx}{details_ctx}\nالهدف: {goal}\n"
            "أعد مصفوفة JSON فقط: [ ... ]"
        )
        reply = await self.router.generate(
            planner_prompt, settings=settings, screen=snapshot, speed_override="deep"
        )
        valid_actions = {
            "visual_loop", "coding_loop", "generate_image", "generate_video", "paint_draw", "game_key_hold", "game_mouse_move",
            "photoshop_design", "powerpoint_design", "word_design", "excel_design", "pdf_design", "deep_research", "continue_document",
            "format_document", "chrome_google_search", "open_any", "open_last_artifact", "type_active_doc", "app_integrate", "focus_window",
            "open_or_fallback_app", "download_file", "install_app", "camera_capture",
            "open_url", "wait", "type_text", "type_table", "press_keys", "mouse_move",
            "mouse_click", "mouse_move_click", "mouse_drag", "mouse_scroll",
            "click_ui_control", "type_into_ui_control", "run_powershell", "troubleshoot_and_fix",
            "read_file", "list_dir", "write_file", "move_file", "delete_file", "run_skill",
            "code_search", "code_inspect", "code_patch", "code_multi_edit", "code_run_tests",
            "learn_skill", "run_learned_skill", "verify_file", "verify_window", "verify_command",
        }
        match = re.search(r"\[[\s\S]*\]", reply.text)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, list) and parsed:
                    filtered_parsed = [
                        s for s in parsed
                        if isinstance(s, dict) and str(s.get("action", "")).lower() in valid_actions
                    ]
                    if filtered_parsed:
                        valid = True
                        if has_search and app_key:
                            p_actions = {str(s.get("action", "")).lower() for s in filtered_parsed}
                            has_app_open = any(
                                s.get("action") == "open_or_fallback_app"
                                and str((s.get("params") or {}).get("app", "")).lower() == app_key
                                for s in filtered_parsed
                            )
                            valid = (
                                ("chrome_google_search" in p_actions or "open_url" in p_actions)
                                and has_app_open
                                and ("type_text" in p_actions or "type_table" in p_actions)
                            )
                        elif has_search and not details.get("is_coding"):
                            p_actions = {str(s.get("action", "")).lower() for s in filtered_parsed}
                            valid = "chrome_google_search" in p_actions or "open_url" in p_actions or "deep_research" in p_actions
                        if valid:
                            return filtered_parsed[:20]
            except Exception:
                pass

        # Deterministic multi-clause decomposer before generic fallback
        multi_steps = self._synthesize_deterministic_multi_clause_plan(goal, details)
        if multi_steps:
            return multi_steps

        # Deterministic fallbacks for Search -> Word or direct App drafting
        if has_search and app_key:
            return [
                {
                    "action": "chrome_google_search",
                    "params": {"query": goal},
                    "description": "فتح Google Chrome والبحث في جوجل أمامك",
                },
                {
                    "action": "open_or_fallback_app",
                    "params": {"app": app_key},
                    "description": f"فتح {APP_CATALOG.get(app_key, {}).get('display', app_key)} أمامك",
                },
                {"action": "wait", "params": {"seconds": 3.0}, "description": "انتظار فتح البرنامج"},
                {
                    "action": "click_ui_control",
                    "params": {"keywords": ["مستند فارغ", "Blank document", "مصنف فارغ", "Blank workbook"]},
                    "description": "اختيار مستند فارغ وتجهيز الصفحة",
                },
                {
                    "action": "press_keys",
                    "params": {"keys": ["enter"]},
                    "description": "فتح مستند جديد",
                },
                {"action": "wait", "params": {"seconds": 0.9}, "description": "تجهيز صفحة الكتابة"},
                {
                    "action": "type_text",
                    "params": {"text": "{{LAST_RESEARCH}}"},
                    "description": "كتابة نتائج البحث في المستند قدامك",
                },
            ]
        if has_search:
            return [
                {
                    "action": "chrome_google_search",
                    "params": {"query": goal},
                    "description": "فتح Google Chrome والبحث في جوجل أمامك",
                }
            ]
        if app_key:
            return [
                {
                    "action": "open_or_fallback_app",
                    "params": {"app": app_key},
                    "description": f"فتح {app_key} أمامك",
                },
                {"action": "wait", "params": {"seconds": 3.0}, "description": "انتظار فتح البرنامج"},
                {
                    "action": "click_ui_control",
                    "params": {"keywords": ["مستند فارغ", "Blank document", "مصنف فارغ", "Blank workbook"]},
                    "description": "اختيار مستند فارغ وتجهيز الصفحة",
                },
                {
                    "action": "press_keys",
                    "params": {"keys": ["enter"]},
                    "description": "فتح مستند جديد",
                },
                {"action": "wait", "params": {"seconds": 1.0}, "description": "تجهيز الصفحة"},
                {
                    "action": "type_text",
                    "params": {"text": goal},
                    "description": "الكتابة أمامك في التطبيق",
                },
            ]
        has_any_ai = bool(
            getattr(settings, "gemini_api_key", "").strip()
            or getattr(settings, "groq_api_key", "").strip()
            or getattr(settings, "openrouter_api_key", "").strip()
            or getattr(settings, "ollama_enabled", False)
        )
        if details.get("is_coding"):
            return [
                {
                    "action": "coding_loop",
                    "params": {"goal": goal},
                    "description": f"بدء وكيل البرمجة الهندسي لتنفيذ «{goal[:42]}»",
                }
            ]
        if has_any_ai:
            return [
                {
                    "action": "visual_loop",
                    "params": {"goal": goal},
                    "description": f"بدء وكيل الرؤية والتفكير الحي لتنفيذ «{goal[:42]}»",
                }
            ]
        return []

    async def _run_single_step(
        self, action: str, params: dict[str, Any], settings: SoonySettings
    ) -> str:
        if action == "open_or_fallback_app":
            app_key = str(params.get("app", "")).lower().strip()
            exe_path = find_installed_app(app_key)
            if exe_path:
                if app_key == "word" and "winword" in exe_path.lower():
                    # /w starts a fresh blank editable document directly, bypassing the Start Screen freeze
                    subprocess.Popen([exe_path, "/w"], shell=False)
                elif sys.platform == "win32" and hasattr(os, "startfile"):
                    os.startfile(exe_path)
                else:
                    subprocess.Popen([exe_path], shell=False)
                await asyncio.sleep(0.55)
                await focus_window(app_key)
                try:
                    from agent.human_input import human_hover_sync, _screen_bounds

                    sw, sh = _screen_bounds()
                    await asyncio.to_thread(human_hover_sync, sw // 2, sh // 2, pause_sec=0.14, duration=0.45)
                except Exception:
                    await asyncio.to_thread(_glide_to_focused_window_sync)
                return f"تم فتح {app_key} ({exe_path})"

            entry = APP_CATALOG.get(app_key, {})
            winget_id = entry.get("winget_id", "")
            web_name = entry.get("web_fallback_name", "Google Sheets / Docs")
            web_url = entry.get("web_fallback_url", "https://docs.new")

            if winget_id:
                install_ok = await self.safety.request_confirmation(
                    action_type="install_app",
                    summary=f"تطبيق {entry.get('display', app_key)} غير مثبت — هل تثبته الآن؟",
                    detail=f"اضغط Enter للتثبيت عبر winget ({winget_id})، أو Esc لاختيار البديل على المتصفح ({web_name}).",
                )
                if install_ok:
                    subprocess.Popen(["winget", "install", "--id", winget_id, "-e"], shell=False)
                    return f"بدأ تثبيت {app_key}"

            if web_url:
                use_web = await self.safety.request_confirmation(
                    action_type="open_url",
                    summary=f"ممكن نستخدم {web_name} في المتصفح بدل التطبيق — أفتحه قدامك؟",
                    detail=f"سيتم فتح {web_url} في المتصفح والبدء في الكتابة أمامك.",
                )
                if use_web:
                    webbrowser.open(web_url)
                    return f"تم فتح البديل السحابي: {web_url}"
            return "تم التخطي بناءً على اختيارك"

        if action == "chrome_google_search":
            raw_q = str(params.get("query") or self._current_goal or "")
            q_analysis = await analyze_and_craft_search_query(raw_q, settings=settings, router=self.router)
            clean_q = str(q_analysis.get("search_query") or "").strip()
            target_lang = str(q_analysis.get("target_lang") or "ar")
            if not clean_q:
                clean_q = re.sub(
                    r"(?:ادخلي?|افتحي?|شغلي?|على|في|جوجل كروم|جوجل كورم|كروم|جوجل|واكتبي?ه?|في وورد|في الورد|في word|اعمل بحث عن|ابحثي? عن|دوري? على|"
                    r"open\s+google\s+chrome\s+(?:and\s+)?|open\s+chrome\s+(?:and\s+)?|search\s+google\s+for\s+|search\s+for\s+|google\s+search\s+|"
                    r"ouvre\s+chrome\s+(?:et\s+)?|cherche\s+sur\s+google\s+|abre\s+chrome\s+(?:y\s+)?|busca\s+en\s+google\s+)\s*",
                    " ",
                    raw_q,
                    flags=re.I,
                )
                clean_q = re.sub(r"\s+", " ", clean_q).strip() or raw_q.strip()

            # 1) Live visible Google Chrome CDP typing, Enter & DOM snippet extraction
            cdp_res = await chrome_visible_google_search(clean_q, data_dir=get_data_dir())
            if not cdp_res.get("ok"):
                search_url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(clean_q)
                chrome_exe = find_installed_app("chrome") or find_installed_app("edge")
                if chrome_exe:
                    subprocess.Popen([chrome_exe, "--new-window", search_url], shell=False)
                else:
                    webbrowser.open(search_url)
                try:
                    import pyautogui

                    sw, sh = pyautogui.size()
                    await asyncio.to_thread(pyautogui.moveTo, int(sw * 0.48), int(sh * 0.36), 0.45)
                except Exception:
                    pass

            # 2) Fuse live Chrome DOM results with deep web research summary in user's target language
            ws_res = await web_search_and_fact_check(
                raw_q or clean_q,
                settings=settings,
                router=self.router,
                hub=self.hub,
                fact_check=False,
            )
            dom_text = str(cdp_res.get("summary_text") or "").strip()
            answer = str(ws_res.get("answer") or "").strip()
            self._last_research_text = (answer or dom_text).strip()
            if dom_text and answer and len(answer) < 280:
                if target_lang == "ar":
                    self._last_research_text = f"{answer}\n\nأبرز نتائج Chrome الحية:\n{dom_text[:900]}"
                else:
                    self._last_research_text = f"{answer}\n\nTop live Chrome results:\n{dom_text[:900]}"
            if target_lang != "ar":
                mode_note = "via Chrome CDP" if cdp_res.get("ok") else "via Chrome"
                if not self._last_research_text:
                    return f"Opened Google search {mode_note} for '{clean_q}', but could not extract a verified text summary."
                return f"Searched {mode_note} for '{clean_q}': {self._last_research_text}"
            mode_note = "عبر Chrome CDP المباشر" if cdp_res.get("ok") else "عبر Chrome"
            if not self._last_research_text:
                return f"تم فتح البحث {mode_note} عن «{clean_q}» لكن تعذر استخلاص ملخص نصي مؤكد من النتائج."
            return f"تم البحث {mode_note} عن «{clean_q}» وتجميع الملخص ({len(self._last_research_text)} حرف)"

        if action == "click_ui_control":
            kw = params.get("keywords") or [str(params.get("name") or "")]
            if isinstance(kw, str):
                kw = [kw]
            kw_clean = [str(k) for k in kw if str(k).strip()]
            ctypes_f = tuple(str(c) for c in (params.get("control_types") or ()))
            win_q = str(params.get("window_query") or "").strip()
            try:
                cc_res = await click_control(
                    kw_clean,
                    control_types=ctypes_f,
                    window_query=win_q,
                    prefer_uia_invoke=bool(params.get("prefer_uia_invoke", True)),
                    verify=True,
                )
                if cc_res.get("ok"):
                    return str(cc_res.get("text") or f"تم الضغط على العنصر «{cc_res.get('name', kw_clean[0])}»")
            except Exception:
                pass
            pos = await find_control_center(kw_clean, control_types=ctypes_f)
            if pos:
                await asyncio.to_thread(_mouse_glide_and_act_sync, pos[0], pos[1], clicks=1, duration=0.4)
                return f"تم النقر على العنصر ({pos[0]}, {pos[1]})"
            return "تعذر العثور على العنصر المطلوب بالاسم على الشاشة"

        if action == "open_last_artifact":
            kind_req = str(params.get("kind") or "all").strip().lower()
            found_p = self._find_latest_artifact(kind=kind_req, outputs_dir=getattr(settings, "outputs_dir", None))
            if not found_p or not Path(found_p).exists():
                return "ملقيتش ملف منشأ مؤخراً أفتحهولك — جرب نعمل ملف أو صورة أو فيديو الأول."
            self._last_output_path = found_p
            if sys.platform == "win32" and hasattr(os, "startfile"):
                try:
                    os.startfile(found_p)
                    await asyncio.sleep(0.5)
                    await asyncio.to_thread(_glide_to_focused_window_sync)
                except Exception as exc:
                    return f"لقيت الملف لكن تعذر فتحه ({exc}): {found_p}"
            return f"فتحتلك آخر ملف قدامك دلوقتي:\n{found_p}"

        if action == "type_active_doc":
            raw_goal = str(params.get("goal") or self._current_goal or "").strip()
            lit_text = str(params.get("text") or "").strip()
            font_sz = params.get("font_size")
            if not lit_text:
                stripped = re.sub(
                    r"^(?:اكتب(?:ي|لي)?|اكتبي?\s+في|حط(?:ي)?)\s+(?:في\s+)?(?:الصفح[ةه]\s+(?:الفاضي[ةه]|المفتوح[ةه])\s*(?:دي|ده|هذه)?|المستند\s+المفتوح|هنا)\s*[:\-]?\s*",
                    "",
                    raw_goal,
                    flags=re.I,
                ).strip()
                if stripped and any(k in _normalize_ar(stripped) for k in ("مقال", "تقرير", "فقره", "ملخص", "عن ", "حول ", "write about", "draft ")):
                    try:
                        gen_r = await self.router.generate(
                            f"اكتب نصاً احترافياً منسقاً جاهزاً للكتابة مباشرة داخل المستند المفتوح حول:\n{stripped}\nأعد النص المطلوب فقط بدون مقدمات، والتزم بالحقائق المؤكدة دون اختراع أرقام أو روابط أو مراجع وهمية.",
                            settings=settings,
                            speed_override="fast",
                        )
                        if gen_r and str(gen_r.text or "").strip():
                            lit_text = str(gen_r.text).strip()
                    except Exception:
                        lit_text = stripped
                else:
                    lit_text = stripped or raw_goal
            tres = await type_into_active_document(
                lit_text,
                font_size=float(font_sz) if font_sz else None,
            )
            if not tres.get("ok"):
                raise RuntimeError(str(tres.get("text") or "تعذر الكتابة داخل المستند المفتوح"))
            return str(tres.get("text") or "تمت الكتابة داخل الصفحة المفتوحة أمامك")

        if action == "generate_video":
            v_prompt = str(params.get("prompt") or params.get("goal") or self._current_goal or "").strip()
            dur = int(params.get("duration_sec") or 8)
            editor_app = str(params.get("editor_app") or "").strip()
            vres = await generate_video_file(
                v_prompt,
                settings=settings,
                hub=self.hub,
                router=self.router,
                duration_sec=dur,
                open_visible=bool(params.get("visible", True)),
                editor_app=editor_app,
            )
            vpath = str(vres.get("path") or "")
            if vpath:
                self._last_output_path = vpath
                self._record_media_artifact(
                    "video",
                    vpath,
                    title=v_prompt[:80],
                    prompt=v_prompt,
                    metadata={"provider": vres.get("provider", ""), "duration_sec": vres.get("duration_sec", dur)},
                )
            if not vres.get("ok") or not vpath or not Path(vpath).exists():
                raise RuntimeError(str(vres.get("text") or "تعذر توليد الفيديو"))
            return str(vres.get("text") or f"تم إنشاء الفيديو وحفظه في {vpath}")

        if action == "app_integrate":
            from agent.app_catalog import integrate_with_app

            db_conn, should_close = self._resolve_db()
            try:
                ires = await integrate_with_app(
                    str(params.get("app") or params.get("name") or ""),
                    action=str(params.get("op") or params.get("mode") or "launch_and_focus"),
                    payload=str(params.get("payload") or params.get("text") or ""),
                    target_path=str(params.get("path") or ""),
                    db=db_conn,
                    settings=settings,
                )
            finally:
                if should_close and db_conn is not None:
                    db_conn.close()
            if not ires.get("ok"):
                raise RuntimeError(str(ires.get("text") or "تعذر التكامل مع التطبيق"))
            return str(ires.get("text") or "تم التكامل مع التطبيق بنجاح")

        if action == "type_into_ui_control":
            kw = params.get("keywords") or [str(params.get("name") or "")]
            if isinstance(kw, str):
                kw = [kw]
            pos = await find_control_center([str(k) for k in kw if str(k).strip()])
            if not pos:
                return "تعذر العثور على حقل الكتابة بالاسم على الشاشة"
            await asyncio.to_thread(_mouse_glide_and_act_sync, pos[0], pos[1], clicks=1, duration=0.38)
            await asyncio.sleep(0.15)
            if params.get("replace"):
                import pyautogui

                await asyncio.to_thread(pyautogui.hotkey, "ctrl", "a")
                await asyncio.sleep(0.05)
            txt = str(params.get("text") or "")
            if "{{LAST_RESEARCH}}" in txt:
                txt = txt.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            await asyncio.to_thread(_paste_unicode_sync, txt)
            if params.get("enter"):
                import pyautogui

                await asyncio.to_thread(pyautogui.press, "enter")
            return f"تمت الكتابة داخل العنصر ({pos[0]}, {pos[1]})"

        if action == "open_url":
            url = str(params.get("url", ""))
            if url.startswith(("http://", "https://")):
                webbrowser.open(url)
                await asyncio.sleep(0.55)
                await focus_window("Chrome", maximize=True)
                await asyncio.to_thread(_glide_to_focused_window_sync)
                return f"تم فتح {url}"
            return "رابط غير صالح"

        if action == "wait":
            secs = min(10.0, max(0.2, float(params.get("seconds", 1.5))))
            await asyncio.sleep(secs)
            return f"انتظار {secs}s"

        if action == "type_text":
            txt = str(params.get("text", ""))
            if "{{LAST_RESEARCH}}" in txt:
                txt = txt.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            if not txt.strip() and self._last_research_text:
                txt = self._last_research_text
            await asyncio.to_thread(_paste_unicode_sync, txt)
            if params.get("enter"):
                import pyautogui

                await asyncio.to_thread(pyautogui.press, "enter")
            return "تمت الكتابة"

        if action == "type_table":
            rows = params.get("rows", [])
            if isinstance(rows, list):
                await asyncio.to_thread(_type_rows_into_sheet_sync, rows)
                return f"تمت كتابة {len(rows)} صفوف"
            return "بيانات غير صالحة"

        if action == "press_keys":
            import pyautogui

            keys = params.get("keys", [])
            if isinstance(keys, str):
                keys = [k.strip() for k in re.split(r"[+\s]+", keys) if k.strip()]
            if isinstance(keys, list) and keys:
                if len(keys) > 1:
                    await asyncio.to_thread(pyautogui.hotkey, *[str(k).lower() for k in keys])
                else:
                    await asyncio.to_thread(pyautogui.press, str(keys[0]).lower())
                return f"ضغط {keys}"
            return "لا توجد مفاتيح"

        if action == "focus_window":
            title_q = str(params.get("title") or params.get("app") or "").strip()
            matched_win = await focus_window(title_q, maximize=bool(params.get("maximize", False)))
            return f"تم إظهار النافذة: {matched_win}" if matched_win else f"ملقيتش نافذة مطابقة لـ {title_q}"

        if action == "mouse_move":
            px, py = _resolve_screen_xy(params.get("x", 0), params.get("y", 0), str(params.get("coord_space", "pixel")))
            await asyncio.to_thread(_mouse_glide_and_act_sync, px, py, clicks=0)
            return f"تم تحريك الماوس إلى ({px}, {py})"

        if action in {"mouse_move_click", "mouse_click"}:
            px, py = _resolve_screen_xy(params.get("x", 0), params.get("y", 0), str(params.get("coord_space", "pixel")))
            do_click = bool(params.get("click", True))
            btn = str(params.get("button", "left")).lower()
            clicks = int(params.get("clicks", 1 if do_click else 0))
            await asyncio.to_thread(_mouse_glide_and_act_sync, px, py, button=btn, clicks=clicks)
            return f"تحريك ونقر الماوس ({btn} ×{clicks}) عند ({px}, {py})"

        if action == "mouse_drag":
            cs = str(params.get("coord_space", "pixel"))
            x1, y1 = _resolve_screen_xy(params.get("x1", 0), params.get("y1", 0), cs)
            x2, y2 = _resolve_screen_xy(params.get("x2", 0), params.get("y2", 0), cs)
            btn = str(params.get("button", "left")).lower()
            dur = float(params.get("duration", 0.55))
            await asyncio.to_thread(_mouse_drag_sync, x1, y1, x2, y2, button=btn, duration=dur)
            return f"سحب الماوس من ({x1}, {y1}) إلى ({x2}, {y2})"

        if action == "mouse_scroll":
            from agent.human_input import human_scroll_sync

            cs = str(params.get("coord_space", "pixel"))
            px, py = (None, None)
            if "x" in params and "y" in params:
                px, py = _resolve_screen_xy(params.get("x", 0), params.get("y", 0), cs)
            delta = int(params.get("clicks", -3))
            await asyncio.to_thread(human_scroll_sync, delta, px, py)
            return f"تمرير الشاشة ({delta})"

        if action == "deep_research":
            q = str(params.get("query") or params.get("goal") or "").strip()
            sig_params = inspect.signature(run_deep_research).parameters
            dr_kwargs: dict[str, Any] = {
                "settings": settings,
                "router": self.router,
                "hub": self.hub,
                "target_sources": params.get("sources_count"),
                "visible_chrome": bool(params.get("visible", True)),
                "reset_phase_on_exit": False,
            }
            if "target_pages" in sig_params and params.get("target_pages"):
                dr_kwargs["target_pages"] = int(params["target_pages"])
            if "font_size" in sig_params and params.get("font_size") is not None:
                dr_kwargs["font_size"] = float(params["font_size"])
            if "include_images" in sig_params and params.get("include_images") is not None:
                dr_kwargs["include_images"] = bool(params["include_images"])
            if "min_pages" in sig_params and params.get("min_pages") is not None:
                dr_kwargs["min_pages"] = int(params["min_pages"])
            if "exact_sources_limit" in sig_params and params.get("exact_sources_limit") is not None:
                dr_kwargs["exact_sources_limit"] = int(params["exact_sources_limit"])
            if "outputs_dir" in sig_params and getattr(settings, "outputs_dir", ""):
                dr_kwargs["outputs_dir"] = Path(settings.outputs_dir)
            cont_from = str(params.get("continue_from") or "").strip()
            if (not cont_from or not Path(cont_from).exists()) and params.get("is_continuation"):
                cont_from = self._find_latest_continuable_document(
                    hint=str(params.get("hint") or ""),
                    outputs_dir=getattr(settings, "outputs_dir", None),
                )
            if "continue_from" in sig_params and cont_from and Path(cont_from).exists():
                dr_kwargs["continue_from"] = cont_from
            elif "continue_from" in sig_params and params.get("hint") and any(sep in str(params["hint"]) for sep in ("\\", "/")):
                dr_kwargs["continue_from"] = str(params["hint"])
            if "extend_pages" in sig_params and params.get("extend_pages") is not None:
                dr_kwargs["extend_pages"] = int(params["extend_pages"])
            fmt_req = str(params.get("out_format") or "").strip().lower()
            if "output_formats" in sig_params and fmt_req in {"docx", "pdf", "md"}:
                dr_kwargs["output_formats"] = (fmt_req,) if fmt_req == "md" else (fmt_req, "md")
            elif "out_format" in sig_params and fmt_req:
                dr_kwargs["out_format"] = fmt_req
            dr_res = await run_deep_research(q, **dr_kwargs)
            if cont_from and Path(cont_from).exists() and "continue_from" not in sig_params:
                extra_md = str(dr_res.get("report") or dr_res.get("text") or "").strip()
                if extra_md:
                    cont_res = await continue_existing_document(
                        cont_from,
                        q,
                        new_markdown=extra_md,
                        extend_pages=params.get("extend_pages"),
                        settings=settings,
                        router=self.router,
                        hub=self.hub,
                        open_visible=False,
                        font_size=params.get("font_size"),
                    )
                    if cont_res.get("ok") and cont_res.get("path"):
                        ext_c = Path(str(cont_res["path"])).suffix.lower()
                        if ext_c == ".docx":
                            dr_res["docx_path"] = str(cont_res["path"])
                        elif ext_c == ".pdf":
                            dr_res["pdf_path"] = str(cont_res["path"])
                        elif ext_c == ".md":
                            dr_res["md_path"] = str(cont_res["path"])
                        dr_res["path"] = str(cont_res["path"])
            self._last_research_meta = dict(dr_res) if isinstance(dr_res, dict) else {}
            self._last_research_text = str(dr_res.get("report") or dr_res.get("text") or "").strip()
            for pk in ("docx_path", "pdf_path", "output_path", "path"):
                if dr_res.get(pk) and Path(str(dr_res[pk])).exists():
                    self._last_output_path = str(dr_res[pk])
                    break
            for k_art, pk in (("docx", "docx_path"), ("pdf", "pdf_path"), ("md", "md_path")):
                if dr_res.get(pk) and Path(str(dr_res[pk])).exists():
                    self._record_media_artifact(k_art, str(dr_res[pk]), title=q[:80], prompt=q)
            if not self._last_research_text:
                raise RuntimeError(str(dr_res.get("error") or "لم يرجع البحث العميق أي محتوى"))
            return (
                f"اكتمل البحث العميق من {dr_res.get('sources_count', 0)} مصادر مختلفة "
                f"({len(self._last_research_text)} حرف):\n{self._last_research_text[:500]}"
            )

        if action == "format_document":
            fmt_res = await format_document_studio(
                str(params.get("goal") or params.get("instruction") or ""),
                file_path=str(params.get("path") or self._last_output_path or ""),
                settings=settings,
                hub=self.hub,
            )
            if fmt_res.get("path"):
                self._last_output_path = str(fmt_res["path"])
            if not fmt_res.get("ok"):
                raise RuntimeError(str(fmt_res.get("text") or "تعذر تنسيق المستند"))
            return str(fmt_res.get("text") or "تم تنسيق المستند")

        if action == "photoshop_design":
            ps_res = await design_on_photoshop(
                str(params.get("goal") or params.get("prompt") or ""),
                settings=settings,
                router=self.router,
                hub=self.hub,
                open_visible=bool(params.get("visible", True)),
            )
            if ps_res.get("psd_path") or ps_res.get("png_path"):
                self._last_output_path = str(ps_res.get("psd_path") or ps_res.get("png_path"))
                self._record_media_artifact("image", self._last_output_path, title="Photoshop Design")
            if not ps_res.get("ok"):
                raise RuntimeError(str(ps_res.get("text") or "فشل التصميم في Photoshop"))
            return str(ps_res.get("text") or "تم التصميم في Photoshop")

        if action == "powerpoint_design":
            raw_topic = str(params.get("topic") or params.get("goal") or "")
            extra_research = str(params.get("content") or "").strip()
            if "{{LAST_RESEARCH}}" in extra_research:
                extra_research = extra_research.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            if not extra_research and self._last_research_text:
                extra_research = self._last_research_text
            full_topic = f"{raw_topic}\n\nنتائج البحث الموثقة:\n{extra_research[:2400]}" if extra_research else raw_topic
            pp_res = await design_powerpoint_deck(
                full_topic,
                slides_count=int(params.get("slides_count", 6)),
                settings=settings,
                router=self.router,
                hub=self.hub,
                open_visible=bool(params.get("visible", True)),
            )
            if pp_res.get("path"):
                self._last_output_path = str(pp_res["path"])
                self._record_media_artifact("pptx", self._last_output_path, title=raw_topic[:80])
            if not pp_res.get("ok"):
                raise RuntimeError(str(pp_res.get("text") or "فشل إنشاء عرض PowerPoint"))
            return str(pp_res.get("text") or "تم إنشاء عرض PowerPoint")

        if action == "visual_loop":
            vres = await self._run_visual_agent_loop(str(params.get("goal") or self._current_goal), settings)
            if not vres.get("ok"):
                raise RuntimeError(str(vres.get("message") or "تعذر إكمال التفاعل البصري"))
            return str(vres.get("message") or "تم التنفيذ البصري")

        if action == "coding_loop":
            cres = await self._run_coding_agent_loop(str(params.get("goal") or self._current_goal), settings)
            if not cres.get("ok"):
                raise RuntimeError(str(cres.get("message") or "تعذر إكمال المهمة البرمجية"))
            return str(cres.get("message") or "تم تنفيذ المهمة البرمجية")

        if action == "paint_draw":
            draw_goal = str(params.get("goal") or self._current_goal or "").strip()
            save_path = str(params.get("save_path") or params.get("path") or "").strip()
            paint_res: dict[str, Any] | None = None
            try:
                from agent.creative import draw_in_paint_interactive

                paint_res = await draw_in_paint_interactive(
                    draw_goal,
                    settings=settings,
                    router=self.router,
                    hub=self.hub,
                    target_app="paint",
                    open_visible=True,
                )
            except Exception:
                paint_res = None

            if paint_res is not None:
                p_out = str(paint_res.get("path") or "")
                if p_out:
                    self._last_output_path = p_out
                if save_path and p_out and Path(p_out).exists():
                    dst = Path(save_path)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p_out, str(dst))
                    self._last_output_path = str(dst)
                    return f"{paint_res.get('text', 'رسمت في الرسام')} وحفظت الصورة في {dst}"
                if not paint_res.get("ok"):
                    return f"فشل الرسم في الرسام: {paint_res.get('text', '')}"
                return str(paint_res.get("text") or "تم الرسم في Microsoft Paint")

            paint_exe = find_installed_app("paint")
            if paint_exe and sys.platform == "win32":
                subprocess.Popen([paint_exe], shell=False)
                await asyncio.sleep(1.3)
                await focus_window("Paint", maximize=True)
                await asyncio.sleep(0.4)
                _ml, _mt, mw, mh = get_active_monitor_bounds()
                cx, cy = _ml + mw // 2, _mt + int(mh * 0.54)
                await asyncio.to_thread(_mouse_drag_sync, cx - 120, cy - 40, cx + 120, cy + 120, duration=0.45)
                await asyncio.to_thread(_mouse_drag_sync, cx - 140, cy - 40, cx, cy - 150, duration=0.35)
                await asyncio.to_thread(_mouse_drag_sync, cx, cy - 150, cx + 140, cy - 40, duration=0.35)
            if save_path:
                ires = await generate_image_file(draw_goal, settings=settings, hub=self.hub, open_visible=False)
                if ires.get("path") and Path(str(ires["path"])).exists():
                    dst = Path(save_path)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(ires["path"]), str(dst))
                    self._last_output_path = str(dst)
                    return f"رسمت في الرسام وحفظت الصورة في {dst}"
            return "تم فتح Microsoft Paint ورسم الشكل بالماوس أمامك"

        if action == "generate_image":
            img_prompt = str(params.get("prompt") or params.get("goal") or self._current_goal or "").strip()
            out_path_req = str(params.get("output_path") or params.get("path") or "").strip()
            img_sig = inspect.signature(generate_image_file).parameters
            img_kwargs: dict[str, Any] = {
                "settings": settings,
                "hub": self.hub,
                "open_visible": bool(params.get("visible", True) and not out_path_req),
            }
            if "router" in img_sig:
                img_kwargs["router"] = self.router
            ires = await generate_image_file(img_prompt, **img_kwargs)
            gen_p = str(ires.get("path") or "")
            if gen_p:
                self._last_output_path = gen_p
            if not ires.get("ok") or not gen_p or not Path(gen_p).exists() or Path(gen_p).stat().st_size == 0:
                raise RuntimeError(str(ires.get("text") or "تعذر توليد الصورة الحقيقية"))
            if out_path_req:
                dst = Path(out_path_req)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(gen_p, str(dst))
                self._last_output_path = str(dst)
                self._record_media_artifact("image", str(dst), title=img_prompt[:80], prompt=img_prompt)
                if bool(params.get("visible", True)) and sys.platform == "win32" and hasattr(os, "startfile"):
                    try:
                        os.startfile(str(dst))
                    except Exception:
                        pass
                return f"تم توليد الصورة وحفظها في {dst}"
            self._record_media_artifact("image", gen_p, title=img_prompt[:80], prompt=img_prompt)
            return str(ires.get("text") or "تم توليد الصورة")

        if action == "excel_design":
            raw_content = str(params.get("content") or "").strip()
            if "{{LAST_RESEARCH}}" in raw_content:
                raw_content = raw_content.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            if not raw_content:
                raw_content = self._last_research_text or ""
            topic_title = str(params.get("topic") or self._current_goal or "جدول سوني").strip()
            out_dir = Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()
            x_res = await write_researched_excel_workbook(
                topic_title,
                research_text=raw_content,
                settings=settings,
                router=self.router,
                hub=self.hub,
                outputs_dir=out_dir,
                open_visible=bool(params.get("visible", True)),
            )
            xlsx_path = str(x_res.get("path") or "")
            if not x_res.get("ok") or not xlsx_path:
                from workspace.outputs_gen import generate_artifact_file

                xlsx_path, _ = await asyncio.to_thread(
                    generate_artifact_file, topic_title[:60], "xlsx", raw_content or topic_title, out_dir
                )
                if bool(params.get("visible", True)) and sys.platform == "win32" and hasattr(os, "startfile"):
                    try:
                        os.startfile(xlsx_path)
                    except Exception:
                        pass
            self._last_output_path = xlsx_path
            self._record_media_artifact("xlsx", xlsx_path, title=topic_title[:80], prompt=topic_title)
            return str(x_res.get("text") or f"جهزتلك ملف Excel منسق وفتحته قدامك: {xlsx_path}")

        if action == "game_key_hold":
            k = str(params.get("key") or "space")
            dur = float(params.get("duration_sec", 0.35))
            ok = await asyncio.to_thread(sendinput_key_hold_sync, k, dur)
            return f"تم تنفيذ زر اللعبة/النظام «{k}» لمدة {dur}ث" if ok else f"تعذر إرسال زر {k}"

        if action == "game_mouse_move":
            dx = int(params.get("dx", 0))
            dy = int(params.get("dy", 0))
            ok = await asyncio.to_thread(sendinput_mouse_rel_sync, dx, dy)
            return f"تحريك نسبي ({dx}, {dy})" if ok else "تعذر تحريك الماوس النسبي"

        if action == "pdf_design":
            from workspace.outputs_gen import generate_artifact_file

            existing_pdf = str(
                self._last_research_meta.get("pdf_path")
                or (self._last_research_meta.get("files") or {}).get("pdf")
                or ""
            )
            if existing_pdf and Path(existing_pdf).exists() and Path(existing_pdf).stat().st_size > 200:
                self._last_output_path = existing_pdf
                self._record_media_artifact("pdf", existing_pdf, title=str(params.get("topic") or "PDF Document")[:80])
                if bool(params.get("visible", True)) and sys.platform == "win32" and hasattr(os, "startfile"):
                    try:
                        os.startfile(existing_pdf)
                    except Exception:
                        pass
                return f"جهزتلك ملف PDF المتكامل وفتحته قدامك: {existing_pdf}"

            raw_content = str(params.get("content") or "").strip()
            if "{{LAST_RESEARCH}}" in raw_content:
                raw_content = raw_content.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            if not raw_content:
                raw_content = self._last_research_text or str(params.get("topic") or "ملف بحث")
            topic_title = str(params.get("topic") or "بحث سوني").strip()

            if params.get("append_mode") and params.get("existing_path") and Path(str(params["existing_path"])).exists():
                c_res = await continue_existing_document(
                    str(params["existing_path"]),
                    topic_title,
                    new_markdown=(raw_content if raw_content != topic_title else ""),
                    extend_pages=params.get("extend_pages"),
                    settings=settings,
                    router=self.router,
                    hub=self.hub,
                    open_visible=bool(params.get("visible", True)),
                    font_size=params.get("font_size"),
                )
                if not c_res.get("ok"):
                    raise RuntimeError(str(c_res.get("text") or "فشل استكمال ملف PDF"))
                self._last_output_path = str(c_res.get("path") or params["existing_path"])
                self._record_media_artifact("pdf", self._last_output_path, title=topic_title[:80])
                return str(c_res.get("text") or f"تم استكمال ملف PDF: {self._last_output_path}")

            out_dir = Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()
            pdf_path, _folder = await asyncio.to_thread(
                generate_artifact_file, topic_title[:60], "pdf", raw_content, out_dir
            )
            self._last_output_path = pdf_path
            self._record_media_artifact("pdf", pdf_path, title=topic_title[:80])
            if bool(params.get("visible", True)) and sys.platform == "win32" and hasattr(os, "startfile"):
                try:
                    os.startfile(pdf_path)
                except Exception:
                    pass
            return f"عملتلك ملف PDF منسق وفتحته قدامك: {pdf_path}"

        if action == "word_design":
            existing_docx = str(
                self._last_research_meta.get("docx_path")
                or (self._last_research_meta.get("files") or {}).get("docx")
                or ""
            )
            if existing_docx and Path(existing_docx).exists() and Path(existing_docx).stat().st_size > 200:
                self._last_output_path = existing_docx
                self._record_media_artifact("docx", existing_docx, title=str(params.get("topic") or "Word Document")[:80])
                if bool(params.get("visible", True)) and sys.platform == "win32" and hasattr(os, "startfile"):
                    try:
                        os.startfile(existing_docx)
                    except Exception:
                        pass
                return f"جهزتلك مستند Word الشامل وفتحته قدامك: {existing_docx}"

            raw_content = str(params.get("content") or "").strip()
            if "{{LAST_RESEARCH}}" in raw_content:
                raw_content = raw_content.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            if not raw_content:
                raw_content = self._last_research_text or ""

            ext_target = str(params.get("existing_path") or "").strip()
            if (not ext_target or not Path(ext_target).exists()) and params.get("append_mode"):
                ext_target = self._find_latest_continuable_document(
                    hint=str(params.get("hint") or ""),
                    outputs_dir=getattr(settings, "outputs_dir", None),
                )

            wd_sig = inspect.signature(write_word_document).parameters
            wd_kwargs: dict[str, Any] = {
                "research_text": raw_content,
                "settings": settings,
                "router": self.router,
                "hub": self.hub,
                "open_visible": bool(params.get("visible", True)),
            }
            if "font_size" in wd_sig and params.get("font_size"):
                wd_kwargs["font_size"] = float(params["font_size"])
            if "append_mode" in wd_sig and params.get("append_mode"):
                wd_kwargs["append_mode"] = True
            if "existing_path" in wd_sig and ext_target:
                wd_kwargs["existing_path"] = ext_target
            wd_res = await write_word_document(
                str(params.get("topic") or params.get("title") or ""),
                **wd_kwargs,
            )
            if wd_res.get("path"):
                self._last_output_path = str(wd_res["path"])
                self._record_media_artifact("docx", self._last_output_path, title=str(params.get("topic") or "Word Document")[:80])
            if not wd_res.get("ok"):
                raise RuntimeError(str(wd_res.get("text") or "فشل إنشاء مستند Word"))
            return str(wd_res.get("text") or "تم إنشاء مستند Word")

        if action == "continue_document":
            target_doc = str(params.get("existing_path") or "").strip()
            if not target_doc or not Path(target_doc).exists():
                target_doc = self._find_latest_continuable_document(
                    hint=str(params.get("hint") or ""),
                    outputs_dir=getattr(settings, "outputs_dir", None),
                )
            if not target_doc or not Path(target_doc).exists():
                return "ملقيتش ملف أو بحث سابق أكمّل عليه — حددي مسار الملف أو اعملي بحث الأول."
            instr = str(params.get("instruction") or params.get("topic") or self._current_goal or "").strip()
            cont_res = await continue_existing_document(
                target_doc,
                instr,
                new_markdown=str(params.get("new_markdown") or ""),
                extend_pages=params.get("extend_pages"),
                settings=settings,
                router=self.router,
                hub=self.hub,
                open_visible=bool(params.get("visible", True)),
                font_size=params.get("font_size"),
            )
            if not cont_res.get("ok"):
                return f"تعذر استكمال الملف: {cont_res.get('text', '')}"
            out_p = str(cont_res.get("path") or target_doc)
            self._last_output_path = out_p
            ext_k = Path(out_p).suffix.lstrip(".").lower() or "docx"
            self._record_media_artifact(ext_k, out_p, title=str(cont_res.get("title") or Path(out_p).stem)[:80])
            return str(cont_res.get("text") or f"تم استكمال الملف وحفظه في {out_p}")

        if action == "open_any":
            tgt = _normalize_intl_target(str(params.get("target") or params.get("app") or "").strip())
            res_open = await asyncio.to_thread(
                open_anything_on_device,
                tgt,
                extra_roots=list(getattr(settings, "allowed_directories", []) or []),
            )
            if not res_open.get("ok"):
                try:
                    from agent.app_catalog import get_app_recipe, integrate_with_app

                    db_conn, should_close = self._resolve_db()
                    try:
                        if get_app_recipe(tgt, db=db_conn):
                            ires = await integrate_with_app(tgt, action="launch_and_focus", db=db_conn, settings=settings)
                            if ires.get("ok"):
                                return str(ires.get("text") or f"فتحتلك {tgt} قدامك.")
                    finally:
                        if should_close and db_conn is not None:
                            db_conn.close()
                except Exception:
                    pass
            if res_open.get("ok"):
                await asyncio.sleep(0.45)
                await asyncio.to_thread(_glide_to_focused_window_sync)
            return str(res_open.get("text") or "تم")

        if action == "download_file":
            url = str(params.get("url") or "").strip()
            fname = str(params.get("filename") or "").strip() or None
            dl_res = await download_file_from_url(url=url, filename=fname, hub=self.hub)
            return str(dl_res.get("text") or "تم")

        if action == "install_app":
            pkg = str(params.get("package") or params.get("winget_id") or params.get("app") or "").strip()
            vis = bool(params.get("visible", False))
            inst_res = await install_winget_package(pkg, hub=self.hub, visible=vis)
            return str(inst_res.get("text") or "تم")

        if action == "camera_capture":
            if settings.incognito:
                return "الوضع الخفي مفعّل — الكاميرا محجوبة لحماية خصوصيتك."
            out_dir = Path(settings.outputs_dir or str(Path.home() / "Pictures" / "Soony"))
            dest = out_dir / f"soony_cam_{int(time.time())}.jpg"
            snap = await asyncio.to_thread(capture_webcam_frame, save_path=dest)
            if not snap:
                return "تعذر التقاط صورة من الكاميرا الآن."
            prompt_q = str(params.get("prompt") or "صف باختصار وبدقة ما يظهر فعلياً في الكاميرا فقط دون تخمين").strip()
            reply = await self.router.generate(
                prompt_q,
                settings=settings,
                is_voice=True,
                extra_image_bytes=snap.jpeg_bytes,
                extra_image_mime="image/jpeg",
            )
            return reply.text

        if action == "run_powershell":
            cmd = str(params.get("command", ""))
            visible = bool(params.get("visible", False))
            if visible:
                vis_res = await asyncio.to_thread(open_powershell_visible, cmd)
                return str(vis_res.get("text") or "تم فتح PowerShell")
            ps_res = await asyncio.to_thread(run_powershell_capture, cmd, timeout=45)
            out = str(ps_res.get("output") or "").strip()
            self._last_research_text = out
            return f"exit={ps_res.get('returncode', 0)}: {out[:300]}"

        if action == "read_file":
            p = Path(str(params.get("path", "")))
            if p.exists() and p.is_file():
                try:
                    return p.read_text(encoding="utf-8", errors="replace")[:4000]
                except Exception as exc:
                    return f"تعذر قراءة الملف: {exc}"
            return "الملف غير موجود"

        if action == "list_dir":
            p = Path(str(params.get("path", "")))
            if p.exists() and p.is_dir():
                try:
                    entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:40]
                    return "\n".join(
                        f"{'[DIR]' if e.is_dir() else '[FILE]'} {e.name}" for e in entries
                    ) or "المجلد فارغ"
                except Exception as exc:
                    return f"تعذر استعراض المجلد: {exc}"
            return "المجلد غير موجود"

        if action == "write_file":
            p = Path(str(params.get("path", "")))
            content = str(params.get("content", ""))
            if "{{LAST_RESEARCH}}" in content:
                content = content.replace("{{LAST_RESEARCH}}", self._last_research_text or "")
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
                self._last_output_path = str(p)
                return f"تمت كتابة الملف {p}"
            except Exception as exc:
                return f"تعذر كتابة الملف: {exc}"

        if action == "move_file":
            src = Path(str(params.get("src") or params.get("path") or ""))
            dst = Path(str(params.get("dst") or params.get("target") or ""))
            if not src.exists():
                return "الملف المصدر غير موجود"
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                return f"تم نقل {src.name} إلى {dst}"
            except Exception as exc:
                return f"تعذر نقل الملف: {exc}"

        if action == "delete_file":
            p = Path(str(params.get("path", "")))
            if p.exists() and p.is_file():
                p.unlink()
                return f"تم حذف {p}"
            return "الملف غير موجود"

        if action == "troubleshoot_and_fix":
            issue_txt = str(
                params.get("issue")
                or params.get("goal")
                or self._current_goal
                or self._current_step_desc
                or "تشخيص وإصلاح عام"
            )
            t_res = await troubleshoot_and_fix(
                issue_txt,
                settings=settings,
                router=self.router,
                hub=self.hub,
            )
            msg = str(t_res.get("text") or t_res.get("message") or t_res)
            self._last_research_text = msg
            return msg

        if action in {"code_search", "code_inspect", "code_patch", "code_multi_edit", "code_run_tests"}:
            skill_map = {
                "code_search": "code.search_repo",
                "code_inspect": "code.inspect_file",
                "code_patch": "code.patch_file",
                "code_multi_edit": "code.multi_edit",
                "code_run_tests": "code.run_tests",
            }
            sid = skill_map[action]
            sres = await asyncio.to_thread(self.skills.execute, sid, params, settings)
            if sres.get("path"):
                self._last_output_path = str(sres["path"])
            if not sres.get("ok"):
                return f"فشل {sid}: {sres.get('text', '')}"
            return str(sres.get("text") or "تم")

        if action == "learn_skill":
            sres = await asyncio.to_thread(self.skills.execute, "agent.learn_skill", params, settings)
            if not sres.get("ok"):
                return f"تعذر تسجيل المهارة: {sres.get('text', '')}"
            return str(sres.get("text") or "تم تعلم المهارة")

        if action == "run_learned_skill":
            target_sk = str(params.get("skill") or params.get("skill_id") or params.get("id") or params.get("name") or "").strip()
            lres = await self._run_learned_skill_async(target_sk, params.get("args") if isinstance(params.get("args"), dict) else {}, settings)
            if not lres.get("ok"):
                return f"تعذر تشغيل المهارة المكتسبة: {lres.get('text', '')}"
            return str(lres.get("text") or "تم تنفيذ المهارة المكتسبة")

        if action == "verify_file":
            vp = Path(str(params.get("path") or self._last_output_path or "").strip())
            if not str(vp) or not vp.exists() or not vp.is_file():
                return f"فشل التحقق: الملف غير موجود ({vp})"
            sz = vp.stat().st_size
            min_b = int(params.get("min_bytes", 1))
            if sz < min_b:
                return f"فشل التحقق: حجم الملف أصغر من المتوقع ({sz} bytes)"
            expected = str(params.get("contains") or "").strip()
            if expected:
                try:
                    txt_c = vp.read_text(encoding="utf-8", errors="replace")
                except Exception as exc:
                    return f"فشل التحقق: تعذر قراءة الملف ({exc})"
                if expected not in txt_c:
                    return f"فشل التحقق: الملف {vp.name} لا يحتوي النص المطلوب ({expected[:40]})"
            self._last_output_path = str(vp)
            return f"تم التحقق بنجاح: {vp} ({sz} bytes)"

        if action == "verify_window":
            title_q = str(params.get("title") or params.get("app") or "").strip().lower()
            wins = list_visible_windows(25)
            matched = [w for w in wins if title_q in w.lower()]
            if matched:
                return f"تم التحقق: النافذة ظاهرة ({matched[0]})"
            return f"فشل التحقق: النافذة «{title_q}» غير ظاهرة حالياً"

        if action == "verify_command":
            cmd = str(params.get("command") or "").strip()
            if not cmd:
                return "فشل التحقق: أمر فارغ"
            ps_res = await asyncio.to_thread(run_powershell_capture, cmd, timeout=20)
            out = str(ps_res.get("output") or "").strip()
            expected = str(params.get("contains") or "").strip()
            if not ps_res.get("ok") or (expected and expected not in out):
                return f"فشل التحقق (exit={ps_res.get('returncode')}): {out[:200]}"
            return f"تم التحقق من الأمر: {out[:200]}"

        if action == "run_skill":
            sid = str(params.get("skill_id", ""))
            sres = await asyncio.to_thread(self.skills.execute, sid, params.get("args") or {}, settings)
            if sres.get("ok") and self._on_skill_used:
                try:
                    self._on_skill_used(sid)
                except Exception:
                    pass
            return str(sres.get("text") or sres)

        return f"إجراء غير معروف: {action}"
