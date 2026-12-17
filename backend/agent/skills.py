from __future__ import annotations

import ast
import base64
import colorsys
import csv
import ctypes
import glob
import hashlib
import json
import math
import operator
import os
import platform
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo


def _safe_tz(iana: str, fallback_hours: float) -> tzinfo:
    """Returns ZoneInfo when tzdata is available, falling back cleanly to fixed UTC offset on Windows."""
    try:
        return ZoneInfo(iana)
    except Exception:
        return timezone(timedelta(hours=fallback_hours))

try:
    import mss
    import mss.tools
except (ImportError, OSError):
    mss = None  # type: ignore[assignment]
import psutil

from agent.github_skills import execute_github_mega_skill
from agent.safety import is_path_allowed
from config import SoonySettings, get_app_version, get_outputs_dir, get_repo_root

_SAFE_MATH_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _safe_eval_math(expr: str) -> float:
    """Safely evaluates an arithmetic expression using AST without builtins/calls."""
    clean = expr.strip().replace("×", "*").replace("÷", "/").replace("^", "**")
    if len(clean) > 120:
        raise ValueError("المعادلة طويلة جداً.")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = _eval(node.operand)
            return v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_MATH_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and (abs(left) > 1000 or abs(right) > 100):
                raise ValueError("قيمة الأس كبيرة جداً.")
            return float(_SAFE_MATH_OPS[type(node.op)](left, right))
        raise ValueError("تعبير رياضي غير مدعوم.")

    return _eval(ast.parse(clean, mode="eval"))


@dataclass(frozen=True)
class SkillSpec:
    """Declarative metadata for a deterministic desktop or developer skill."""

    id: str
    family: str
    title_ar: str
    description_ar: str
    examples: tuple[str, ...] = ()
    dangerous: bool = False
    requires_confirm: bool = False
    args_hint: str = ""
    default_args: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, runs: int = 0) -> dict[str, Any]:
        return {
            "id": self.id,
            "family": self.family,
            "title_ar": self.title_ar,
            "description_ar": self.description_ar,
            "examples": list(self.examples),
            "dangerous": self.dangerous,
            "requires_confirm": self.requires_confirm,
            "args_hint": self.args_hint,
            "runs": runs,
        }


_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")


def _norm(text: str) -> str:
    clean = _ARABIC_DIACRITICS_RE.sub("", text.strip().lower())
    return (
        clean.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )


def _safe_url(raw: str) -> str:
    url = raw.strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def _set_windows_volume(level_pct: int | None = None, *, toggle_mute: bool = False) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "text": "التحكم في صوت النظام متاح على ويندوز فقط."}
    try:
        import comtypes
        from ctypes import POINTER, cast
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            if toggle_mute:
                cur_mute = bool(volume.GetMute())
                volume.SetMute(0 if cur_mute else 1, None)
            if level_pct is not None:
                clamped = max(0, min(100, int(level_pct)))
                volume.SetMasterVolumeLevelScalar(clamped / 100.0, None)
            final_pct = round(volume.GetMasterVolumeLevelScalar() * 100)
            final_mute = bool(volume.GetMute())
            return {
                "ok": True,
                "volume_pct": final_pct,
                "muted": final_mute,
                "text": (
                    f"الصوت الآن {'مكتوم' if final_mute else 'شغال'} بمستوى {final_pct}%."
                ),
            }
        finally:
            comtypes.CoUninitialize()
    except Exception as exc:
        return {"ok": False, "text": f"تعذر ضبط الصوت: {exc}"}


def _user32_window_action(mode: str, query: str = "") -> dict[str, Any]:
    if sys.platform != "win32" or not hasattr(ctypes, "windll"):
        return {"ok": False, "text": "إدارة النوافذ متاحة على ويندوز فقط."}
    user32 = ctypes.windll.user32

    if mode in {"minimize", "maximize", "restore"}:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"ok": False, "text": "مفيش نافذة نشطة حالياً."}
        sw_map = {"minimize": 6, "maximize": 3, "restore": 9}
        user32.ShowWindow(hwnd, sw_map[mode])
        labels = {"minimize": "تصغير", "maximize": "تكبير", "restore": "استعادة"}
        return {"ok": True, "text": f"تم {labels[mode]} النافذة النشطة."}

    if mode == "focus_app":
        q = query.strip().lower()
        if not q:
            return {"ok": False, "text": "اكتب اسم التطبيق أو عنوان النافذة."}
        matches: list[tuple[int, str]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if q in title.lower():
                matches.append((hwnd, title))
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        if not matches:
            return {"ok": False, "text": f"مفيش نافذة مفتوحة باسم «{query}»."}
        target_hwnd, target_title = matches[0]
        user32.ShowWindow(target_hwnd, 9)
        user32.SetForegroundWindow(target_hwnd)
        return {"ok": True, "text": f"تم إحضار نافذة «{target_title}» للمقدمة."}

    if mode in {"arrange", "list_open"}:
        # Enumerate visible desktop application windows
        sw = user32.GetSystemMetrics(0)
        sh = max(400, user32.GetSystemMetrics(1) - 48)
        candidates: list[tuple[int, str]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb2(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if title and "program manager" not in title.lower():
                candidates.append((hwnd, title))
            return True

        user32.EnumWindows(WNDENUMPROC(_cb2), 0)
        if mode == "list_open":
            if not candidates:
                return {"ok": True, "text": "مفيش نوافذ برامج ظاهرة حالياً."}
            return {
                "ok": True,
                "text": "\n".join(f"• {t[:70]}" for _, t in candidates[:15]),
            }
        if len(candidates) < 2:
            return {"ok": False, "text": "افتح نافذتين على الأقل لترتيبهم جنباً إلى جنب."}
        half = sw // 2
        user32.ShowWindow(candidates[0][0], 9)
        user32.ShowWindow(candidates[1][0], 9)
        user32.MoveWindow(candidates[0][0], 0, 0, half, sh, True)
        user32.MoveWindow(candidates[1][0], half, 0, half, sh, True)
        return {
            "ok": True,
            "text": f"تم تقسيم الشاشة بين «{candidates[0][1][:28]}» و«{candidates[1][1][:28]}».",
        }

    if mode == "snap":
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"ok": False, "text": "مفيش نافذة نشطة حالياً."}
        sw = user32.GetSystemMetrics(0)
        sh = max(400, user32.GetSystemMetrics(1) - 48)
        side = query.lower().strip() or "left"
        half = sw // 2
        user32.ShowWindow(hwnd, 9)
        if side in {"right", "يمين"}:
            user32.MoveWindow(hwnd, half, 0, half, sh, True)
            return {"ok": True, "text": "تم تثبيت النافذة على النصف الأيمن."}
        if side in {"center", "وسط", "منتصف"}:
            w = int(sw * 0.72)
            h = int(sh * 0.84)
            user32.MoveWindow(hwnd, (sw - w) // 2, (sh - h) // 2, w, h, True)
            return {"ok": True, "text": "تم توسيط النافذة بحجم مريح في الشاشة."}
        user32.MoveWindow(hwnd, 0, 0, half, sh, True)
        return {"ok": True, "text": "تم تثبيت النافذة على النصف الأيسر."}

    return {"ok": False, "text": "أمر نافذة غير معروف."}


class SkillRegistry:
    """Catalog and deterministic executor for 100 desktop, dev, docs, network, media, and utility skills."""

    def __init__(self) -> None:
        self._download_snapshot: set[str] = set()
        self._specs: tuple[SkillSpec, ...] = (
            # System (18)
            SkillSpec("system.specs", "system", "مواصفات الجهاز", "يعرض المعالج، الرام، نظام التشغيل واسم الكمبيوتر", ("مواصفات جهازي", "system specs")),
            SkillSpec("system.cpu", "system", "استهلاك المعالج", "يعرض نسبة استخدام المعالج وعدد الأنوية والتردد", ("المعالج واصل كام", "cpu usage")),
            SkillSpec("system.memory", "system", "حالة الذاكرة (RAM)", "يعرض الرام المستخدمة والمتاحة بالجيجابايت", ("الرام كام", "memory status")),
            SkillSpec("system.disk", "system", "مساحة الأقراص", "يعرض المساحة الحرة والمستخدمة في كل بارتشن", ("المساحة الفاضية", "disk space"), args_hint="C:\\ (اختياري)"),
            SkillSpec("system.battery", "system", "حالة البطارية", "يعرض نسبة البطارية وهل الشاحن متصل", ("البطارية كام", "battery status")),
            SkillSpec("system.ip", "system", "عنوان IP والشبكة", "يعرض عنوان IP المحلي للشبكة واسم الجهاز", ("الاي بي كام", "my ip")),
            SkillSpec("system.hostname", "system", "اسم الكمبيوتر", "يعرض اسم الجهاز والمستخدم الحالي", ("اسم الجهاز", "hostname")),
            SkillSpec("system.time", "system", "الوقت والتاريخ", "يعرض الوقت والتاريخ المحليين والمنطقة الزمنية", ("الساعة كام", "النهارده كام")),
            SkillSpec("system.uptime", "system", "مدة تشغيل الجهاز", "يحسب الوقت المنقضي منذ آخر تشغيل للكمبيوتر", ("الجهاز شغال بقاله قد إيه", "system uptime")),
            SkillSpec("system.power_plan", "system", "خطة الطاقة النشطة", "يعرض وضع الطاقة الحالي في ويندوز (Balanced/Performance)", ("خطة الطاقة", "power plan")),
            SkillSpec("system.startup_programs", "system", "برامج الإقلاع التلقائي", "يعرض قائمة البرامج المسجلة للعمل تلقائياً عند بدء ويندوز", ("برامج بدء التشغيل", "startup apps")),
            SkillSpec("system.env_var", "system", "فحص متغيرات البيئة", "يقرأ متغير بيئة محدد بأمان مع إخفاء أي مفاتيح أو أسرار", ("متغير البيئة PATH", "env PATH"), args_hint="اسم المتغير مثل PATH أو JAVA_HOME"),
            SkillSpec("system.display_brightness", "system", "سطوع الشاشة", "يعرض أو يضبط سطوع شاشة اللابتوب (10 - 100%)", ("سطوع الشاشة", "brightness 80"), args_hint="10 - 100 (أو فارغ للقراءة)"),
            SkillSpec("system.installed_apps", "system", "البرامج المثبتة على الجهاز", "يعرض قائمة البرامج المثبتة في ويندوز مع إمكانية البحث بالاسم", ("البرامج المثبتة", "installed apps"), args_hint="بحث بالاسم (اختياري مثل chrome)"),
            SkillSpec("system.services_status", "system", "حالة خدمات الويندوز", "يفحص خدمات النظام الشغالة أو المتوقفة مع البحث بالاسم", ("خدمات الويندوز", "windows services"), args_hint="اسم الخدمة (اختياري مثل AudioSrv)"),
            SkillSpec("system.lock_screen", "system", "قفل شاشة الويندوز", "يقفل شاشة الكمبيوتر فوراً لحماية خصوصيتك بتأكيد مسبق", ("اقفل الشاشة", "lock screen"), dangerous=True, requires_confirm=True),
            SkillSpec("system.shutdown", "system", "إيقاف أو إعادة تشغيل", "إغلاق / إعادة تشغيل / وضع السكون للكمبيوتر بتأكيد مسبق", ("اقفل الجهاز", "restart pc"), dangerous=True, requires_confirm=True, args_hint="sleep | restart | shutdown"),
            SkillSpec("system.cancel_shutdown", "system", "إلغاء الإغلاق المجدول", "يلغي أي أمر إيقاف تشغيل مجدول على ويندوز", ("الغي قفل الجهاز", "cancel shutdown")),
            # Network (8)
            SkillSpec("network.ping", "network", "اختبار Ping", "يفحص سرعة الاستجابة لأي موقع أو IP", ("بينج على جوجل", "ping 1.1.1.1"), args_hint="google.com", default_args={"host": "1.1.1.1"}),
            SkillSpec("network.dns_lookup", "network", "استعلام DNS", "يحوّل اسم النطاق لعناوين IPv4", ("dns github.com",), args_hint="github.com", default_args={"host": "google.com"}),
            SkillSpec("network.internet_check", "network", "فحص اتصال الإنترنت", "يتأكد من وجود اتصال إنترنت فعلي وسرعة الرد", ("النت شغال؟", "check internet")),
            SkillSpec("network.port_check", "network", "فحص بورت محلي", "يعرف لو بورت معين شغال وأي عملية حاجزاه", ("فحص بورت 3000", "check port 8765"), args_hint="8765", default_args={"port": 8765}),
            SkillSpec("network.open_ports", "network", "كل البورتات المفتوحة الآن", "يعرض البورتات المستمعة حالياً على الجهاز وأسماء برامجها", ("البورتات المفتوحة", "open ports")),
            SkillSpec("network.wifi_info", "network", "حالة شبكة الواي فاي", "يعرض اسم الشبكة وقوة الإشارة وسرعة الاتصال بالواي فاي", ("معلومات الواي فاي", "wifi status")),
            SkillSpec("network.public_ip", "network", "عنوان IP العام (Public IP)", "يجلب عنوان IP الخارجي الحالي للاتصال بالإنترنت", ("الاي بي الخارجي", "public ip")),
            SkillSpec("network.flush_dns", "network", "تحديث وتفريغ كاش DNS", "يمسح الـ DNS Resolver Cache في ويندوز لحل بطء أو مشاكل المواقع", ("امسح كاش dns", "flush dns")),
            # Audio, Media, Clipboard & Screenshot (10)
            SkillSpec("volume.get", "media_io", "مستوى الصوت الحالي", "يعرض نسبة صوت السماعات وحالة الكتم", ("الصوت كام", "current volume")),
            SkillSpec("volume.set", "media_io", "ضبط مستوى الصوت", "يضبط صوت الويندوز من 0 إلى 100%", ("خلي الصوت 50", "set volume 70"), args_hint="0 - 100", default_args={"level": 50}),
            SkillSpec("volume.mute_toggle", "media_io", "كتم أو فتح السماعة", "يبدّل حالة كتم صوت النظام فوراً", ("اكتم الصوت", "افتح صوت السماعة")),
            SkillSpec("media.play_pause", "media_io", "تشغيل أو إيقاف الميديا", "يرسل أمر Play/Pause للمشغل أو المتصفح النشط", ("شغل الميديا", "وقف الأغنية", "play pause")),
            SkillSpec("media.next_track", "media_io", "المقطع التالي", "ينتقل للأغنية أو الفيديو التالي في المشغل النشط", ("الأغنية اللي بعدها", "next track")),
            SkillSpec("clipboard.read", "media_io", "قراءة الحافظة", "يعرض النص المنسوخ حالياً في Clipboard", ("إيه اللي في الحافظة؟", "read clipboard")),
            SkillSpec("clipboard.write", "media_io", "نسخ إلى الحافظة", "ينسخ أي نص مباشرة لحافظة الويندوز", ("انسخ النص ده",), args_hint="النص المراد نسخه"),
            SkillSpec("screenshot.full", "media_io", "حفظ لقطة شاشة كاملة", "يلتقط الشاشة الرئيسية ويحفظها PNG تلقائياً", ("صور الشاشة", "take screenshot")),
            SkillSpec("screenshot.window", "media_io", "حفظ لقطة للنافذة الحالية", "يحفظ صورة الشاشة/النافذة النشطة", ("لقطة للنافذة دي", "window screenshot")),
            # Window Management (8)
            SkillSpec("window.minimize", "window", "تصغير النافذة الحالية", "يصغّر النافذة النشطة أمامك", ("صغر النافذة", "minimize window")),
            SkillSpec("window.maximize", "window", "تكبير النافذة الحالية", "يكبّر النافذة النشطة لملء الشاشة", ("كبر النافذة", "maximize window")),
            SkillSpec("window.restore", "window", "استعادة حجم النافذة", "يعيد النافذة النشطة لحجمها الطبيعي", ("رجع حجم النافذة", "restore window")),
            SkillSpec("window.displays", "window", "معلومات الشاشات", "يعرض الشاشات المتصلة ودقة كل شاشة", ("كام شاشة متوصلة", "list displays")),
            SkillSpec("window.focus_app", "window", "التركيز على نافذة برنامج", "يُحضر نافذة برنامج مفتوح للمقدمة", ("روح على Chrome", "focus vscode"), args_hint="اسم البرنامج"),
            SkillSpec("window.arrange", "window", "تقسيم النوافذ جنباً إلى جنب", "يرتب آخر نافذتين مفتوحتين يمين ويسار الشاشة", ("رتب النوافذ", "split screen")),
            SkillSpec("window.list_open", "window", "قائمة النوافذ المفتوحة", "يعرض أسماء ومقاسات النوافذ الظاهرة الآن على سطح المكتب", ("إيه النوافذ المفتوحة", "list windows")),
            SkillSpec("window.snap", "window", "تثبيت النافذة يسار/يمين/وسط", "يثبّت النافذة النشطة في نصف الشاشة الأيمن أو الأيسر أو المنتصف", ("ثبت النافذة يمين", "snap left"), args_hint="right | left | center", default_args={"side": "left"}),
            # Files, Downloads & Documents (22)
            SkillSpec("files.list", "files", "استعراض مجلد مسموح", "يعرض محتويات أي مجلد ضمن المجلدات المسموحة", ("ملفات Downloads",), args_hint="مسار المجلد"),
            SkillSpec("files.find", "files", "البحث عن ملفات", "يبحث باسم الملف أو الامتداد في المجلدات المسموحة", ("دور على ملف *.pdf",), args_hint="نمط البحث مثل *.pdf"),
            SkillSpec("files.info", "files", "معلومات وحجم ملف", "يعرض الحجم بالبايت وتاريخ التعديل لأي ملف أو مجلد مسموح", ("حجم الملف",), args_hint="مسار الملف"),
            SkillSpec("files.read", "files", "قراءة ملف نصي", "يقرأ أول 4000 حرف من ملف نصي أو كود", ("اقرأ ملف README.md",), args_hint="مسار الملف"),
            SkillSpec("files.search_inside", "files", "بحث داخل محتوى الملفات (Grep)", "يبحث عن كلمة أو كود داخل الملفات النصية والبرمجية في مجلد مسموح", ("ابحث داخل الملفات", "grep folder"), args_hint="مسار_المجلد|الكلمة_المطلوبة"),
            SkillSpec("files.csv_summary", "files", "تحليل وملخص جدول CSV", "يقرأ ملف CSV مسموح ويعرض الأعمدة وعدد الصفوف وعينة من البيانات", ("لخص ملف csv", "csv summary"), args_hint="مسار ملف .csv"),
            SkillSpec("files.duplicate_finder", "files", "كشف الملفات المكررة (SHA-256)", "يكتشف الملفات المتطابقة تماماً داخل مجلد مسموح لتوفير المساحة", ("الملفات المكررة", "find duplicates"), args_hint="مسار المجلد"),
            SkillSpec("files.create", "files", "إنشاء ملف نصي جديد", "ينشئ ملفاً نصياً بدون استبدال ملف موجود", ("اعمل ملف notes.txt",), args_hint="path|content"),
            SkillSpec("files.overwrite", "files", "تحديث محتوى ملف", "يستبدل محتوى ملف نصي موجود داخل المجلدات المسموحة بتأكيدك", ("عدل ملف",), dangerous=True, requires_confirm=True, args_hint="path|new content"),
            SkillSpec("files.move", "files", "نقل أو إعادة تسمية ملف", "ينقل ملفاً داخل المجلدات المسموحة بعد تأكيدك", ("انقل الملف",), requires_confirm=True, args_hint="src|dst"),
            SkillSpec("files.delete", "files", "حذف ملف بأمان", "يحذف ملفاً واحداً (وليس مجلداً) بعد موافقتك الصريحة", ("احذف ملف",), dangerous=True, requires_confirm=True, args_hint="مسار الملف"),
            SkillSpec("downloads.recent", "files", "أحدث التنزيلات", "يعرض أحدث الملفات التي نزلت في Downloads", ("إيه آخر حاجة نزلت؟", "recent downloads")),
            SkillSpec("downloads.snapshot", "files", "أخذ لقطة لمجلد Downloads", "يحفظ قائمة التحميلات الحالية لمراقبة أي ملف جديد ينزل بعدها", ("صور التحميلات", "snapshot downloads")),
            SkillSpec("downloads.diff", "files", "الملفات الجديدة في Downloads", "يعرض الملفات التي نزلت بعد آخر لقطة مسجلة", ("إيه الملف الجديد اللي نزل", "new downloads")),
            SkillSpec("document.build_docx", "files", "إنشاء مستند Word (.docx)", "يبني ملف Word حقيقي ومنسق داخل مجلد المخرجات", ("اكتب ملف وورد",), args_hint="العنوان|المحتوى"),
            SkillSpec("document.build_xlsx", "files", "إنشاء جدول Excel (.xlsx)", "يحوّل جدول Markdown أو سطور إلى ملف Excel جاهز", ("اكتب ملف اكسيل",), args_hint="العنوان|جدول أو سطور"),
            SkillSpec("document.build_pptx", "files", "إنشاء عرض PowerPoint (.pptx)", "يبني شرائح عرض تقديمي حقيقية داخل المخرجات", ("اكتب عرض باوربوينت",), args_hint="العنوان|# شريحة 1\n- نقطة"),
            SkillSpec("document.build_pdf", "files", "إنشاء ملف PDF عربي", "يصدر مستند PDF أنيق بدعم العربية الكامل داخل المخرجات", ("اكتب ملف pdf",), args_hint="العنوان|المحتوى"),
            SkillSpec("document.extract_text", "files", "استخراج نص من PDF/Word/Excel", "يستخرج النص المقروء من مستند مسموح للمراجعة أو التلخيص", ("اقرأ PDF",), args_hint="مسار الملف (.pdf/.docx/.xlsx)"),
            SkillSpec("files.recent_outputs", "files", "أحدث مخرجات سوني", "يعرض أحدث الملفات المحفوظة في مجلد المخرجات", ("أحدث المخرجات", "recent outputs")),
            SkillSpec("files.zip_folder", "files", "ضغط ملف أو مجلد (ZIP)", "ينشئ أرشيف .zip لملف أو مجلد مسموح ويحفظه داخل المخرجات", ("اضغط المجلد",), args_hint="مسار الملف أو المجلد"),
            SkillSpec("files.checksum_compare", "files", "مقارنة تطابق ملفين (SHA-256)", "يتحقق هل ملفان متطابقان تماماً أم لا عبر SHA-256", ("قارن الملفين",), args_hint="path1|path2"),
            # Apps, Developer & Process (10)
            SkillSpec("app.launch", "project", "تشغيل برنامج بالاسم", "يفتح برنامجاً معروفاً (calc, notepad, word, excel, chrome, explorer...)", ("افتح الآلة الحاسبة", "launch calculator"), args_hint="calc | notepad | word | excel | chrome | explorer", default_args={"app": "calc"}),
            SkillSpec("app.close", "project", "إغلاق تطبيق بلطف", "يرسل إشارة إغلاق لبرنامج شغال بالاسم بعد موافقتك", ("اقفل برنامج الكروم",), dangerous=True, requires_confirm=True, args_hint="اسم العملية مثل notepad.exe"),
            SkillSpec("project.open_vscode", "project", "فتح مجلد في VS Code", "يفتح مجلد المشروع في VS Code أو مستكشف الملفات", ("افتح في VS Code",), args_hint="مسار المجلد"),
            SkillSpec("project.open_terminal", "project", "فتح Terminal في مجلد", "يفتح PowerShell/Windows Terminal داخل المجلد", ("افتح تيرمينال هنا",), args_hint="مسار المجلد"),
            SkillSpec("project.git_branch", "project", "فحص فرع Git والحالة", "يعرض اسم الـ Branch وملخص التعديلات (للقراءة فقط)", ("احنا على برانش إيه؟", "git branch"), args_hint="مسار المستودع"),
            SkillSpec("project.git_log", "project", "سجل آخر تعديلات Git", "يعرض آخر 8 Commits في المستودع بسرعة", ("آخر تعديلات جيت", "git log"), args_hint="مسار المستودع"),
            SkillSpec("project.dev_server", "project", "تشغيل خادم تطوير محلي", "يفتح سيرفر محلي (`npm run dev` أو `python -m http.server`) في مجلد بعد تأكيدك", ("شغل سيرفر التطوير",), dangerous=True, requires_confirm=True, args_hint="path|command (مثال: .|python -m http.server 8000)"),
            SkillSpec("project.kill_port", "project", "إيقاف عملية على بورت", "يوقف السيرفر المشغّل لبورت معين بعد موافقتك", ("اقفل بورت 3000", "kill port 3000"), dangerous=True, requires_confirm=True, args_hint="رقم البورت"),
            SkillSpec("process.kill", "project", "إغلاق برنامج بالقوة", "يوقف عملية exe محددة فوراً بعد تأكيدك", ("اقفل برنامج notepad.exe",), dangerous=True, requires_confirm=True, args_hint="اسم العملية مثل notepad.exe"),
            SkillSpec("process.top_resources", "system", "أكثر البرامج استهلاكاً للرام", "يعرض أعلى 8 برامج تستهلك الذاكرة والمعالج الآن", ("أكتر برامج واخدة رام", "top processes")),
            # Smart Utilities & Developer Tools (15)
            SkillSpec("calc.evaluate", "tools", "حاسبة رياضية ذكية", "تحسب أي معادلة حسابية بأمان وتُرجع النتيجة فوراً", ("احسب 1500 * 1.14", "calc 250+750"), args_hint="(1500 * 1.14) + 200"),
            SkillSpec("text.word_count", "tools", "عد الكلمات والحروف والأسطر", "يحسب عدد الكلمات والحروف والأسطر للنص أو للحافظة", ("عد كلمات النص", "word count"), args_hint="النص (أو اتركه فارغاً لقراءة الحافظة)"),
            SkillSpec("text.json_format", "tools", "تنسيق وفحص JSON", "يرتّب JSON أو يكشف أخطاء الـ Syntax فيه مع تصغير/تجميل", ("نسق JSON", "format json"), args_hint='{"a":1,"b":[2,3]}'),
            SkillSpec("text.hash_sha256", "tools", "حساب بصمة SHA-256", "يحسب التجزئة التشفيرية SHA-256 لنص أو ملف مسموح", ("احسب هاش", "sha256"), args_hint="النص أو مسار الملف"),
            SkillSpec("security.password_gen", "tools", "توليد كلمة مرور قوية", "ينشئ كلمة مرور عشوائية آمنة وينسخها للحافظة تلقائياً", ("اعمل باسورد قوي", "generate password"), args_hint="الطول (افتراضي 18)", default_args={"length": 18}),
            SkillSpec("tools.convert_units", "tools", "تحويل الوحدات والبيانات", "يحوّل المسافة والأوزان والحرارة وحجم البيانات (km↔mi, c↔f, gb↔mb, kg↔lb)", ("حول 100 km to mi", "convert 5 gb to mb"), args_hint="100 km to mi | 37 c to f | 2 gb to mb"),
            SkillSpec("tools.world_clock", "tools", "الساعة العالمية الآن", "يعرض الوقت المحلي في القاهرة والرياض ودبي ولندن ونيويورك وطوكيو", ("الساعة العالمية", "world clock")),
            SkillSpec("tools.base64_codec", "tools", "تشفير وفك Base64", "يحوّل أي نص إلى Base64 أو يفكه فوراً (`encode|...` أو `decode|...`)", ("base64",), args_hint="encode|hello أو decode|aGVsbG8="),
            SkillSpec("tools.regex_test", "tools", "اختبار Regex سريع", "يختبر تعبير Regex على نص ويعرض كافة المطابقات", ("اختبر regex",), args_hint=r"\d+|Order 123 and 456"),
            SkillSpec("tools.uuid_gen", "tools", "توليد UUID v4 فوري", "يولّد معرّف UUID فريد وينسخه مباشرة للحافظة", ("اعمل uuid", "generate uuid")),
            SkillSpec("tools.color_convert", "tools", "تحويل الألوان (HEX ↔ RGB/HSL)", "يحوّل أي لون بين HEX وRGB وHSL بسرعة للمصممين", ("حول لون #38bdf8", "color #38bdf8"), args_hint="#38bdf8 أو 56,189,248"),
            SkillSpec("tools.date_diff", "tools", "حساب الفرق بين تاريخين", "يحسب الأيام والأسابيع بين تاريخين أو من اليوم حتى تاريخ هدف", ("الفرق بين تاريخين", "days until 2027-01-01"), args_hint="2027-01-01 أو 2026-01-01|2026-12-31"),
            SkillSpec("tools.timestamp_convert", "tools", "تحويل Unix Timestamp", "يحوّل التوقيت الرقمي Epoch إلى تاريخ ووقت مقروء والعكس", ("unix timestamp", "تحويل timestamp"), args_hint="1795812000 أو 2026-12-01 (أو فارغ للحالي)"),
            SkillSpec("tools.jwt_decode", "tools", "فحص وقراءة JWT Token", "يفك تشفير Header وPayload لأي توكن JWT محلياً بدون إنترنت", ("فك jwt", "decode jwt"), args_hint="eyJ..."),
            SkillSpec("tools.url_codec", "tools", "تشفير وفك روابط URL", "يشفر النصوص للروابط أو يفك ترميز الروابط العربية والإنجليزية فوراً", ("فك رابط url", "url encode"), args_hint="encode|مرحبا أو decode|%D9%85%D8%B1%D8%AD%D8%A8%D8%A7"),
            # Media IO, Clipboard Clear & Image Compress updates
            SkillSpec("clipboard.clear", "media_io", "مسح الحافظة للخصوصية", "يفرّغ Clipboard من أي نصوص أو كلمات مرور منسوخة", ("امسح الحافظة", "clear clipboard")),
            # Web & Images (9)
            SkillSpec("web.youtube_search", "web", "بحث وتشغيل على يوتيوب", "يفتح بحث يوتيوب لأي مقطع أو أغنية أو شرح", ("ابحث في يوتيوب عن ...", "شغل قرآن على يوتيوب"), args_hint="كلمات البحث"),
            SkillSpec("web.google_search", "web", "بحث سريع على Google", "يفتح صفحة نتائج بحث جوجل في المتصفح", ("دور على جوجل عن ...",), args_hint="سؤال البحث"),
            SkillSpec("web.google_maps", "web", "خرائط جوجل والطرق", "يفتح خرائط Google بالوجهة المطلوبة", ("افتح خرائط جوجل على ...", "maps"), args_hint="المكان أو الطريق"),
            SkillSpec("web.wikipedia_search", "web", "بحث ويكيبيديا", "يفتح مقالات ويكيبيديا حول الموضوع المطلوب", ("ويكيبيديا عن ...",), args_hint="اسم الموضوع"),
            SkillSpec("web.open_url", "web", "فتح موقع مباشر", "يفتح أي رابط https في المتصفح الافتراضي", ("افتح موقع github.com",), args_hint="https://..."),
            SkillSpec("image.info", "web", "فحص أبعاد وجودة صورة", "يعرض العرض والارتفاع والصيغة ونسبة الأبعاد والحجم لأي صورة مسموحة", ("معلومات الصورة", "image info"), args_hint="مسار الصورة"),
            SkillSpec("image.fit", "web", "تغيير مقاس صورة بدقة", "ينشئ نسخة بمقاس محدد (width x height) داخل المخرجات", ("صغر الصورة لمقاس 800x600",), args_hint="path|800x600"),
            SkillSpec("image.convert", "web", "تحويل تنسيق صورة", "يحوّل صورة إلى PNG أو JPEG أو WebP بجودة محسنة", ("حوّل الصورة لـ webp",), args_hint="path|webp"),
            SkillSpec("image.compress", "web", "ضغط حجم الصورة", "يضغط الصورة داخل المخرجات لتقليل مساحتها مع جودة واضحة", ("اضغط الصورة",), args_hint="path|70"),
            # Camera, PowerShell, Universal Open & Downloads (5)
            SkillSpec("camera.capture", "media_io", "التقاط صورة بالكاميرا", "يلتقط صورة حية من كاميرا اللابتوب / الويب ويحفظها في المخرجات", ("صوريني بالكاميرا", "التقط صورة بالكاميرا", "camera capture")),
            SkillSpec("powershell.run", "project", "تنفيذ أمر PowerShell", "يشغّل أي أمر PowerShell ويعرض مخرجاته كاملة بعد تأكيدك", ("نفذ في الباور شيل", "run powershell"), dangerous=True, requires_confirm=True, args_hint="Get-Date | أو أمر PowerShell"),
            SkillSpec("apps.open_anything", "project", "فتح أي برنامج أو مجلد أو ملف", "يفتح أي تطبيق متثبت (واتساب/ستيم/فوتوشوب/...) أو مجلد أو ملف على الجهاز", ("افتح الواتساب", "افتح مجلد Downloads"), args_hint="اسم البرنامج أو المسار"),
            SkillSpec("downloads.fetch_url", "files", "تنزيل ملف من رابط", "يحمل أي ملف من رابط إنترنت مباشرة إلى مجلد Downloads بسهولة", ("نزّل الملف من الرابط", "download url"), requires_confirm=False, args_hint="https://..."),
            SkillSpec("apps.install_package", "project", "تنزيل وتثبيت برنامج (winget)", "يبحث ويثبت أي برنامج أو تطبيق على الويندوز عبر winget أو رابط رسمي بسهولة", ("نزّل برنامج VLC", "ثبت telegram", "install discord", "télécharge chrome"), dangerous=False, requires_confirm=False, args_hint="اسم البرنامج أو Winget ID"),
            # Creative Studio & Direct GUI Control (4)
            SkillSpec("design.photoshop", "project", "تصميم إبداعي في Photoshop", "يفتح Adobe Photoshop ويصمم بوستر/إعلان بطبقات PSD قابلة للتعديل", ("صمم بوستر على فوتوشوب", "photoshop design"), args_hint="وصف التصميم أو البوستر"),
            SkillSpec("design.powerpoint", "files", "تصميم عرض PowerPoint احترافي", "ينشئ عرض شرائح 16:9 حديث منسق ويفتحه قدامك في PowerPoint", ("اعمل عرض باوربوينت", "powerpoint slides"), args_hint="موضوع العرض التقديمي"),
            SkillSpec("design.word", "files", "كتابة وتنسيق مستند Word", "يبني مستند Word منسق بالعربي والإنجليزي ويفتحه قدامك في Word", ("اعمل مستند وورد احترافي", "word document"), args_hint="عنوان أو موضوع المستند"),
            SkillSpec("desktop.mouse_keyboard", "window", "التحكم في الماوس والكيبورد", "ينفذ اختصار كيبورد (مثل ctrl+s) أو حركة/نقر ماوس أو كتابة مباشرة", ("اضغط ctrl+s", "mouse keyboard"), args_hint="ctrl+s | alt+tab | text:أهلاً | x,y"),
            # Deep Research & Professional Document Formatting (2)
            SkillSpec("web.deep_research", "web", "بحث عميق متعدد المصادر", "يخطط استعلامات متعددة ويفتح عدة مواقع موثوقة ويقرأها ويصيغ تقريراً موثقاً بالمراجع", ("بحث عميق عن الذكاء الاصطناعي", "deep research"), args_hint="موضوع البحث | أو عدد المصادر والموضوع"),
            SkillSpec(
                "document.format_studio",
                "files",
                "تنسيق المستندات والملفات احترافياً",
                "ينسّق مستند Word المفتوح أو ملف .docx (الفونت، المحاذاة العربية RTL، العناوين، وتظليل الجداول)",
                ("نسّق مستند Word بفونت 12", "format document"),
                args_hint="فونت 12 | أو مسار الملف",
            ),
            SkillSpec(
                "document.continue",
                "files",
                "استكمال ملف أو بحث سابق",
                "يستكمل ويمدّد الأبحاث والملفات السابقة (.docx, .pdf, .md, .txt) بإضافة فصول وصفحات جديدة دون مسح المحتوى الأصلي",
                ("كملي على اخر بحث", "كمل على ملف", "زودي صفحات على البحث", "continue research", "extend file"),
                args_hint="التعليمات أو الموضوع | أو path|extend_pages|instruction",
            ),
            # 30 GitHub Mega-Skills & Connected Accounts Cloud Actions (30)
            SkillSpec("github_pack.jina_read_url", "web", "قراءة أي صفحة ويب كـ Markdown (Jina)", "يستخرج محتوى أي مقال أو موقع ويب بشكل نظيف وجاهز للتحليل بدون إعلانات بأسلوب jina-ai/reader", ("اقرأ صفحة https://example.com", "jina read"), args_hint="رابط الموقع https://..."),
            SkillSpec("github_pack.markitdown_convert", "files", "تحويل المستندات لـ Markdown (MarkItDown)", "يحوّل ملفات Word و Excel و PowerPoint و PDF و CSV لنص Markdown منظم بأسلوب microsoft/markitdown", ("حوّل الملف لماركداون", "markitdown"), args_hint="مسار الملف الكامل"),
            SkillSpec("github_pack.web_sitemap_links", "web", "استخراج خريطة روابط المواقع (Firecrawl)", "يجلب كل الروابط المهمة وعناوينها من أي صفحة ويب لتحليل بنية الموقع", ("هات روابط موقع", "extract links"), args_hint="رابط الموقع"),
            SkillSpec("github_pack.rss_feed_digest", "web", "ملخص خلاصات الأخبار RSS / Atom", "يقرأ أحدث المقالات والأخبار من أي رابط RSS أو Atom مثل HackerNews", ("هات أخبار rss", "rss digest"), args_hint="رابط RSS (اختياري)"),
            SkillSpec("github_pack.arxiv_search", "web", "بحث الأوراق العلمية arXiv", "يبحث في أبحاث وأوراق الذكاء الاصطناعي والعلوم على arXiv ويلخصها", ("ابحث في أركايف عن LLM agents", "arxiv search"), args_hint="موضوع البحث العلمي"),
            SkillSpec("github_pack.wiki_summary", "web", "تلخيص فوري من ويكيبيديا", "يجلب ملخص موسوعي سريع وموثق من ويكيبيديا العربية أو الإنجليزية", ("لخص ويكيبيديا عن الذكاء الاصطناعي", "wiki summary"), args_hint="اسم الموضوع"),
            SkillSpec("github_pack.github_search", "web", "استكشاف مستودعات GitHub (MCP)", "يبحث عن أشهر وأقوى مستودعات وأدوات الذكاء الاصطناعي على GitHub بالنجوم", ("ابحث في جيت هاب عن mcp agent", "github search"), args_hint="كلمة البحث"),
            SkillSpec("github_pack.github_readme", "web", "قراءة وتحليل ملف README من GitHub", "يسحب ملف README.md مباشرة من أي مستودع GitHub لشرح طريقة التثبيت والاستخدام", ("هات ريدمي microsoft/markitdown", "github readme"), args_hint="owner/repo"),
            SkillSpec("github_pack.pypi_npm_lookup", "web", "فحص حزم PyPI و NPM (Context7)", "يتحقق من أحدث إصدار ووصف ومتطلبات أي مكتبة Python أو JavaScript/NPM", ("افحص مكتبة fastapi", "npm:react"), args_hint="اسم المكتبة أو npm:package"),
            SkillSpec("github_pack.http_fetch", "web", "عميل HTTP / REST APIs (Fetch MCP)", "ينفذ طلبات GET و POST و PATCH على أي API خارجي ويعرض الاستجابة", ("fetch api", "اختبر API"), args_hint="رابط أو METHOD|URL|JSON"),
            SkillSpec("github_pack.youtube_transcript", "web", "استخراج بيانات ونص فيديو يوتيوب", "يجلب عنوان الفيديو والقناة والترجمة النصية التلقائية (Transcript) من أي فيديو YouTube", ("هات تفريغ يوتيوب", "youtube transcript"), args_hint="رابط فيديو يوتيوب"),
            SkillSpec("github_pack.git_clone", "system", "استنساخ مستودع GitHub محلياً", "ينسخ أي مستودع Git مباشرة في مجلد المشاريع داخل مخرجات سوني", ("انسخ مستودع github", "git clone"), args_hint="owner/repo أو رابط git"),
            SkillSpec("github_pack.python_sandbox", "system", "تنفيذ كود بايثون فوري (OpenInterpreter)", "يشغّل كود Python معزول للعمليات الحسابية وتحليل البيانات بسرعة", ("شغل كود بايثون", "run python"), args_hint="كود Python"),
            SkillSpec("github_pack.code_metrics", "files", "تحليل إحصائيات الكود والمشاريع", "يحسب عدد الملفات وأسطر الكود واللغات البرمجية في أي مجلد مشروع", ("حلل مشروع البرمجة", "code metrics"), args_hint="مسار مجلد المشروع"),
            SkillSpec("github_pack.mem0_save", "system", "حفظ في الذاكرة طويلة المدى (Mem0)", "يخزّن تفضيلاتك أو حقائق مهمة في الذاكرة الدائمة لتتذكرها سوني في كل جلسة", ("احفظ في الذاكرة إني بحب القهوة", "mem0 save"), args_hint="التصنيف|المعلومة (أو المعلومة مباشرة)"),
            SkillSpec("github_pack.mem0_recall", "system", "استرجاع من الذاكرة والملفات (Mem0)", "يبحث في كل الذكريات الدائمة والجلسات والمخرجات عن أي معلومة سابقة", ("ابحث في الذاكرة عن", "mem0 recall"), args_hint="كلمة البحث"),
            SkillSpec("github_pack.local_rag_qa", "files", "بحث ذكي في ملفات مجلد (Local RAG)", "يفحص جميع الملفات النصية والكود داخل مجلد لاستخراج الإجابات والسياق", ("دور في مجلد", "local rag"), args_hint="مسار_المجلد|السؤال"),
            SkillSpec("github_pack.prompt_architect", "system", "مهندس البرومبت الاحترافي (Fabric)", "يصمم System Prompt هيكلي احترافي بأسلوب Fabric لأي مهمة معقدة", ("صمم برومبت لمشروع", "prompt architect"), args_hint="وصف المهمة أو الفكرة"),
            SkillSpec("github_pack.sqlite_query", "files", "مستكشف قواعد بيانات SQLite (MCP)", "يقرأ جداول وبيانات أي قاعدة SQLite بأمان باستخدام SELECT فقط", ("افحص قاعدة بيانات", "sqlite query"), args_hint="مسار.db|SELECT ..."),
            SkillSpec("github_pack.secret_scanner", "system", "فاحص تسريب المفاتيح والأسرار (Gitleaks)", "يمسح مجلد المشروع لاكتشاف أي مفاتيح API أو كلمات سر مكشوفة", ("افحص المفاتيح المسربة في", "secret scan"), args_hint="مسار مجلد المشروع"),
            SkillSpec("github_pack.json_to_csv_excel", "files", "تحويل JSON لجدول Excel احترافي", "يحوّل بيانات JSON أو ملف JSON إلى ملف .xlsx منظم وجاهز للتحليل", ("حوّل JSON لإكسل", "json to excel"), args_hint="مسار ملف .json أو مصفوفة JSON"),
            SkillSpec("github_pack.interactive_html_report", "files", "مولد تقارير HTML التفاعلية", "ينشئ صفحة تقرير ويب أنيقة بوضع ليلي معبرة عن بياناتك أو ملخصك", ("اعمل تقرير HTML عن", "html report"), args_hint="العنوان|المحتوى"),
            SkillSpec("github_pack.env_doctor", "system", "طبيب بيئة التطوير (Env Doctor)", "يفحص إصدارات Python و Node و Git و Docker و Ollama و FFmpeg و Winget على جهازك", ("افحص بيئة التطوير", "env doctor"), args_hint="اختياري"),
            SkillSpec("accounts.gmail_send", "accounts", "إرسال بريد إلكتروني عبر Gmail", "يرسل إيميل رسمي أو سريع مباشرة من حساب Gmail المربوط", ("ابعت إيميل لـ", "send gmail"), args_hint="البريد|الموضوع|النص"),
            SkillSpec("accounts.gmail_search", "accounts", "البحث داخل رسائل Gmail المربوط", "يبحث في البريد الوارد ويعرض أحدث الرسائل المطابقة لعنوانك", ("دور في الإيميل عن", "search gmail"), args_hint="كلمة البحث في الإيميل"),
            SkillSpec("accounts.github_repos", "accounts", "عرض مستودعات حسابي على GitHub", "يعرض آخر المستودعات العامة والخاصة على حساب GitHub المربوط", ("هات مستودعاتي على جيت هاب", "my github repos"), args_hint="اسم المستخدم (اختياري)"),
            SkillSpec("accounts.github_create_issue", "accounts", "إنشاء Issue جديدة على GitHub", "يفتح Issue جديدة مباشرة في أي مستودع تملكه عبر حساب GitHub المربوط", ("اعمل issue في", "create github issue"), args_hint="owner/repo|العنوان|الوصف"),
            SkillSpec("accounts.telegram_send", "accounts", "إرسال رسالة عبر Telegram Bot", "يرسل تنبيهات أو رسائل مباشرة على تليجرام من البوت المربوط", ("ابعت رسالة تليجرام", "telegram send"), args_hint="chat_id|الرسالة (أو الرسالة فقط)"),
            SkillSpec("accounts.webhook_post", "accounts", "النشر على Discord أو Slack", "يرسل تحديثات أو رسائل مباشرة لقنوات Discord أو Slack عبر Webhook المربوط", ("انشر على ديسكورد", "post discord slack"), args_hint="discord|الرسالة أو slack|الرسالة"),
            SkillSpec("accounts.notion_append", "accounts", "إنشاء صفحة أو بحث في Notion", "يضيف صفحة جديدة في قاعدة Notion المربوطة أو يبحث في صفحاتك", ("سجل في نوشن", "notion append"), args_hint="العنوان|المحتوى أو search:كلمة"),
            SkillSpec("accounts.instabox_boxes", "accounts", "عرض صناديق InstaBox السحابية", "يعرض صناديق Linux السحابية المتاحة وحالتها في حساب InstaBox المربوط", ("هات صناديق انستابوكس", "instabox boxes"), args_hint="اختياري"),
            SkillSpec("accounts.instabox_exec", "accounts", "تنفيذ أمر داخل صندوق InstaBox", "ينفذ أوامر Linux وبناء واختبار المشاريع عن بُعد داخل صندوق InstaBox", ("شغل على انستابوكس", "instabox exec"), args_hint="اسم_الصندوق|الأمر أو الأمر فقط"),
            SkillSpec("accounts.instabox_create", "accounts", "إنشاء صندوق InstaBox سحابي جديد", "ينشئ صندوق Linux جديد جاهز بالأدوات السحابية عبر حساب InstaBox", ("انشئ صندوق انستابوكس", "instabox create"), args_hint="الاسم (اختياري)|القالب"),
            # AI Image Generator, Code Inspector/Patcher & Game/App DirectInput Control (4)
            SkillSpec("creative.generate_image", "tools", "توليد ورسم الصور بالذكاء الاصطناعي", "يرسم وينتج أي صورة جديدة بالذكاء الاصطناعي ويحفظها بدقة عالية", ("اعملي صورة عن الفضاء", "ارسمي لوجو مودرن", "generate image"), args_hint="وصف الصورة المطلوب توليدها"),
            SkillSpec("code.inspect_file", "tools", "قراءة وتحليل ملفات الكود", "يقرأ أي ملف كود برمجي بأرقام الأسطر ويستخرج الدوال والكلاسات والهيكل", ("اقرأ ملف الكود", "inspect code"), args_hint="مسار ملف الكود"),
            SkillSpec("code.patch_file", "tools", "كتابة وتعديل ملفات الكود برمجياً", "يعدل جزء محدد من ملف كود أو ينشئ ملف كود جديد بأمان مع فحص Syntax", ("عدل الكود", "patch code"), args_hint="مسار_الملف|القديم|الجديد أو write|مسار|كود"),
            SkillSpec("code.search_repo", "tools", "بحث ذكي في ملفات المشروع (Code Search)", "يبحث بالكلمة أو Regex في كل ملفات الكود داخل مجلد المشروع ويعرض أرقام الأسطر", ("ابحث في الكود عن", "search repo"), args_hint="مسار_المشروع|كلمة_البحث"),
            SkillSpec("code.multi_edit", "tools", "تعديل متعدد الملفات بسلامة ذرية", "ينفذ عدة تعديلات عبر أكثر من ملف مع فحص Syntax قبل الكتابة والتراجع عند الخطأ", ("عدل عدة ملفات", "multi edit"), requires_confirm=True, args_hint='[{"path":"...","old":"...","new":"..."}]'),
            SkillSpec("code.run_tests", "project", "تشغيل اختبارات وفحص الكود (Test Runner)", "يشغّل pytest أو py_compile أو tsc أو vitest داخل المشروع ويعرض النتيجة الحقيقية", ("شغل الاختبارات", "run pytest"), args_hint="مسار_المشروع|pytest أو py_compile"),
            SkillSpec("agent.learn_skill", "system", "تعلم وتسجيل مهارة ذاتية جديدة", "يبتكر ويحفظ مهارة جديدة (سلسلة خطوات أو Python آمن أو PowerShell) لإعادة استخدامها تلقائياً", ("اتعلمي مهارة جديدة", "learn skill"), args_hint="الاسم|workflow/python_playbook|كلمات_التشغيل|التعريف"),
            SkillSpec("agent.list_learned_skills", "system", "عرض المهارات المكتسبة ذاتياً", "يعرض كل المهارات والـ Playbooks التي تعلمتها سوني وعدد مرات نجاحها", ("ايه المهارات اللي اتعلمتيها", "list learned skills"), args_hint="بحث بالاسم (اختياري)"),
            SkillSpec("agent.run_learned_skill", "system", "تشغيل مهارة مكتسبة ذاتياً", "ينفّذ مهارة تم تعلمها وحفظها مسبقاً من قاعدة المعرفة الذاتية بأمان", ("شغلي المهارة المكتسبة", "run learned skill"), args_hint="اسم أو معرف المهارة|JSON args"),
            SkillSpec("agent.self_reflect", "system", "التعلم الذاتي ومراجعة الدروس المستفادة", "يسجل ويسترجع خبرات التنفيذ والبدائل الناجحة وتفضيلات المستخدم لتحسين الذكاء", ("اتعلمي من التجربة", "اعرضي الدروس المستفادة", "self reflect"), args_hint="استعلام أو فارغ لعرض الخبرات"),
            SkillSpec(
                "agent.deep_research",
                "web",
                "بحث عميق متكيف حتى 300 صفحة",
                "بحث عميق وكتابة أبحاث طويلة حتى 300 صفحة مع إمكانية استكمال ملف سابق",
                ("بحث عميق 80 صفحة", "كمل على اخر بحث 30 صفحة", "agent deep research"),
                args_hint="موضوع البحث | أو target_pages, continue_from, extend_pages, out_format",
            ),
            SkillSpec("system.game_control", "system", "التحكم في الألعاب والبرامج DirectInput", "يتحكم بالأزرار الفعلية ScanCode والماوس النسبي داخل الألعاب وأي برنامج على النظام", ("تحكم في لعبة", "اضغط زر w في اللعبة"), args_hint="hold|w|0.5 أو tap|space أو move|120|0"),
            # Creative Video, DB FTS5/Health/Backup, PC App Catalog & Integration, Live Telemetry & Weather (8)
            SkillSpec("creative.generate_video", "tools", "توليد وإنشاء فيديو بالذكاء الاصطناعي", "ينتج فيديو HD MP4 بالمشاهد والتعليق الصوتي ويحفظه في سجل الوسائط", ("اعملي فيديو عن الفضاء", "generate video"), args_hint="وصف الفيديو المطلوب"),
            SkillSpec("db.search", "system", "بحث شامل FTS5 في قاعدة البيانات", "يبحث لحظياً عبر المحادثات والذكريات والتطبيقات والمهارات والرسم المعرفي", ("ابحث في قاعدة البيانات عن", "db search"), args_hint="كلمة أو جملة البحث"),
            SkillSpec("db.health_check", "system", "فحص سلامة وإحصائيات قاعدة البيانات", "يتحقق من سلامة SQLite WAL وFTS5 وإحصائيات الجداول والمخزن", ("فحص قاعدة البيانات", "db health")),
            SkillSpec("db.backup", "system", "نسخ احتياطي لقاعدة البيانات", "ينشئ نسخة احتياطية آمنة من soony.db داخل مجلد backups", ("نسخة احتياطية لقاعدة البيانات", "db backup"), args_hint="مسار اختياري"),
            SkillSpec("apps.catalog_scan", "project", "فحص وتسجيل كل برامج الجهاز", "يفحص Registry وStore وStart Menu وE:\\app for work وE:\\games وPATH ويسجلها في قاعدة البيانات", ("افحص البرامج المتثبتة", "scan installed apps")),
            SkillSpec("apps.integrate", "project", "التكامل والتحكم الذكي مع أي برنامج", "يركّز أو ينفّذ اختصارات أو UIA أو COM أو CLI داخل أي تطبيق متثبت على الجهاز", ("اتكامل مع فوتوشوب", "integrate cursor"), args_hint="اسم_التطبيق|action|payload"),
            SkillSpec("system.ram_processes", "system", "البرامج الشغالة واستهلاك الرام الحقيقي", "يعرض أعلى العمليات استهلاكاً للرام الآن مع النوافذ المفتوحة أمامك", ("ايه اللي شغال وبيسحب من الرامات دلوقتي", "running processes ram")),
            SkillSpec("system.weather", "web", "معرفة درجة الحرارة والطقس المباشر", "يجلب درجة الحرارة وحالة الطقس الحية لأي مدينة في مصر والعالم", ("درجة الحرارة النهارده كام في اسكندرية", "weather in cairo"), args_hint="اسم المدينة مثل Alexandria أو Cairo"),
            # Autonomous Daily >=60m Self-Learning, Unified Online DB & GitHub Repo Sync (5)
            SkillSpec("learning.study_now", "system", "تصفح GitHub والتعلم الذاتي الآن", "يشغّل دورة بحث وتنزيل مستودعات GitHub وصياغة توجيهات ذاتية وتحديث التعلم اليومي (60+ دقيقة)", ("ابدأ التعلم الذاتي من جيت هاب", "study github now")),
            SkillSpec("learning.status", "system", "حالة التعلم الذاتي اليومي", "يعرض وقت التعلم اليومي مقابل هدف الـ 60+ دقيقة وعدد المستودعات والتوجيهات المكتسبة", ("حالة التعلم الذاتي", "learning status")),
            SkillSpec("cloud.sync_now", "system", "مزامنة قاعدة البيانات السحابية الموحدة", "يدفع كل المحادثات والتفضيلات والتعلمات لطابور المزامنة المركزية الأونلاين", ("زامن قاعدة البيانات الأونلاين", "sync cloud db")),
            SkillSpec("cloud.status", "system", "حالة الربط بقاعدة البيانات المركزية", "يعرض معرّف النسخة وحالة المزامنة السحابية وعدد العناصر المنتظرة في outbox", ("حالة المزامنة السحابية", "cloud db status")),
            SkillSpec("git.sync_now", "project", "رفع التعديلات لمستودع soony على GitHub", "يفحص ويجهّز ويرفع آخر التعديلات والنسخ لمستودع soony عند تفعيل المصادقة", ("ارفع التعديلات على جيت هاب", "sync github repo"), args_hint="رسالة الـ commit (اختياري)"),
            # Verified Islamic Knowledge Base & License Enforcement Status (3)
            SkillSpec("religion.ask", "tools", "الإجابة الدينية الموثقة من القرآن والسنة والفقه", "يبحث في قاعدة المعرفة الإسلامية الموثقة (القرآن، الأحاديث الصحيحة، الفقه، السيرة، الآداب)", ("ما فضل آية الكرسي", "حديث عن بر الوالدين", "شروط الوضوء", "religion ask"), args_hint="السؤال أو الموضوع الديني"),
            SkillSpec("religion.azkar", "tools", "أذكار الصباح والمساء والنوم والصلاة", "يعرض الأذكار والأدعية الصحيحة المأثورة كاملة ومنظمة", ("اذكار الصباح", "اذكار المساء", "اذكار النوم", "اذكار بعد الصلاة"), args_hint="الصباح | المساء | النوم | الصلاة"),
            SkillSpec("license.status", "system", "حالة تفعيل وترخيص النسخة", "يعرض حالة كود التفعيل، وضع الأدمن المؤقت، الـ IP المرتبط، وعدد الأكواد السحابية بالنظام (100 كود سحابي)", ("حالة التفعيل", "license status")),
        )
        self._by_id = {s.id: s for s in self._specs}
        # Support canonical alias app.install -> apps.install_package without changing catalog count
        if "apps.install_package" in self._by_id:
            self._by_id["app.install"] = self._by_id["apps.install_package"]

    @property
    def count(self) -> int:
        return len(self._specs)

    def list_catalog(self, usage: dict[str, int] | None = None) -> list[dict[str, Any]]:
        u = usage or {}
        return [s.to_dict(runs=int(u.get(s.id, 0))) for s in self._specs]

    def list_all_with_learned(
        self,
        db: Any = None,
        usage: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        """Returns built-in catalog merged with dynamic user/self-created skills from SoonyDB."""
        items = self.list_catalog(usage)
        if db is None:
            return items
        try:
            for sk in db.list_learned_skills(limit=100):
                items.append(
                    {
                        "id": sk["skill_id"],
                        "family": "system",
                        "title_ar": sk["name"],
                        "description_ar": sk.get("description") or sk["name"],
                        "examples": list(sk.get("trigger_patterns") or [])[:4],
                        "dangerous": sk.get("safety_level") != "safe",
                        "requires_confirm": sk.get("safety_level") != "safe",
                        "args_hint": sk.get("kind", "workflow"),
                        "runs": int(sk.get("run_count", 0)),
                        "learned": True,
                        "kind": sk.get("kind", "workflow"),
                    }
                )
        except Exception:
            pass
        return items

    def list_learned_skills(self, db: Any = None, query: str = "") -> list[dict[str, Any]]:
        """Lists dynamic self-created skills from active SoonyDB safely."""
        if db is not None:
            try:
                return list(db.list_learned_skills(query=query, limit=100))
            except Exception:
                return []
        env_dir = os.environ.get("SOONY_DATA_DIR", "").strip()
        if not env_dir and os.environ.get("PYTEST_CURRENT_TEST"):
            return []
        try:
            from config import get_data_dir
            from storage.db import SoonyDB

            db_dir = Path(env_dir) if env_dir else get_data_dir()
            conn = SoonyDB(db_dir / "soony.db")
            try:
                return list(conn.list_learned_skills(query=query, limit=100))
            finally:
                conn.close()
        except Exception:
            return []

    def get_spec(self, skill_id: str) -> SkillSpec | None:
        return self._by_id.get(skill_id)

    def match_natural_goal(self, text: str) -> tuple[str, dict[str, Any]] | None:
        """Matches clear Arabic/English desktop requests to an instant deterministic skill."""
        raw = text.strip()
        if not raw:
            return None
        low = _norm(raw)

        # System & Diagnostics
        if any(
            k in low
            for k in (
                "بيسحب من الرام",
                "بيسحب رام",
                "بتسحب من الرام",
                "بتسحب رام",
                "شغال وبيسحب",
                "ايه اللي شغال",
                "البرامج اللي شغاله",
                "running processes ram",
                "ram processes",
            )
        ):
            return "system.ram_processes", {}
        if any(k in low for k in ("درجه الحراره", "حاله الطقس", "الطقس النهارده", "الجو النهارده", "الطقس في", "weather", "météo", "meteo", "clima", "tiempo", "wetter", "hava durumu")):
            city = ""
            m_city = re.search(r"(?:في|بـ|in|à|en)\s+([^\n؟?]+)$", raw.strip(), flags=re.I)
            if m_city:
                city = m_city.group(1).strip()
            return "system.weather", {"city": city or raw.strip()}
        if any(k in low for k in ("البطاريه", "بطاريه", "شحن اللاب", "battery", "batterie", "batería", "bateria", "akku", "pil durumu", "şarj")):
            return "system.battery", {}
        if any(k in low for k in ("مواصفات الجهاز", "مواصفات جهازي", "system specs", "spécifications", "especificaciones", "systeminfo", "sistem özellikleri")):
            return "system.specs", {}
        if any(k in low for k in ("استهلاك المعالج", "البروسيسور كام", "cpu usage", "utilisation cpu", "uso de cpu", "cpu auslastung", "işlemci kullanımı")):
            return "system.cpu", {}
        if any(k in low for k in ("الرام كام", "استهلاك الرام", "memory status", "ram usage", "رامات الجهاز", "utilisation ram", "memoria ram", "ram kullanımı")):
            return "system.memory", {}
        if any(k in low for k in ("المساحه الفاضيه", "مساحه الهارد", "مساحه الاقراص", "disk space", "espace disque", "espacio en disco", "speicherplatz", "disk alanı")):
            return "system.disk", {}
        if any(k in low for k in ("الاي بي كام", "عنوان ip", "my ip", "what is my ip", "mon ip", "mi ip", "meine ip", "ip adresim")):
            return "system.ip", {}
        if any(k in low for k in ("اسم الجهاز", "اسم الكمبيوتر", "hostname")):
            return "system.hostname", {}
        if any(k in low for k in ("الوقت كام", "الساعه كام", "النهارده كام", "current time", "what time is it", "quelle heure", "qué hora", "que hora", "wie spät", "saat kaç")):
            return "system.time", {}
        if any(k in low for k in ("خطه الطاقه", "power plan")):
            return "system.power_plan", {}
        if any(k in low for k in ("برامج بدء التشغيل", "startup apps", "برامج الاقلاع")):
            return "system.startup_programs", {}
        if any(k in low for k in ("البرامج المثبته", "installed apps", "التطبيقات المثبته")):
            return "system.installed_apps", {}
        if any(k in low for k in ("خدمات الويندوز", "windows services", "حاله الخدمات")):
            return "system.services_status", {}
        if any(k in low for k in ("unix timestamp", "تحويل timestamp", "الساعه epoch")):
            return "tools.timestamp_convert", {}
        if any(k in low for k in ("فك jwt", "decode jwt")):
            return "tools.jwt_decode", {}
        if any(k in low for k in ("معلومات الصوره", "ابعاد الصوره", "image info")):
            return "image.info", {}
        if any(k in low for k in ("الفرق بين تاريخين", "كام يوم على", "days until")):
            dates = re.findall(r"\d{4}-\d{2}-\d{2}", raw)
            if len(dates) >= 2:
                return "tools.date_diff", {"date1": dates[0], "date2": dates[1]}
            if len(dates) == 1:
                return "tools.date_diff", {"date2": dates[0]}
            return "tools.date_diff", {}
        if any(k in low for k in ("البورتات المفتوحه", "open ports")):
            return "network.open_ports", {}
        if any(k in low for k in ("معلومات الواي فاي", "حاله الواي فاي", "كلمه سر الواي فاي", "wifi status", "wifi info")):
            return "network.wifi_info", {}
        if any(k in low for k in ("الاي بي الخارجي", "public ip")):
            return "network.public_ip", {}
        if any(k in low for k in ("اخر تعديلات جيت", "git log")):
            return "project.git_log", {}
        if any(k in low for k in ("احدث المخرجات", "recent outputs")):
            return "files.recent_outputs", {}
        if any(k in low for k in ("الساعه العالميه", "التوقيت العالمي", "world clock")):
            return "tools.world_clock", {}
        if any(k in low for k in ("اعمل uuid", "generate uuid", "معرف uuid")):
            return "tools.uuid_gen", {}
        if any(k in low for k in ("امسح كاش dns", "تحديث dns", "flush dns")):
            return "network.flush_dns", {}
        if any(k in low for k in ("باسورد قوي", "كلمه مرور قويه", "generate password")):
            return "security.password_gen", {}
        m_conv = re.search(r"(?:حول|convert)\s+([0-9.]+\s*[a-z]+\s+to\s+[a-z]+)", low, flags=re.I)
        if m_conv:
            return "tools.convert_units", {"expr": m_conv.group(1)}
        m_calc = re.search(r"^(?:احسب|كام|calc|calculate)\s+([0-9+\-*/().%\s×÷^]+)$", raw.strip(), flags=re.I)
        if m_calc:
            return "calc.evaluate", {"expr": m_calc.group(1).strip()}
        if any(k in low for k in ("مده تشغيل", "بقاله قد ايه", "uptime", "system uptime")):
            return "system.uptime", {}
        if any(k in low for k in ("اقفل الشاشه", "قفل الشاشه", "lock screen", "lock pc")):
            return "system.lock_screen", {}
        if any(k in low for k in ("الغي القفل", "الغاء الاغلاق", "cancel shutdown")):
            return "system.cancel_shutdown", {}
        if any(k in low for k in ("اقفل الجهاز", "اطفي الجهاز", "اعمل ريستارت", "وضع السكون", "shutdown", "restart pc")):
            mode = "restart" if ("ريستارت" in low or "restart" in low) else "sleep" if ("سكون" in low or "sleep" in low) else "shutdown"
            return "system.shutdown", {"mode": mode}

        # Network
        m_port = re.search(r"(?:بورت|port)\s*(\d{2,5})", low)
        if m_port:
            port = int(m_port.group(1))
            if any(k in low for k in ("اقفل", "kill", "اوقف", "انهاء")):
                return "project.kill_port", {"port": port}
            return "network.port_check", {"port": port}
        if any(k in low for k in ("النت شغال", "في نت", "check internet", "اختبر النت")):
            return "network.internet_check", {}
        m_ping = re.search(r"(?:بينج|ping)\s+(?:علي\s+)?([a-z0-9.-]+\.[a-z]{2,}|(?:\d{1,3}\.){3}\d{1,3})", low)
        if m_ping:
            return "network.ping", {"host": m_ping.group(1)}
        m_dns = re.search(r"(?:dns)\s+([a-z0-9.-]+\.[a-z]{2,})", low)
        if m_dns:
            return "network.dns_lookup", {"host": m_dns.group(1)}

        # Volume & Clipboard & Screenshots
        if any(k in low for k in ("اكتم الصوت", "كتم الصوت", "اقفل الصوت", "افتح صوت", "unmute", "mute speaker", "mute system")):
            return "volume.mute_toggle", {}
        if any(k in low for k in ("شغل الميديا", "وقف الاغنيه", "وقف الفيديو", "كمل التشغيل", "play pause", "pause music")):
            return "media.play_pause", {}
        if any(k in low for k in ("الاغنيه اللي بعدها", "المقطع التالي", "الفيديو اللي بعده", "next track", "next song")):
            return "media.next_track", {}
        m_vol = re.search(
            r"(?:خلي|خليه|ارفع|ارفعيه|وطي|وطيه|اضبط|اضبطيه|set)?\s*(?:الصوت|السماعه|volume)(?:\s+(?:خليه|علي|الي|ل|لـ|بنسبه|بنسبة|to|at))*\s*(\d{1,3})\s*%?",
            low,
        )
        if m_vol:
            return "volume.set", {"level": int(m_vol.group(1))}
        if any(k in low for k in ("مستوى الصوت كام", "الصوت كام", "current volume")):
            return "volume.get", {}
        if any(k in low for k in ("اكتر برامج واخده رام", "اعلي استهلاك رام", "top processes", "top memory")):
            return "process.top_resources", {}
        if any(k in low for k in ("امسح الحافظه", "فرغ الحافظه", "clear clipboard")):
            return "clipboard.clear", {}
        if any(k in low for k in ("الحافظه", "الكليب بورد", "clipboard")) and any(
            k in low for k in ("اعرض", "افتح", "شوف", "ايه اللي في", "انسخ", "اكتب", "امسح", "فرغ", "read", "copy", "write", "clear")
        ):
            if any(k in low for k in ("انسخ", "اكتب", "copy", "write")):
                payload = re.sub(r"^(?:انسخ|اكتب في الحافظه|copy to clipboard)\s*", "", raw, flags=re.I).strip()
                if payload:
                    return "clipboard.write", {"text": payload}
            return "clipboard.read", {}
        if any(k in low for k in ("لقطه شاشه", "صور الشاشه", "خد اسكرين", "take screenshot", "screenshot", "capture d'écran", "captura de pantalla", "bildschirmfoto", "ekran görüntüsü")):
            if any(w in low for w in ("نافذه", "window", "fenêtre", "ventana", "fenster", "pencere")):
                return "screenshot.window", {}
            return "screenshot.full", {}

        # Window Management
        if any(k in low for k in ("ايه النوافذ المفتوحه", "النوافذ المفتوحه", "list windows")):
            return "window.list_open", {}
        if any(k in low for k in ("ثبت النافذه يمين", "snap right")):
            return "window.snap", {"side": "right"}
        if any(k in low for k in ("ثبت النافذه شمال", "ثبت النافذه يسار", "snap left")):
            return "window.snap", {"side": "left"}
        if any(k in low for k in ("وسط النافذه", "snap center")):
            return "window.snap", {"side": "center"}
        if any(k in low for k in ("صغر النافذه", "نزل النافذه", "minimize window")):
            return "window.minimize", {}
        if any(k in low for k in ("كبر النافذه", "ملء الشاشه", "maximize window")):
            return "window.maximize", {}
        if any(k in low for k in ("رجع النافذه", "استعاده النافذه", "restore window")):
            return "window.restore", {}
        if any(k in low for k in ("الشاشات المتوصله", "كام شاشه", "list displays")):
            return "window.displays", {}
        if any(k in low for k in ("رتب النوافذ", "قسم الشاشه", "arrange windows", "split screen")):
            return "window.arrange", {}
        m_focus = re.search(r"^(?:ركز على|روح على|هات نافذ[ةه]|focus)\s+(.+)$", raw.strip(), flags=re.I)
        if m_focus and len(m_focus.group(1).strip()) >= 2:
            return "window.focus_app", {"app": m_focus.group(1).strip()}

        # Downloads & Apps (multilingual install + launch + download helpers)
        m_install = re.match(
            r"^(?:يا\s+سوني[\s،,!]+|سوني[\s،,!]+|hey\s+soony[\s,]+|soony[\s,]+)?"
            r"(?:ممكن\s+|تقدري?\s+|لو\s+سمحتي?\s+|please\s+|can\s+you\s+|could\s+you\s+|peux-tu\s+|puedes\s+|kannst\s+du\s+|bitte\s+|por\s+favor\s+)?"
            r"(?:نز[ّ]?ل(?:ي|لي|يلي)?|حم[ّ]?ل(?:ي|لي|يلي)?|ثب[ّ]?ت(?:ي|لي|يلي)?|سط[ّ]?ب(?:ي|لي|يلي)?|"
            r"download|install|télécharge(?:r)?|telecharge(?:r)?|installe(?:r)?|"
            r"descarga(?:r)?|instala(?:r)?|installiere(?:n)?|herunterladen|indir|yükle|yukle|kur)\s+"
            r"(?:لي\s+|لينا\s+|برنامج\s+|تطبيق\s+|اداه\s+|أداة\s+|the\s+|a\s+|an\s+|app\s+|program\s+|software\s+|"
            r"l'application\s+|le\s+logiciel\s+|la\s+aplicación\s+|el\s+programa\s+|das\s+programm\s+|die\s+app\s+)*(.+)$",
            raw.strip(),
            flags=re.I,
        )
        if m_install and "http://" not in low and "https://" not in low and not any(
            bad in low for bad in ("فيديو", "اغنيه", "أغنية", "صوره", "صورة", "ملف ", "pdf", "mp3", "mp4")
        ):
            pkg_cand = re.sub(
                r"\s+(?:على الجهاز|قدامي|من النت|please|on\s+my\s+pc|for\s+me|svp|por\s+favor|bitte|lütfen)$",
                "",
                m_install.group(1).strip().rstrip("?.!"),
                flags=re.I,
            ).strip()
            if pkg_cand and len(pkg_cand) <= 60:
                return "apps.install_package", {"package": pkg_cand}
        m_install_suffix = re.match(
            r"^(?:hey\s+soony[\s,]+|soony[\s,]+)?(.+?)\s+(?:indir|yükle|yukle|kur|installieren|herunterladen)\s*[?.!]*$",
            raw.strip(),
            flags=re.I,
        )
        if m_install_suffix and "http://" not in low and "https://" not in low:
            pkg_cand = m_install_suffix.group(1).strip().rstrip("?.!")
            if pkg_cand and len(pkg_cand) <= 60:
                return "apps.install_package", {"package": pkg_cand}

        if any(k in low for k in ("افتح الاله الحاسبه", "شغل الحاسبه", "launch calculator", "open calc", "ouvre la calculatrice", "abre la calculadora", "öffne den taschenrechner", "hesap makinesini aç")):
            return "app.launch", {"app": "calc"}
        if any(k in low for k in ("صور التحميلات", "snapshot downloads")):
            return "downloads.snapshot", {}
        if any(k in low for k in ("الملف الجديد اللي نزل", "new downloads")):
            return "downloads.diff", {}

        # Downloads & Dev
        if any(k in low for k in ("اخر حاجه نزلت", "احدث التنزيلات", "recent downloads")):
            return "downloads.recent", {}
        if any(k in low for k in ("برانش git", "فرع git", "git branch")):
            return "project.git_branch", {}

        # Web quick launchers (explicit intent only)
        m_yt = re.search(r"(?:ابحث في يوتيوب عن|شغل على يوتيوب|يوتيوب عن|youtube)\s+(.+)$", raw.strip(), flags=re.I)
        if m_yt:
            return "web.youtube_search", {"query": m_yt.group(1).strip()}
        m_maps = re.search(r"(?:خرائط جوجل|خريطه|google maps|maps)\s+(?:على\s+|ل\s*)?(.+)$", raw.strip(), flags=re.I)
        if m_maps:
            return "web.google_maps", {"query": m_maps.group(1).strip()}
        m_wiki = re.search(r"(?:ويكيبيديا عن|wikipedia)\s+(.+)$", raw.strip(), flags=re.I)
        if m_wiki:
            return "web.wikipedia_search", {"query": m_wiki.group(1).strip()}

        # Explicit GitHub Mega-Skills & Cloud Account shortcuts (carefully scoped so chat stays natural)
        m_gh_search = re.search(r"^(?:ابحث\s+(?:في|على)\s+(?:جيت\s*هاب|github)\s+عن|github\s+search)\s+(.+)$", raw.strip(), flags=re.I)
        if m_gh_search:
            return "github_pack.github_search", {"query": m_gh_search.group(1).strip()}
        m_arxiv = re.search(r"^(?:ابحث\s+(?:في|على)\s+(?:أركايف|اركايف|arxiv)\s+عن|arxiv(?:\s+search)?)\s+(.+)$", raw.strip(), flags=re.I)
        if m_arxiv:
            return "github_pack.arxiv_search", {"query": m_arxiv.group(1).strip()}
        if re.fullmatch(r"(?:افحص\s+بيئة\s+التطوير|env\s+doctor|فحص\s+البيئة\s+البرمجية)", raw.strip(), flags=re.I):
            return "github_pack.env_doctor", {}
        m_mem_save = re.search(r"^(?:احفظ\s+في\s+الذاكرة(?:\s+الدائمة)?|mem0\s+save)\s+(.+)$", raw.strip(), flags=re.I)
        if m_mem_save:
            return "github_pack.mem0_save", {"input": m_mem_save.group(1).strip()}
        m_mem_rec = re.search(r"^(?:ابحث\s+في\s+الذاكرة\s+عن|دور\s+في\s+الذاكرة\s+عن|mem0\s+recall)\s+(.+)$", raw.strip(), flags=re.I)
        if m_mem_rec:
            return "github_pack.mem0_recall", {"query": m_mem_rec.group(1).strip()}
        m_gh_repos = re.fullmatch(r"(?:هات\s+مستودعاتي(?:\s+على\s+جيت\s*هاب)?|my\s+github\s+repos|مستودعات\s+حسابي)", raw.strip(), flags=re.I)
        if m_gh_repos:
            return "accounts.github_repos", {}
        m_ib_boxes = re.fullmatch(r"(?:هات\s+صناديق\s+(?:انستابوكس|instabox)|instabox\s+boxes|صناديق\s+انستابوكس)", raw.strip(), flags=re.I)
        if m_ib_boxes:
            return "accounts.instabox_boxes", {}
        m_ib_exec = re.search(r"^(?:شغل\s+على\s+(?:انستابوكس|instabox)|نفذ\s+على\s+(?:انستابوكس|instabox)|instabox\s+exec)\s+(.+)$", raw.strip(), flags=re.I)
        if m_ib_exec:
            return "accounts.instabox_exec", {"cmd": m_ib_exec.group(1).strip()}
        m_gmail_s = re.search(r"^(?:دور\s+في\s+(?:الإيميل|الايميل|جيميل|gmail)\s+عن|search\s+gmail)\s+(.+)$", raw.strip(), flags=re.I)
        if m_gmail_s:
            return "accounts.gmail_search", {"query": m_gmail_s.group(1).strip()}
        clean_media_q = re.sub(r"^(?:ممكن|لو\s+سمحت|من\s+فضلك|بعد\s+اذنك|عايز(?:ه|ة)?|أريد)\s+", "", raw.strip(), flags=re.I)
        m_gen_img = re.search(
            r"^(?:(?:اعمل(?:ي|لي|يلي)?|ارسم(?:ي|لي|يلي)?|صمم(?:ي|لي|يلي)?|ولد(?:ي|لي)?|هات(?:ي)?|صور(?:لي|يلي)?|generate|create|make|draw)\s+(?:لي\s+|لنا\s+)?)?(?:صوره|صورة|رسمه|رسمة|image|artwork|picture)\s*(?:عن|لـ?|بـ?|من|of|for|about)?\s+(.+)$",
            clean_media_q,
            flags=re.I,
        )
        if m_gen_img and "فوتوشوب" not in low and "photoshop" not in low and "معلومات" not in low and "مقاس" not in low and "اضغط" not in low and "حول" not in low:
            vis_img = True
            return "creative.generate_image", {"prompt": m_gen_img.group(1).strip(), "visible": vis_img}

        m_gen_vid = re.search(
            r"^(?:(?:اعمل(?:ي|لي|يلي)?|صمم(?:ي|لي|يلي)?|انشئ(?:ي|لي)?|ولد(?:ي|لي)?|هات(?:ي)?|سوي|generate|create|make)\s+(?:لي\s+|لنا\s+)?)?(?:فيديو|مقطع\s+فيديو|video)\s*(?:عن|لـ?|بـ?|من|of|for|about)?\s*(.+)$",
            clean_media_q,
            flags=re.I,
        )
        if m_gen_vid and "يوتيوب" not in low and "youtube" not in low and "تفريغ" not in low:
            vis_vid = any(k in low for k in ("افتح", "شغل", "اعرض", "وريني", "open", "play", "show"))
            return "creative.generate_video", {"prompt": m_gen_vid.group(1).strip(), "visible": vis_vid}

        if any(k in low for k in ("ابدأ التعلم الذاتي", "اتعلمي من جيت هاب", "ذاكري من جيت هاب", "study github now", "start self learning")):
            return "learning.study_now", {}
        if any(k in low for k in ("حاله التعلم الذاتي", "حالة التعلم الذاتي", "تقدم التعلم الذاتي", "learning status")):
            return "learning.status", {}
        if any(k in low for k in ("زامن قاعده البيانات", "مزامنه قاعده البيانات", "مزامنة قاعدة البيانات", "sync cloud db")):
            return "cloud.sync_now", {}
        if any(k in low for k in ("حاله المزامنه", "حالة المزامنة السحابية", "حالة قاعدة البيانات السحابية", "cloud db status")):
            return "cloud.status", {}
        if any(k in low for k in ("ارفع على جيت هاب", "ارفع التعديلات على جيت هاب", "اعمل بوش لجيت هاب", "sync github repo")):
            return "git.sync_now", {"message": raw.strip()[:80]}

        if any(
            k in low
            for k in (
                "اذكار الصباح",
                "اذكار المساء",
                "اذكار النوم",
                "اذكار بعد الصلاه",
                "اذكار الصلاه",
                "دعاء الصباح",
                "دعاء المساء",
                "morning azkar",
                "evening azkar",
            )
        ) or re.fullmatch(r"(?:ال)?اذكار", low):
            return "religion.azkar", {"query": raw.strip()}
        if any(
            k in low
            for k in (
                "ايه الكرسي",
                "سؤال ديني",
                "حديث عن",
                "شروط الوضوء",
                "اركان الاسلام",
                "اركان الايمان",
                "فضل الصدقه",
                "احكام الصيام",
                "religion ask",
            )
        ):
            return "religion.ask", {"query": raw.strip()}
        if any(k in low for k in ("حاله التفعيل", "حالة التفعيل", "كود التفعيل", "حاله الترخيص", "license status", "activation status")):
            return "license.status", {}

        if any(k in low for k in ("فحص قاعده البيانات", "صحه قاعده البيانات", "db health")):
            return "db.health_check", {}
        if any(k in low for k in ("نسخه احتياطيه لقاعده البيانات", "باك اب قاعده البيانات", "db backup")):
            return "db.backup", {}
        m_dbs = re.search(r"^(?:ابحث\s+في\s+قاعدة\s+البيانات\s+عن|ابحث\s+في\s+قاعده\s+البيانات\s+عن|دور\s+في\s+قاعده\s+البيانات\s+عن|db\s+search)\s+(.+)$", raw.strip(), flags=re.I)
        if m_dbs:
            return "db.search", {"query": m_dbs.group(1).strip()}
        if any(k in low for k in ("افحص البرامج المتثبته", "فحص البرامج المتثبته", "تحديث سجل التطبيقات", "scan installed apps")):
            return "apps.catalog_scan", {"force": True}

        if re.fullmatch(
            r"(?:ايه\s+المهارات\s+اللي\s+اتعلمتيها|المهارات\s+المكتسبه|اعرضي\s+المهارات\s+المكتسبه|list\s+learned\s+skills)",
            low,
        ):
            return "agent.list_learned_skills", {}
        if re.fullmatch(
            r"(?:اعرضي\s+الدروس\s+المستفاده|اتعلمتي\s+ايه|سجل\s+التعلم\s+الذاتي|show\s+self\s+reflections?)",
            low,
        ):
            return "agent.self_reflect", {}

        from agent.reasoning import decompose_detailed_goal

        cont_det = decompose_detailed_goal(raw)
        if cont_det.get("is_continuation") and not cont_det.get("is_coding"):
            c_args: dict[str, Any] = {"input": raw, "query": raw}
            if cont_det.get("target_file_hint"):
                c_args["hint"] = cont_det["target_file_hint"]
            if cont_det.get("extend_pages"):
                c_args["extend_pages"] = cont_det["extend_pages"]
            if cont_det.get("target_pages"):
                c_args["target_pages"] = cont_det["target_pages"]
            return "document.continue", c_args

        return None

    def execute(self, skill_id: str, args: dict[str, Any] | None, settings: SoonySettings) -> dict[str, Any]:
        spec = self.get_spec(skill_id)
        if not spec:
            return {"ok": False, "skill_id": skill_id, "text": f"المهارة غير معروفة: {skill_id}"}
        p = {**(spec.default_args or {}), **(args or {})}
        # Allow passing a generic string query/arg from quick UI input
        raw_input = str(p.get("input") or "").strip()

        mega_res = execute_github_mega_skill(skill_id, p, raw_input, settings)
        if mega_res is not None:
            return mega_res

        if skill_id == "system.specs":
            vm = psutil.virtual_memory()
            uname = platform.uname()
            return {
                "ok": True,
                "skill_id": skill_id,
                "text": (
                    f"الجهاز: {uname.node} | النظام: {uname.system} {uname.release} ({uname.machine})\n"
                    f"المعالج: {uname.processor or 'x86_64'} ({psutil.cpu_count(logical=True)} خيط)\n"
                    f"الذاكرة الكلية: {round(vm.total / (1024**3), 1)} GB (المتاح {round(vm.available / (1024**3), 1)} GB)"
                ),
            }

        if skill_id == "system.cpu":
            pct = psutil.cpu_percent(interval=0.2)
            freq = psutil.cpu_freq()
            mhz = f" · {round(freq.current)} MHz" if freq else ""
            return {
                "ok": True,
                "skill_id": skill_id,
                "text": f"استهلاك المعالج الحالي: {pct}% ({psutil.cpu_count(logical=True)} أنوية منطقية{mhz}).",
            }

        if skill_id == "system.memory":
            vm = psutil.virtual_memory()
            return {
                "ok": True,
                "skill_id": skill_id,
                "text": (
                    f"الرام المستخدمة: {round(vm.used / (1024**3), 2)} GB من {round(vm.total / (1024**3), 1)} GB "
                    f"({vm.percent}%) — المتاح: {round(vm.available / (1024**3), 2)} GB."
                ),
            }

        if skill_id == "system.disk":
            target = str(p.get("drive") or raw_input or "").strip()
            parts = [target] if target else [pt.mountpoint for pt in psutil.disk_partitions(all=False) if "cdrom" not in pt.opts.lower()]
            lines: list[str] = []
            for mp in parts[:6]:
                try:
                    u = psutil.disk_usage(mp)
                    lines.append(
                        f"{mp}: حر {round(u.free / (1024**3), 1)} GB من {round(u.total / (1024**3), 1)} GB ({u.percent}% مستخدم)"
                    )
                except Exception:
                    continue
            return {"ok": bool(lines), "skill_id": skill_id, "text": "\n".join(lines) or "تعذر قراءة الأقراص."}

        if skill_id == "system.battery":
            bat = psutil.sensors_battery()
            if not bat:
                return {"ok": True, "skill_id": skill_id, "text": "الجهاز متصل بالكهرباء مباشرة أو لا تتوفر قراءة بطارية."}
            plug = "متصل بالشاحن" if bat.power_plugged else "يعمل على البطارية"
            return {"ok": True, "skill_id": skill_id, "text": f"نسبة البطارية: {round(bat.percent)}% ({plug})."}

        if skill_id == "system.ip":
            host = socket.gethostname()
            ips: list[str] = []
            for _iface, addrs in psutil.net_if_addrs().items():
                for a in addrs:
                    if a.family == socket.AF_INET and not a.address.startswith("127."):
                        ips.append(a.address)
            return {
                "ok": True,
                "skill_id": skill_id,
                "text": f"اسم الجهاز: {host} | عناوين IPv4 المحلية: {', '.join(ips) if ips else '127.0.0.1'}",
            }

        if skill_id == "system.hostname":
            return {"ok": True, "skill_id": skill_id, "text": f"اسم الكمبيوتر: {socket.gethostname()} | المستخدم: {os.getlogin()}"}

        if skill_id == "system.time":
            now = datetime.now().astimezone()
            return {"ok": True, "skill_id": skill_id, "text": f"الوقت الآن: {now.strftime('%Y-%m-%d %H:%M:%S')} ({now.tzname()})"}

        if skill_id == "system.uptime":
            secs = max(0, int(time.time() - psutil.boot_time()))
            days, rem = divmod(secs, 86400)
            hrs, rem = divmod(rem, 3600)
            mins, _ = divmod(rem, 60)
            parts = ([f"{days} يوم"] if days else []) + ([f"{hrs} ساعة"] if hrs else []) + [f"{mins} دقيقة"]
            return {"ok": True, "skill_id": skill_id, "text": f"الجهاز شغال منذ {' و '.join(parts)}."}

        if skill_id == "system.lock_screen":
            if sys.platform != "win32" or not hasattr(ctypes, "windll"):
                return {"ok": False, "skill_id": skill_id, "text": "قفل الشاشة متاح على ويندوز فقط."}
            ctypes.windll.user32.LockWorkStation()
            return {"ok": True, "skill_id": skill_id, "text": "تم قفل شاشة الويندوز."}

        if skill_id == "system.shutdown":
            mode = str(p.get("mode") or raw_input or "sleep").lower().strip()
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "أمر الإغلاق مدعوم على ويندوز فقط."}
            if mode == "restart":
                subprocess.Popen(["shutdown", "/r", "/t", "5"], shell=False)
                return {"ok": True, "skill_id": skill_id, "text": "سيتم إعادة تشغيل الجهاز خلال 5 ثوانٍ."}
            if mode == "sleep":
                subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], shell=False)
                return {"ok": True, "skill_id": skill_id, "text": "تم وضع الجهاز في وضع السكون."}
            subprocess.Popen(["shutdown", "/s", "/t", "10"], shell=False)
            return {"ok": True, "skill_id": skill_id, "text": "سيتم إغلاق الجهاز خلال 10 ثوانٍ (تقدر تلغيه بأمر إلغاء الإغلاق)."}

        if skill_id == "system.cancel_shutdown":
            if sys.platform == "win32":
                subprocess.run(["shutdown", "/a"], capture_output=True, text=True, timeout=5)
            return {"ok": True, "skill_id": skill_id, "text": "تم إرسال أمر إلغاء إغلاق التشغيل المجدول."}

        if skill_id == "network.ping":
            host = str(p.get("host") or raw_input or "1.1.1.1").strip()
            flag = "-n" if sys.platform == "win32" else "-c"
            res = subprocess.run(["ping", flag, "2", host], capture_output=True, text=True, timeout=10)
            out = (res.stdout or res.stderr or "").strip()
            return {"ok": res.returncode == 0, "skill_id": skill_id, "text": out[:600] or f"Ping {host}: exit={res.returncode}"}

        if skill_id == "network.dns_lookup":
            host = str(p.get("host") or raw_input or "google.com").strip()
            try:
                _name, _aliases, ips = socket.gethostbyname_ex(host)
                return {"ok": True, "skill_id": skill_id, "text": f"عناوين {host}: {', '.join(ips)}"}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"فشل DNS لـ {host}: {exc}"}

        if skill_id == "network.internet_check":
            t0 = time.monotonic()
            try:
                with socket.create_connection(("1.1.1.1", 443), timeout=3.0):
                    ms = round((time.monotonic() - t0) * 1000, 1)
                return {"ok": True, "skill_id": skill_id, "text": f"الإنترنت متصل ويعمل بسرعة استجابة {ms} ms."}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر الوصول للإنترنت: {exc}"}

        if skill_id == "network.port_check":
            port = int(p.get("port") or (raw_input if raw_input.isdigit() else 8765))
            listeners = []
            for conn in psutil.net_connections(kind="inet"):
                if conn.laddr and conn.laddr.port == port and conn.status == psutil.CONN_LISTEN:
                    pname = "unknown"
                    if conn.pid:
                        try:
                            pname = psutil.Process(conn.pid).name()
                        except Exception:
                            pass
                    listeners.append(f"{pname} (PID {conn.pid})")
            if listeners:
                return {"ok": True, "skill_id": skill_id, "text": f"البورت {port} مفتوح وتستخدمه: {', '.join(listeners)}"}
            return {"ok": True, "skill_id": skill_id, "text": f"البورت {port} متاح وغير مشغول حالياً."}

        if skill_id == "volume.get":
            return {"skill_id": skill_id, **_set_windows_volume(None, toggle_mute=False)}
        if skill_id == "volume.set":
            lvl = int(p.get("level") if raw_input == "" else raw_input)
            return {"skill_id": skill_id, **_set_windows_volume(lvl, toggle_mute=False)}
        if skill_id == "volume.mute_toggle":
            return {"skill_id": skill_id, **_set_windows_volume(None, toggle_mute=True)}

        if skill_id in {"media.play_pause", "media.next_track"}:
            if sys.platform != "win32" or not hasattr(ctypes, "windll"):
                return {"ok": False, "skill_id": skill_id, "text": "أزرار الميديا متاحة على ويندوز فقط."}
            vk = 0xB3 if skill_id == "media.play_pause" else 0xB0
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            msg = "تم إرسال أمر التشغيل/الإيقاف المؤقت للميديا." if vk == 0xB3 else "تم الانتقال للمقطع التالي."
            return {"ok": True, "skill_id": skill_id, "text": msg}

        if skill_id == "clipboard.read":
            import pyperclip

            txt = pyperclip.paste() or ""
            return {"ok": True, "skill_id": skill_id, "text": txt[:2000] if txt else "الحافظة فارغة حالياً."}

        if skill_id == "clipboard.write":
            import pyperclip

            txt = str(p.get("text") or raw_input or "")
            if not txt:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل النص المراد نسخه."}
            pyperclip.copy(txt)
            return {"ok": True, "skill_id": skill_id, "text": f"تم نسخ {len(txt)} حرف إلى الحافظة."}

        if skill_id in {"screenshot.full", "screenshot.window"}:
            if mss is None:
                return {"ok": False, "skill_id": skill_id, "text": "وحدة التقاط الشاشة (mss) غير متوفرة في هذه البيئة."}
            out_dir = Path(settings.outputs_dir or str(Path.home() / "Pictures" / "Soony"))
            out_dir.mkdir(parents=True, exist_ok=True)
            fname = f"soony_shot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            dest = out_dir / fname
            try:
                with mss.MSS() as sct:
                    idx = 1 if len(sct.monitors) > 1 else 0
                    shot = sct.grab(sct.monitors[idx])
                    mss.tools.to_png(shot.rgb, shot.size, output=str(dest))
                return {"ok": True, "skill_id": skill_id, "path": str(dest), "text": f"تم حفظ اللقطة في:\n{dest}"}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر حفظ اللقطة: {exc}"}

        if skill_id == "clipboard.clear":
            import pyperclip

            pyperclip.copy("")
            return {"ok": True, "skill_id": skill_id, "text": "تم مسح الحافظة بالكامل لحماية خصوصيتك."}

        if skill_id == "process.top_resources":
            procs = []
            for proc in psutil.process_iter(["name", "memory_info"]):
                try:
                    mi = proc.info.get("memory_info")
                    if mi:
                        procs.append((mi.rss, proc.info.get("name") or "unknown"))
                except Exception:
                    continue
            procs.sort(reverse=True)
            lines = [f"• {name}: {round(rss / (1024**2), 1)} MB" for rss, name in procs[:8]]
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(lines) or "تعذر قراءة العمليات."}

        if skill_id in {"window.minimize", "window.maximize", "window.restore", "window.arrange", "window.list_open"}:
            return {"skill_id": skill_id, **_user32_window_action(skill_id.split(".", 1)[1])}
        if skill_id == "window.focus_app":
            return {"skill_id": skill_id, **_user32_window_action("focus_app", str(p.get("app") or raw_input))}
        if skill_id == "window.snap":
            return {"skill_id": skill_id, **_user32_window_action("snap", str(p.get("side") or raw_input or "left"))}
        if skill_id == "window.displays":
            if mss is None:
                return {"ok": False, "skill_id": skill_id, "text": "وحدة فحص الشاشات (mss) غير متوفرة في هذه البيئة."}
            try:
                with mss.MSS() as sct:
                    mons = [
                        f"شاشة {i}: {m['width']}x{m['height']} (x={m['left']}, y={m['top']})"
                        for i, m in enumerate(sct.monitors[1:], start=1)
                    ]
                return {"ok": True, "skill_id": skill_id, "text": "\n".join(mons) or "شاشة واحدة نشطة."}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": str(exc)}

        if skill_id == "files.list":
            roots = list(settings.allowed_directories or []) + ([settings.outputs_dir] if settings.outputs_dir else [])
            target = str(p.get("path") or raw_input or (roots[0] if roots else str(Path.home() / "Desktop")))
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": f"المسار «{target}» خارج المجلدات المسموحة."}
            dp = Path(target)
            if not dp.exists() or not dp.is_dir():
                return {"ok": False, "skill_id": skill_id, "text": "المجلد غير موجود."}
            items = sorted(dp.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:50]
            return {
                "ok": True,
                "skill_id": skill_id,
                "text": "\n".join(f"{'[DIR]' if i.is_dir() else '[FILE]'} {i.name}" for i in items) or "المجلد فارغ.",
            }

        if skill_id == "files.find":
            pattern = str(p.get("pattern") or raw_input or "*").strip()
            if not any(ch in pattern for ch in "*?"):
                pattern = f"*{pattern}*"
            roots = list(settings.allowed_directories or []) + ([settings.outputs_dir] if settings.outputs_dir else [])
            hits: list[str] = []
            for root in roots:
                rp = Path(root).expanduser()
                if rp.exists() and rp.is_dir():
                    for match in glob.iglob(str(rp / "**" / pattern), recursive=True):
                        hits.append(match)
                        if len(hits) >= 25:
                            break
                if len(hits) >= 25:
                    break
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(hits) if hits else f"لا توجد ملفات مطابقة للنمط {pattern}."}

        if skill_id == "files.read":
            target = str(p.get("path") or raw_input or "")
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            fp = Path(target)
            if not fp.exists() or not fp.is_file():
                return {"ok": False, "skill_id": skill_id, "text": "الملف غير موجود."}
            return {"ok": True, "skill_id": skill_id, "text": fp.read_text(encoding="utf-8", errors="replace")[:4000]}

        if skill_id == "files.create":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            target = str(p.get("path") or (parts_raw[0].strip() if parts_raw else ""))
            content = str(p.get("content") or (parts_raw[1] if len(parts_raw) > 1 else ""))
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            fp = Path(target)
            if fp.exists():
                return {"ok": False, "skill_id": skill_id, "text": "الملف موجود بالفعل (تم منعه لتجنب الكتابة فوقه)."}
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
            return {"ok": True, "skill_id": skill_id, "text": f"تم إنشاء الملف: {fp}"}

        if skill_id == "files.move":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            src = str(p.get("src") or (parts_raw[0].strip() if parts_raw else ""))
            dst = str(p.get("dst") or (parts_raw[1].strip() if len(parts_raw) > 1 else ""))
            if not is_path_allowed(src, settings) or not is_path_allowed(dst, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسارات يجب أن تكون داخل المجلدات المسموحة."}
            sp, dp = Path(src), Path(dst)
            if not sp.exists() or dp.exists():
                return {"ok": False, "skill_id": skill_id, "text": "الملف المصدر غير موجود أو الوجهة موجودة بالفعل."}
            dp.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(sp), str(dp))
            return {"ok": True, "skill_id": skill_id, "text": f"تم نقل {sp.name} إلى {dp}"}

        if skill_id == "files.delete":
            target = str(p.get("path") or raw_input or "")
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            fp = Path(target)
            if not fp.exists() or not fp.is_file():
                return {"ok": False, "skill_id": skill_id, "text": "الملف غير موجود أو مجلد."}
            fp.unlink()
            return {"ok": True, "skill_id": skill_id, "text": f"تم حذف الملف: {fp.name}"}

        if skill_id == "downloads.recent":
            dl = Path.home() / "Downloads"
            if not dl.exists():
                return {"ok": False, "skill_id": skill_id, "text": "مجلد Downloads غير موجود."}
            files = sorted([x for x in dl.iterdir() if x.is_file()], key=lambda f: f.stat().st_mtime, reverse=True)[:8]
            lines = [f"• {f.name} ({round(f.stat().st_size / 1024, 1)} KB)" for f in files]
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(lines) or "لا توجد ملفات في Downloads."}

        if skill_id == "project.open_vscode":
            folder = str(p.get("path") or raw_input or str(Path.cwd()))
            code_bin = shutil.which("code")
            if code_bin:
                subprocess.Popen([code_bin, folder], shell=False)
                return {"ok": True, "skill_id": skill_id, "text": f"تم فتح {folder} في VS Code."}
            if sys.platform == "win32":
                os.startfile(folder)  # type: ignore[attr-defined]
            return {"ok": True, "skill_id": skill_id, "text": f"VS Code غير متاح على PATH؛ تم فتح {folder} في Explorer."}

        if skill_id == "project.open_terminal":
            folder = str(p.get("path") or raw_input or str(Path.cwd()))
            wt = shutil.which("wt")
            if wt:
                subprocess.Popen([wt, "-d", folder], shell=False)
            else:
                subprocess.Popen(["powershell", "-NoExit", "-Command", f"Set-Location '{folder}'"], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
            return {"ok": True, "skill_id": skill_id, "text": f"تم فتح Terminal في: {folder}"}

        if skill_id == "project.git_branch":
            folder = str(p.get("path") or raw_input or str(Path.cwd()))
            res = subprocess.run(["git", "-C", folder, "branch", "--show-current"], capture_output=True, text=True, timeout=5)
            st = subprocess.run(["git", "-C", folder, "status", "-s"], capture_output=True, text=True, timeout=5)
            br = (res.stdout or res.stderr or "").strip() or "غير متاح"
            changes = len([line for line in (st.stdout or "").splitlines() if line.strip()])
            return {"ok": res.returncode == 0, "skill_id": skill_id, "text": f"الفرع الحالي: {br} · ملفات معدلة: {changes}"}

        if skill_id == "project.kill_port":
            port = int(p.get("port") or (raw_input if raw_input.isdigit() else 0))
            if not port:
                return {"ok": False, "skill_id": skill_id, "text": "حدد رقم البورت أولاً."}
            killed = []
            for conn in psutil.net_connections(kind="inet"):
                if conn.laddr and conn.laddr.port == port and conn.pid:
                    try:
                        proc = psutil.Process(conn.pid)
                        pname = proc.name()
                        proc.kill()
                        killed.append(f"{pname} ({conn.pid})")
                    except Exception:
                        pass
            return {"ok": True, "skill_id": skill_id, "text": f"تم إيقاف: {', '.join(killed)}" if killed else f"لم توجد عملية نشطة على البورت {port}."}

        if skill_id == "process.kill":
            target = str(p.get("name") or raw_input or "").strip().lower()
            if not target:
                return {"ok": False, "skill_id": skill_id, "text": "حدد اسم العملية (مثل notepad.exe)."}
            killed = 0
            for proc in psutil.process_iter(["name"]):
                try:
                    if (proc.info["name"] or "").lower() == target:
                        proc.kill()
                        killed += 1
                except Exception:
                    pass
            return {"ok": killed > 0, "skill_id": skill_id, "text": f"تم إنهاء {killed} عملية باسم {target}." if killed else f"لم يتم العثور على {target}."}

        if skill_id in {"web.youtube_search", "web.google_search", "web.google_maps", "web.wikipedia_search"}:
            q = str(p.get("query") or raw_input or "").strip()
            if not q:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل عبارة البحث."}
            from urllib.parse import quote_plus

            eq = quote_plus(q)
            url_map = {
                "web.youtube_search": f"https://www.youtube.com/results?search_query={eq}",
                "web.google_search": f"https://www.google.com/search?q={eq}",
                "web.google_maps": f"https://www.google.com/maps/search/{eq}",
                "web.wikipedia_search": f"https://ar.wikipedia.org/wiki/Special:Search?search={eq}",
            }
            url = url_map[skill_id]
            webbrowser.open(url)
            return {"ok": True, "skill_id": skill_id, "url": url, "text": f"تم فتح البحث عن «{q}» في المتصفح."}

        if skill_id == "web.open_url":
            url = _safe_url(str(p.get("url") or raw_input or ""))
            if not url:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل رابط الموقع."}
            webbrowser.open(url)
            return {"ok": True, "skill_id": skill_id, "url": url, "text": f"تم فتح {url}"}

        if skill_id == "files.info":
            target = str(p.get("path") or raw_input or "")
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            fp = Path(target)
            if not fp.exists():
                return {"ok": False, "skill_id": skill_id, "text": "المسار غير موجود."}
            st = fp.stat()
            mod = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            if fp.is_dir():
                cnt = len(list(fp.iterdir()))
                return {"ok": True, "skill_id": skill_id, "text": f"مجلد: {fp.name} · العناصر: {cnt} · آخر تعديل: {mod}"}
            return {"ok": True, "skill_id": skill_id, "text": f"ملف: {fp.name} · الحجم: {round(st.st_size / 1024, 2)} KB · آخر تعديل: {mod}"}

        if skill_id == "files.overwrite":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            target = str(p.get("path") or (parts_raw[0].strip() if parts_raw else ""))
            content = str(p.get("content") or (parts_raw[1] if len(parts_raw) > 1 else ""))
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            fp = Path(target)
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")
            return {"ok": True, "skill_id": skill_id, "text": f"تم تحديث الملف: {fp.name} ({len(content)} حرف)"}

        if skill_id == "downloads.snapshot":
            dl = Path.home() / "Downloads"
            if not dl.exists():
                return {"ok": False, "skill_id": skill_id, "text": "مجلد Downloads غير موجود."}
            self._download_snapshot = {x.name for x in dl.iterdir() if x.is_file()}
            return {"ok": True, "skill_id": skill_id, "text": f"تم تسجيل لقطة لـ {len(self._download_snapshot)} ملف في Downloads."}

        if skill_id == "downloads.diff":
            dl = Path.home() / "Downloads"
            if not dl.exists():
                return {"ok": False, "skill_id": skill_id, "text": "مجلد Downloads غير موجود."}
            cur = {x.name for x in dl.iterdir() if x.is_file()}
            added = sorted(cur - self._download_snapshot)
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(f"• {n}" for n in added) if added else "لا توجد ملفات جديدة منذ آخر لقطة."}

        if skill_id in {"document.build_docx", "document.build_xlsx", "document.build_pptx", "document.build_pdf"}:
            from workspace.outputs_gen import generate_artifact_file

            kind = skill_id.rsplit("_", 1)[1]
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            title = str(p.get("title") or (parts_raw[0].strip() if parts_raw else f"مستند {kind.upper()}"))
            content = str(p.get("content") or (parts_raw[1] if len(parts_raw) > 1 else title))
            out_dir = Path(settings.outputs_dir or str(Path.home() / "Documents" / "SoonyOutputs"))
            fp_out, _ = generate_artifact_file(title=title, kind=kind, content=content, outputs_dir=out_dir)
            return {"ok": True, "skill_id": skill_id, "path": fp_out, "text": f"تم إنشاء ملف {kind.upper()} في:\n{fp_out}"}

        if skill_id == "document.extract_text":
            from workspace.outputs_gen import extract_attachment_text

            target = str(p.get("path") or raw_input or "")
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            fp = Path(target)
            if not fp.exists() or not fp.is_file():
                return {"ok": False, "skill_id": skill_id, "text": "الملف غير موجود."}
            extracted = extract_attachment_text(fp.name, fp.read_bytes(), max_chars=4000)
            return {"ok": bool(extracted), "skill_id": skill_id, "text": extracted or "تعذر استخراج نص من هذا الملف."}

        if skill_id == "app.launch":
            raw_target = str(p.get("app") or raw_input or "calc").strip().lower()
            aliases = {
                "وورد": "word",
                "الورد": "word",
                "اكسل": "excel",
                "إكسيل": "excel",
                "اكسيل": "excel",
                "باوربوينت": "powerpoint",
                "بوربوينت": "powerpoint",
                "كروم": "chrome",
                "جوجل كروم": "chrome",
                "ايدج": "edge",
                "إيدج": "edge",
                "حاسبة": "calc",
                "الالة الحاسبة": "calc",
                "الآلة الحاسبة": "calc",
                "نوتباد": "notepad",
                "المفكرة": "notepad",
                "مستكشف": "explorer",
                "باورشيل": "powershell",
                "باور شيل": "powershell",
                "بور شيل": "powershell",
            }
            target = aliases.get(raw_target, raw_target) or "calc"
            app_bins = {
                "calc": "calc.exe",
                "calculator": "calc.exe",
                "notepad": "notepad.exe",
                "paint": "mspaint.exe",
                "explorer": "explorer.exe",
                "cmd": "cmd.exe",
                "powershell": "powershell.exe",
                "taskmgr": "taskmgr.exe",
                "word": r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
                "excel": r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
                "powerpoint": r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
                "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                "edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            }
            exe = app_bins.get(target)
            if not exe:
                from agent.launcher import open_anything_on_device

                any_res = open_anything_on_device(raw_target, extra_roots=list(settings.allowed_directories or []))
                return {"ok": bool(any_res.get("ok")), "skill_id": skill_id, "text": str(any_res.get("text") or "تم")}
            try:
                if os.path.isabs(exe) and not os.path.exists(exe):
                    exe = shutil.which(Path(exe).name) or Path(exe).name
                subprocess.Popen([exe], shell=False)
                return {"ok": True, "skill_id": skill_id, "text": f"تم فتح {target}."}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر فتح {target}: {exc}"}

        if skill_id == "app.close":
            target = str(p.get("name") or raw_input or "").strip().lower()
            if not target:
                return {"ok": False, "skill_id": skill_id, "text": "حدد اسم التطبيق."}
            if not target.endswith(".exe"):
                target = f"{target}.exe"
            closed = 0
            for proc in psutil.process_iter(["name"]):
                try:
                    if (proc.info["name"] or "").lower() == target:
                        proc.terminate()
                        closed += 1
                except Exception:
                    pass
            return {"ok": closed > 0, "skill_id": skill_id, "text": f"تم إغلاق {closed} نافذة لـ {target}." if closed else f"التطبيق {target} غير مفتوح."}

        if skill_id in {"image.fit", "image.convert", "image.compress"}:
            from PIL import Image

            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            src = str(p.get("path") or (parts_raw[0].strip() if parts_raw else ""))
            param2 = str(p.get("size") or p.get("format") or (parts_raw[1].strip() if len(parts_raw) > 1 else ""))
            if not src or not Path(src).exists():
                return {"ok": False, "skill_id": skill_id, "text": "مسار الصورة غير صحيح أو غير موجود."}
            if not is_path_allowed(src, settings):
                return {"ok": False, "skill_id": skill_id, "text": "الصورة خارج المجلدات المسموحة."}
            out_dir = Path(settings.outputs_dir or str(Path(src).parent))
            out_dir.mkdir(parents=True, exist_ok=True)
            img = Image.open(src)
            if skill_id == "image.fit":
                m = re.match(r"(\d+)\s*[xX*]\s*(\d+)", param2 or "800x600")
                w, h = (int(m.group(1)), int(m.group(2))) if m else (800, 600)
                resized = img.resize((max(16, min(4096, w)), max(16, min(4096, h))))
                dest = out_dir / f"{Path(src).stem}_{w}x{h}{Path(src).suffix}"
                resized.save(dest)
                return {"ok": True, "skill_id": skill_id, "path": str(dest), "text": f"تم حفظ الصورة بالمقاس {w}x{h} في:\n{dest}"}
            if skill_id == "image.compress":
                q_raw = re.search(r"\d+", param2 or "72")
                qual = max(20, min(95, int(q_raw.group(0)) if q_raw else 72))
                dest = out_dir / f"{Path(src).stem}_compressed.jpg"
                img.convert("RGB").save(dest, format="JPEG", optimize=True, quality=qual)
                kb = round(dest.stat().st_size / 1024, 1)
                return {"ok": True, "skill_id": skill_id, "path": str(dest), "text": f"تم ضغط الصورة ({kb} KB، جودة {qual}%) في:\n{dest}"}
            fmt = (param2 or "webp").lower().strip(".")
            if fmt not in {"png", "jpg", "jpeg", "webp"}:
                fmt = "webp"
            dest = out_dir / f"{Path(src).stem}_converted.{fmt}"
            save_img = img.convert("RGB") if fmt in {"jpg", "jpeg"} else img
            save_img.save(dest, optimize=True, quality=85)
            return {"ok": True, "skill_id": skill_id, "path": str(dest), "text": f"تم تحويل الصورة إلى {fmt.upper()} في:\n{dest}"}

        if skill_id == "system.power_plan":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "خطط الطاقة متاحة على ويندوز فقط."}
            res = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True, timeout=5)
            return {"ok": res.returncode == 0, "skill_id": skill_id, "text": (res.stdout or res.stderr).strip() or "تعذر قراءة خطة الطاقة."}

        if skill_id == "system.startup_programs":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "قائمة بدء التشغيل متاحة على ويندوز فقط."}
            import winreg

            entries: list[str] = []
            for hive, hname in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run") as rk:
                        i = 0
                        while True:
                            try:
                                name, val, _ = winreg.EnumValue(rk, i)
                                entries.append(f"[{hname}] {name}: {str(val)[:70]}")
                                i += 1
                            except OSError:
                                break
                except OSError:
                    continue
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(entries[:20]) or "لا توجد برامج مسجلة."}

        if skill_id == "system.env_var":
            var = str(p.get("name") or raw_input or "").strip()
            sensitive_tokens = ("key", "token", "secret", "password", "pwd", "auth", "cookie")
            if not var:
                keys = [k for k in sorted(os.environ.keys()) if not any(t in k.lower() for t in sensitive_tokens)][:20]
                return {"ok": True, "skill_id": skill_id, "text": "أهم متغيرات البيئة المتاحة:\n" + ", ".join(keys)}
            if any(t in var.lower() for t in sensitive_tokens):
                return {"ok": False, "skill_id": skill_id, "text": f"تم حجب المتغير «{var}» لحماية الأسرار والمفاتيح."}
            val = os.environ.get(var)
            if val is None:
                return {"ok": False, "skill_id": skill_id, "text": f"المتغير «{var}» غير معرف."}
            return {"ok": True, "skill_id": skill_id, "text": f"{var} = {val[:1200]}"}

        if skill_id == "network.open_ports":
            rows = []
            seen = set()
            for conn in psutil.net_connections(kind="inet"):
                if conn.laddr and conn.status == psutil.CONN_LISTEN and conn.laddr.port not in seen:
                    seen.add(conn.laddr.port)
                    pname = "unknown"
                    if conn.pid:
                        try:
                            pname = psutil.Process(conn.pid).name()
                        except Exception:
                            pass
                    rows.append((conn.laddr.port, pname, conn.pid or 0))
            rows.sort()
            text = "\n".join(f"• :{port} ← {name} (PID {pid})" for port, name, pid in rows[:20])
            return {"ok": True, "skill_id": skill_id, "text": text or "لا توجد بورتات مستمعة حالياً."}

        if skill_id == "network.wifi_info":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "فحص الواي فاي متاح على ويندوز فقط."}
            res = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=5)
            lines = [ln.strip() for ln in (res.stdout or "").splitlines() if any(k in ln for k in ("SSID", "Signal", "State", "Receive rate", "Transmit rate", "Radio type"))]
            return {"ok": res.returncode == 0, "skill_id": skill_id, "text": "\n".join(lines[:10]) or (res.stdout or res.stderr)[:500]}

        if skill_id == "network.public_ip":
            try:
                with urllib.request.urlopen("https://api.ipify.org?format=json", timeout=4) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return {"ok": True, "skill_id": skill_id, "text": f"عنوان IP العام الحالي: {data.get('ip', '')}"}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر جلب IP الخارجي: {exc}"}

        if skill_id == "project.git_log":
            folder = str(p.get("path") or raw_input or str(Path.cwd()))
            res = subprocess.run(["git", "-C", folder, "log", "-n", "8", "--oneline"], capture_output=True, text=True, timeout=5)
            out = (res.stdout or res.stderr or "").strip()
            return {"ok": res.returncode == 0, "skill_id": skill_id, "text": out or "لا توجد سجلات Git."}

        if skill_id == "project.dev_server":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            folder = str(p.get("path") or (parts_raw[0].strip() if parts_raw else str(Path.cwd())))
            cmd = str(p.get("command") or (parts_raw[1].strip() if len(parts_raw) > 1 else "python -m http.server 8000"))
            if not is_path_allowed(folder, settings):
                return {"ok": False, "skill_id": skill_id, "text": f"المجلد «{folder}» خارج المجلدات المسموحة."}
            import shlex

            argv = shlex.split(cmd, posix=(sys.platform != "win32"))
            if not argv:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل أمر تشغيل الخادم."}
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen(argv, cwd=folder, shell=False, creationflags=flags)
            return {"ok": True, "skill_id": skill_id, "text": f"تم تشغيل السيرفر المحلي ({cmd}) داخل {folder}"}

        if skill_id == "files.recent_outputs":
            out_dir = Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()
            if not out_dir.exists():
                return {"ok": True, "skill_id": skill_id, "text": "مجلد المخرجات فارغ حالياً."}
            files = sorted([x for x in out_dir.iterdir() if x.is_file()], key=lambda f: f.stat().st_mtime, reverse=True)[:10]
            lines = [f"• {f.name} ({round(f.stat().st_size / 1024, 1)} KB)" for f in files]
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(lines) or "لا توجد ملفات مخرجات بعد."}

        if skill_id == "calc.evaluate":
            expr = str(p.get("expr") or raw_input or "").strip()
            if not expr:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل العملية الحسابية (مثلاً: 1500 * 1.14)."}
            try:
                val = _safe_eval_math(expr)
                pretty = str(int(val)) if val == int(val) else str(round(val, 6)).rstrip("0").rstrip(".")
                return {"ok": True, "skill_id": skill_id, "value": val, "text": f"{expr} = {pretty}"}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر الحساب: {exc}"}

        if skill_id == "text.word_count":
            import pyperclip

            txt = str(p.get("text") or raw_input or "")
            if not txt:
                try:
                    txt = pyperclip.paste() or ""
                except Exception:
                    txt = ""
            if not txt:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل نصاً أو انسخه في الحافظة أولاً."}
            words = len(txt.split())
            lines_cnt = len(txt.splitlines())
            chars = len(txt)
            mins = max(1, round(words / 200))
            return {"ok": True, "skill_id": skill_id, "text": f"الكلمات: {words} | الحروف: {chars} | الأسطر: {lines_cnt} | وقت القراءة ~{mins} دقيقة"}

        if skill_id == "text.json_format":
            raw_json = str(p.get("text") or raw_input or "").strip()
            if not raw_json:
                return {"ok": False, "skill_id": skill_id, "text": "الصق نص JSON أولاً."}
            try:
                parsed = json.loads(raw_json)
                formatted = json.dumps(parsed, ensure_ascii=False, indent=2)
                return {"ok": True, "skill_id": skill_id, "text": formatted[:4000]}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"خطأ في صيغة JSON: {exc}"}

        if skill_id == "text.hash_sha256":
            val = str(p.get("text") or raw_input or "").strip()
            if not val:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل النص أو مسار ملف مسموح."}
            fp = Path(val)
            if fp.exists() and fp.is_file():
                if not is_path_allowed(val, settings):
                    return {"ok": False, "skill_id": skill_id, "text": "الملف خارج المجلدات المسموحة."}
                digest = hashlib.sha256(fp.read_bytes()).hexdigest()
                return {"ok": True, "skill_id": skill_id, "hash": digest, "text": f"SHA-256 ({fp.name}):\n{digest}"}
            digest = hashlib.sha256(val.encode("utf-8")).hexdigest()
            return {"ok": True, "skill_id": skill_id, "hash": digest, "text": f"SHA-256:\n{digest}"}

        if skill_id == "security.password_gen":
            import pyperclip

            raw_len = re.search(r"\d+", str(p.get("length") or raw_input or "18"))
            length = max(10, min(64, int(raw_len.group(0)) if raw_len else 18))
            alphabet = string.ascii_letters + string.digits + "!@#$%^&*_-+"
            pw = "".join(secrets.choice(alphabet) for _ in range(length))
            try:
                pyperclip.copy(pw)
                copied_note = " (وتم نسخها للحافظة)"
            except Exception:
                copied_note = ""
            return {"ok": True, "skill_id": skill_id, "text": f"كلمة المرور ({length} حرف){copied_note}:\n{pw}"}

        if skill_id == "system.display_brightness":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "التحكم في السطوع متاح على ويندوز فقط."}
            val_raw = re.search(r"\d+", str(p.get("level") or raw_input or ""))
            if val_raw:
                lvl = max(10, min(100, int(val_raw.group(0))))
                ps_cmd = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {lvl})"
                r = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=6)
                if r.returncode == 0:
                    return {"ok": True, "skill_id": skill_id, "text": f"تم ضبط سطوع الشاشة إلى {lvl}%."}
                return {"ok": False, "skill_id": skill_id, "text": "تعذر تعديل السطوع (شاشة خارجية بدون DDC/WMI أو صلاحية غير مدعومة)."}
            ps_get = "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness"
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps_get], capture_output=True, text=True, timeout=6)
            out = (r.stdout or "").strip()
            return {"ok": r.returncode == 0 and bool(out), "skill_id": skill_id, "text": f"مستوى السطوع الحالي: {out}%" if out else "قراءة السطوع متوفرة لشاشات اللابتوب المدعومة فقط."}

        if skill_id == "network.flush_dns":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "هذا الأمر مخصص لويندوز فقط."}
            r = subprocess.run(["ipconfig", "/flushdns"], capture_output=True, text=True, timeout=6)
            return {"ok": r.returncode == 0, "skill_id": skill_id, "text": (r.stdout or r.stderr).strip() or "تم تفريغ كاش DNS."}

        if skill_id == "files.zip_folder":
            target = str(p.get("path") or raw_input or "").strip()
            if not is_path_allowed(target, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
            sp = Path(target)
            if not sp.exists():
                return {"ok": False, "skill_id": skill_id, "text": "المسار غير موجود."}
            out_dir = Path(settings.outputs_dir or str(sp.parent))
            out_dir.mkdir(parents=True, exist_ok=True)
            dest = out_dir / f"{sp.stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                if sp.is_file():
                    zf.write(sp, arcname=sp.name)
                else:
                    for item in sp.rglob("*"):
                        if item.is_file():
                            zf.write(item, arcname=str(item.relative_to(sp.parent)))
            return {"ok": True, "skill_id": skill_id, "path": str(dest), "text": f"تم ضغط الأرشيف بنجاح في:\n{dest}"}

        if skill_id == "files.checksum_compare":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            p1 = str(p.get("file1") or (parts_raw[0].strip() if parts_raw else ""))
            p2 = str(p.get("file2") or (parts_raw[1].strip() if len(parts_raw) > 1 else ""))
            if not is_path_allowed(p1, settings) or not is_path_allowed(p2, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المسارات يجب أن تكون داخل المجلدات المسموحة."}
            f1, f2 = Path(p1), Path(p2)
            if not f1.is_file() or not f2.is_file():
                return {"ok": False, "skill_id": skill_id, "text": "أحد الملفين غير موجود."}
            h1 = hashlib.sha256(f1.read_bytes()).hexdigest()
            h2 = hashlib.sha256(f2.read_bytes()).hexdigest()
            match = h1 == h2
            return {
                "ok": True,
                "matched": match,
                "skill_id": skill_id,
                "text": f"{'✅ الملفان متطابقان تماماً!' if match else '❌ الملفان مختلفان!'}\n{f1.name}: {h1[:16]}...\n{f2.name}: {h2[:16]}...",
            }

        if skill_id == "tools.convert_units":
            expr = str(p.get("expr") or raw_input or "").strip().lower()
            m = re.match(r"([+-]?\d+(?:\.\d+)?)\s*([a-z]+)\s+(?:to|->|ل|الي|الى)\s+([a-z]+)", expr)
            if not m:
                return {"ok": False, "skill_id": skill_id, "text": "الصيغة مثال: 100 km to mi أو 37 c to f أو 2 gb to mb"}
            val = float(m.group(1))
            src_u, dst_u = m.group(2), m.group(3)
            out_val: float | None = None
            if (src_u, dst_u) == ("c", "f"):
                out_val = val * 9 / 5 + 32
            elif (src_u, dst_u) == ("f", "c"):
                out_val = (val - 32) * 5 / 9
            else:
                table: dict[tuple[str, str], float] = {
                    ("km", "mi"): 0.621371, ("mi", "km"): 1.60934,
                    ("m", "ft"): 3.28084, ("ft", "m"): 0.3048,
                    ("kg", "lb"): 2.20462, ("lb", "kg"): 0.453592,
                    ("gb", "mb"): 1024.0, ("mb", "gb"): 1 / 1024.0,
                    ("tb", "gb"): 1024.0, ("gb", "tb"): 1 / 1024.0,
                    ("hr", "min"): 60.0, ("min", "hr"): 1 / 60.0,
                }
                factor = table.get((src_u, dst_u))
                if factor is not None:
                    out_val = val * factor
            if out_val is None:
                return {"ok": False, "skill_id": skill_id, "text": f"التحويل من {src_u} إلى {dst_u} غير مدعوم."}
            return {"ok": True, "skill_id": skill_id, "value": round(out_val, 4), "text": f"{val} {src_u} = {round(out_val, 4)} {dst_u}"}

        if skill_id == "tools.world_clock":
            cities = [
                ("القاهرة", "Africa/Cairo", 2),
                ("الرياض", "Asia/Riyadh", 3),
                ("دبي", "Asia/Dubai", 4),
                ("لندن", "Europe/London", 0),
                ("نيويورك", "America/New_York", -5),
                ("طوكيو", "Asia/Tokyo", 9),
            ]
            lines = []
            for label, tz_name, off_h in cities:
                dt = datetime.now(_safe_tz(tz_name, off_h))
                lines.append(f"• {label}: {dt.strftime('%H:%M (%Y-%m-%d)')}")
            return {"ok": True, "skill_id": skill_id, "text": "\n".join(lines)}

        if skill_id == "tools.base64_codec":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else ["encode", raw_input]
            mode_b = str(p.get("mode") or parts_raw[0]).strip().lower()
            payload = str(p.get("text") or (parts_raw[1] if len(parts_raw) > 1 else ""))
            if not payload:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل `encode|النص` أو `decode|الكود`."}
            try:
                if mode_b.startswith("dec"):
                    decoded = base64.b64decode(payload.encode("utf-8")).decode("utf-8", errors="replace")
                    return {"ok": True, "skill_id": skill_id, "text": decoded}
                encoded = base64.b64encode(payload.encode("utf-8")).decode("ascii")
                return {"ok": True, "skill_id": skill_id, "text": encoded}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"فشل التحويل: {exc}"}

        if skill_id == "tools.regex_test":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            pattern = str(p.get("pattern") or (parts_raw[0] if parts_raw else ""))
            sample = str(p.get("text") or (parts_raw[1] if len(parts_raw) > 1 else ""))
            if not pattern or not sample:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل النمط والنص هكذا: pattern|text"}
            try:
                matches = re.findall(pattern, sample)
                return {"ok": True, "skill_id": skill_id, "matches": matches, "text": f"عدد المطابقات: {len(matches)}\n{matches[:20]}"}
            except re.error as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"خطأ في التعبير النمطي Regex: {exc}"}

        if skill_id == "tools.uuid_gen":
            import pyperclip

            val = str(uuid.uuid4())
            try:
                pyperclip.copy(val)
                note = " (وتم نسخه للحافظة)"
            except Exception:
                note = ""
            return {"ok": True, "skill_id": skill_id, "uuid": val, "text": f"UUID v4{note}:\n{val}"}

        if skill_id == "tools.color_convert":
            raw_c = str(p.get("color") or raw_input or "#38bdf8").strip()
            try:
                if raw_c.startswith("#") or re.fullmatch(r"[0-9a-fA-F]{6}", raw_c):
                    hx = raw_c.lstrip("#")
                    r_v, g_v, b_v = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
                else:
                    nums = [max(0, min(255, int(n))) for n in re.findall(r"\d+", raw_c)[:3]]
                    if len(nums) != 3:
                        raise ValueError("صيغة غير واضحة")
                    r_v, g_v, b_v = nums
                    hx = f"{r_v:02x}{g_v:02x}{b_v:02x}"
                h_f, l_f, s_f = colorsys.rgb_to_hls(r_v / 255.0, g_v / 255.0, b_v / 255.0)
                return {
                    "ok": True,
                    "skill_id": skill_id,
                    "hex": f"#{hx}",
                    "text": f"HEX: #{hx}\nRGB: rgb({r_v}, {g_v}, {b_v})\nHSL: hsl({round(h_f*360)}, {round(s_f*100)}%, {round(l_f*100)}%)",
                }
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"أدخل لون HEX أو RGB صحيح ({exc})."}

        if skill_id == "system.installed_apps":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "قائمة البرامج المثبتة متاحة على ويندوز فقط."}
            import winreg

            qf = str(p.get("query") or raw_input or "").strip().lower()
            apps: list[str] = []
            seen_names: set[str] = set()
            reg_paths = (
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            )
            for hive, rpath in reg_paths:
                try:
                    with winreg.OpenKey(hive, rpath) as rk:
                        idx = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(rk, idx)
                                idx += 1
                                with winreg.OpenKey(rk, sub) as sk:
                                    name, _ = winreg.QueryValueEx(sk, "DisplayName")
                                    name_s = str(name or "").strip()
                                    if not name_s:
                                        continue
                                    ver = ""
                                    try:
                                        ver_raw, _ = winreg.QueryValueEx(sk, "DisplayVersion")
                                        ver = f" ({str(ver_raw).strip()})" if ver_raw else ""
                                    except OSError:
                                        pass
                                    low_n = name_s.lower()
                                    if low_n in seen_names:
                                        continue
                                    if qf and qf not in low_n:
                                        continue
                                    seen_names.add(low_n)
                                    apps.append(f"• {name_s}{ver}")
                            except OSError:
                                break
                except OSError:
                    continue
            apps.sort()
            return {
                "ok": True,
                "skill_id": skill_id,
                "count": len(apps),
                "text": "\n".join(apps[:30]) or "لم يتم العثور على برامج مطابقة.",
            }

        if skill_id == "system.services_status":
            if sys.platform != "win32":
                return {"ok": False, "skill_id": skill_id, "text": "خدمات الويندوز متاحة على ويندوز فقط."}
            qf = str(p.get("query") or raw_input or "").strip().lower()
            rows: list[tuple[int, str]] = []
            try:
                for svc in psutil.win_service_iter():
                    try:
                        info = svc.as_dict()
                        name = str(info.get("name") or "")
                        disp = str(info.get("display_name") or name)
                        status = str(info.get("status") or "unknown")
                        if qf and qf not in name.lower() and qf not in disp.lower():
                            continue
                        rank = 0 if status == "running" else 1
                        rows.append((rank, f"• {name} ({disp[:38]}) — {status}"))
                    except Exception:
                        continue
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر قراءة الخدمات: {exc}"}
            rows.sort(key=lambda x: (x[0], x[1]))
            return {
                "ok": True,
                "skill_id": skill_id,
                "text": "\n".join(r[1] for r in rows[:25]) or "لا توجد خدمات مطابقة.",
            }

        if skill_id == "files.search_inside":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            folder = str(p.get("path") or (parts_raw[0].strip() if parts_raw else ""))
            needle = str(p.get("query") or (parts_raw[1].strip() if len(parts_raw) > 1 else "")).strip()
            if not folder or not needle:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل: مسار_المجلد|كلمة_البحث"}
            if not is_path_allowed(folder, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المجلد خارج المجلدات المسموحة."}
            root = Path(folder)
            if not root.is_dir():
                return {"ok": False, "skill_id": skill_id, "text": "المجلد غير موجود."}
            exts = {".txt", ".md", ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".csv", ".log", ".yaml", ".yml", ".html", ".css"}
            hits: list[str] = []
            low_needle = needle.lower()
            for fp in root.rglob("*"):
                if not fp.is_file() or fp.suffix.lower() not in exts:
                    continue
                try:
                    if fp.stat().st_size > 1_000_000:
                        continue
                    for ln_no, line in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                        if low_needle in line.lower():
                            rel = fp.relative_to(root)
                            hits.append(f"{rel}:{ln_no}: {line.strip()[:90]}")
                            if len(hits) >= 25:
                                break
                except Exception:
                    continue
                if len(hits) >= 25:
                    break
            return {
                "ok": True,
                "skill_id": skill_id,
                "count": len(hits),
                "text": "\n".join(hits) or f"لا توجد نتائج لـ «{needle}» داخل {root.name}.",
            }

        if skill_id == "files.csv_summary":
            src = str(p.get("path") or raw_input or "").strip()
            if not is_path_allowed(src, settings):
                return {"ok": False, "skill_id": skill_id, "text": "الملف خارج المجلدات المسموحة."}
            fp = Path(src)
            if not fp.is_file():
                return {"ok": False, "skill_id": skill_id, "text": "ملف CSV غير موجود."}
            with fp.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                reader = list(csv.reader(fh))
            if not reader:
                return {"ok": True, "skill_id": skill_id, "rows": 0, "text": "ملف CSV فارغ."}
            headers = reader[0]
            data_rows = reader[1:]
            empty_cells = sum(1 for row in data_rows for cell in row if not str(cell).strip())
            sample = "\n".join(" | ".join(r[:6]) for r in data_rows[:3])
            return {
                "ok": True,
                "skill_id": skill_id,
                "rows": len(data_rows),
                "columns": headers,
                "text": (
                    f"ملف {fp.name}: {len(data_rows)} صف × {len(headers)} عمود (خلايا فارغة: {empty_cells})\n"
                    f"الأعمدة: {', '.join(headers[:10])}\n"
                    + (f"أول صفوف:\n{sample}" if sample else "")
                ).strip(),
            }

        if skill_id == "files.duplicate_finder":
            folder = str(p.get("path") or raw_input or "").strip()
            if not is_path_allowed(folder, settings):
                return {"ok": False, "skill_id": skill_id, "text": "المجلد خارج المجلدات المسموحة."}
            root = Path(folder)
            if not root.is_dir():
                return {"ok": False, "skill_id": skill_id, "text": "المجلد غير موجود."}
            by_size: dict[int, list[Path]] = {}
            scanned = 0
            for fp in root.rglob("*"):
                if not fp.is_file():
                    continue
                scanned += 1
                if scanned > 4000:
                    break
                try:
                    sz = fp.stat().st_size
                    if sz > 0:
                        by_size.setdefault(sz, []).append(fp)
                except Exception:
                    continue
            by_hash: dict[str, list[Path]] = {}
            for sz, group in by_size.items():
                if len(group) < 2:
                    continue
                for fp in group:
                    try:
                        h = hashlib.sha256(fp.read_bytes()).hexdigest()
                        by_hash.setdefault(h, []).append(fp)
                    except Exception:
                        continue
            dups = [paths for paths in by_hash.values() if len(paths) > 1]
            wasted_kb = round(sum((len(g) - 1) * g[0].stat().st_size for g in dups) / 1024.0, 1) if dups else 0.0
            lines = [f"• ({len(g)} نسخ) " + " == ".join(x.name for x in g[:4]) for g in dups[:12]]
            return {
                "ok": True,
                "skill_id": skill_id,
                "duplicates": len(dups),
                "text": (
                    f"تم فحص {scanned} ملف — مجموعات التكرار: {len(dups)} (مساحة مهدرة: {wasted_kb} KB)\n"
                    + "\n".join(lines)
                ).strip(),
            }

        if skill_id == "tools.date_diff":
            parts_raw = raw_input.split("|", 1) if "|" in raw_input else []
            d1_s = str(p.get("date1") or (parts_raw[0].strip() if len(parts_raw) == 2 else "")).strip()
            d2_s = str(p.get("date2") or (parts_raw[1].strip() if len(parts_raw) == 2 else raw_input.strip())).strip()
            if not d2_s:
                found = re.findall(r"\d{4}-\d{2}-\d{2}", raw_input)
                if len(found) >= 2:
                    d1_s, d2_s = found[0], found[1]
                elif len(found) == 1:
                    d2_s = found[0]
            if not d2_s:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل تاريخاً بصيغة YYYY-MM-DD (أو date1|date2)."}
            try:
                d1 = date.fromisoformat(d1_s[:10]) if d1_s else date.today()
                d2 = date.fromisoformat(d2_s[:10])
                diff = (d2 - d1).days
                abs_d = abs(diff)
                weeks = round(abs_d / 7.0, 1)
                return {
                    "ok": True,
                    "skill_id": skill_id,
                    "diff_days": diff,
                    "weeks": weeks,
                    "text": f"من {d1.isoformat()} إلى {d2.isoformat()}: {abs_d} يوم (~{weeks} أسبوع) {'متبقي' if diff >= 0 else 'منقضٍ'}.",
                }
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"تاريخ غير صالح: {exc}"}

        if skill_id == "tools.timestamp_convert":
            val = str(p.get("value") or raw_input or "").strip()
            cairo_tz = _safe_tz("Africa/Cairo", 2)
            if not val:
                now_utc = datetime.now(timezone.utc)
                now_cai = now_utc.astimezone(cairo_tz)
                ep = int(now_utc.timestamp())
                return {
                    "ok": True,
                    "skill_id": skill_id,
                    "epoch": ep,
                    "text": f"Epoch الآن: {ep}\nالقاهرة: {now_cai.strftime('%Y-%m-%d %H:%M:%S')}\nUTC: {now_utc.strftime('%Y-%m-%d %H:%M:%S')}",
                }
            try:
                if re.fullmatch(r"-?\d+(?:\.\d+)?", val):
                    num = float(val)
                    if abs(num) > 1e11:
                        num /= 1000.0
                    dt_utc = datetime.fromtimestamp(num, tz=timezone.utc)
                    dt_cai = dt_utc.astimezone(cairo_tz)
                    return {
                        "ok": True,
                        "skill_id": skill_id,
                        "epoch": int(num),
                        "text": f"القاهرة: {dt_cai.strftime('%Y-%m-%d %H:%M:%S')}\nUTC: {dt_utc.strftime('%Y-%m-%d %H:%M:%S')}",
                    }
                dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=cairo_tz)
                ep = int(dt.timestamp())
                return {"ok": True, "skill_id": skill_id, "epoch": ep, "text": f"Unix Epoch: {ep}"}
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"صيغة التوقيت غير واضحة ({exc})."}

        if skill_id == "tools.jwt_decode":
            tok = str(p.get("token") or raw_input or "").strip()
            parts = tok.split(".")
            if len(parts) < 2:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل توكن JWT صالح (header.payload.signature)."}
            try:
                def _b64json(seg: str) -> Any:
                    padded = seg + "=" * (-len(seg) % 4)
                    return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))

                hdr = _b64json(parts[0])
                pay = _b64json(parts[1])
                exp_note = ""
                if isinstance(pay, dict) and isinstance(pay.get("exp"), (int, float)):
                    exp_dt = datetime.fromtimestamp(float(pay["exp"]), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                    exp_note = f"\nينتهي في: {exp_dt}"
                return {
                    "ok": True,
                    "skill_id": skill_id,
                    "header": hdr,
                    "payload": pay,
                    "text": f"Header:\n{json.dumps(hdr, ensure_ascii=False, indent=2)}\n\nPayload:\n{json.dumps(pay, ensure_ascii=False, indent=2)}{exp_note}",
                }
            except Exception as exc:
                return {"ok": False, "skill_id": skill_id, "text": f"فشل قراءة JWT: {exc}"}

        if skill_id == "tools.url_codec":
            if "|" in raw_input:
                mode_u, body = raw_input.split("|", 1)
                mode_u = mode_u.strip().lower()
            else:
                body = str(p.get("text") or raw_input or "")
                mode_u = str(p.get("mode") or ("decode" if "%" in body else "encode")).lower()
            if not body:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل `encode|النص` أو `decode|الرابط`."}
            if mode_u.startswith("dec"):
                return {"ok": True, "skill_id": skill_id, "text": urllib.parse.unquote(body)}
            return {"ok": True, "skill_id": skill_id, "text": urllib.parse.quote(body, safe=":/?&=")}

        if skill_id == "image.info":
            from PIL import Image

            src = str(p.get("path") or raw_input or "").strip()
            if not src or not Path(src).exists():
                return {"ok": False, "skill_id": skill_id, "text": "مسار الصورة غير صحيح أو غير موجود."}
            if not is_path_allowed(src, settings):
                return {"ok": False, "skill_id": skill_id, "text": "الصورة خارج المجلدات المسموحة."}
            with Image.open(src) as img:
                w, h = img.size
                fmt = img.format or Path(src).suffix.lstrip(".").upper()
                mode_i = img.mode
            g = math.gcd(w, h) or 1
            kb = round(Path(src).stat().st_size / 1024.0, 1)
            return {
                "ok": True,
                "skill_id": skill_id,
                "width": w,
                "height": h,
                "format": fmt,
                "text": f"الصورة: {Path(src).name}\nالأبعاد: {w} × {h} px (نسبة {w // g}:{h // g})\nالصيغة: {fmt} ({mode_i}) · الحجم: {kb} KB",
            }

        if skill_id == "camera.capture":
            if settings.incognito:
                return {"ok": False, "skill_id": skill_id, "text": "الوضع الخفي مفعّل — تم منع استخدام الكاميرا لحماية خصوصيتك."}
            from vision.camera import capture_webcam_frame

            out_dir = Path(settings.outputs_dir or str(Path.home() / "Pictures" / "Soony"))
            dest = out_dir / f"soony_cam_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
            snap = capture_webcam_frame(save_path=dest)
            if not snap:
                return {"ok": False, "skill_id": skill_id, "text": "تعذر التقاط صورة من الكاميرا حالياً."}
            return {
                "ok": True,
                "skill_id": skill_id,
                "path": str(dest),
                "device": snap.device_name,
                "text": f"التقطتلك صورة من {snap.device_name} ({snap.width}×{snap.height}) واتحفظت في:\n{dest}",
            }

        if skill_id == "powershell.run":
            from powershell import run_powershell_capture

            cmd = str(p.get("command") or raw_input or "").strip()
            if not cmd:
                return {"ok": False, "skill_id": skill_id, "text": "اكتبي أمر PowerShell المطلوب تنفيذه."}
            ps_res = run_powershell_capture(cmd, timeout=45)
            return {
                "ok": bool(ps_res.get("ok")),
                "skill_id": skill_id,
                "returncode": ps_res.get("returncode", -1),
                "text": str(ps_res.get("output") or ""),
            }

        if skill_id == "apps.open_anything":
            from agent.launcher import open_anything_on_device

            tgt = str(p.get("target") or raw_input or "").strip()
            if not tgt:
                return {"ok": False, "skill_id": skill_id, "text": "حددي اسم التطبيق أو المجلد أو الملف."}
            res_open = open_anything_on_device(tgt, extra_roots=list(settings.allowed_directories or []))
            return {"ok": bool(res_open.get("ok")), "skill_id": skill_id, "text": str(res_open.get("text") or "تم")}

        if skill_id == "downloads.fetch_url":
            import asyncio as _asyncio
            from agent.downloader import download_file_from_url

            url = str(p.get("url") or raw_input or "").strip()
            try:
                dl_res = _asyncio.run(download_file_from_url(url))
            except RuntimeError:
                dl_res = {"ok": False, "text": "استخدم نقطة النهاية /downloads/fetch للتنزيل المتزامن."}
            return {"ok": bool(dl_res.get("ok")), "skill_id": skill_id, "path": dl_res.get("path", ""), "text": str(dl_res.get("text") or "")}

        if skill_id in {"apps.install_package", "app.install"}:
            import asyncio as _asyncio
            from concurrent.futures import ThreadPoolExecutor
            from agent.downloader import install_winget_package

            pkg = str(p.get("package") or p.get("app") or raw_input or "").strip()
            if not pkg:
                return {"ok": False, "skill_id": skill_id, "text": "حددي اسم البرنامج المطلوب تثبيته."}
            vis = bool(p.get("visible", False))
            try:
                _asyncio.get_running_loop()
                with ThreadPoolExecutor(max_workers=1) as ex:
                    ires = ex.submit(_asyncio.run, install_winget_package(pkg, visible=vis)).result()
            except RuntimeError:
                ires = _asyncio.run(install_winget_package(pkg, visible=vis))
            return {
                "ok": bool(ires.get("ok")),
                "skill_id": skill_id,
                "package_id": ires.get("package_id", pkg),
                "path": ires.get("path", ""),
                "text": str(ires.get("text") or ""),
            }

        if skill_id in {"design.photoshop", "design.powerpoint", "design.word"}:
            import asyncio as _asyncio
            from agent.creative import design_on_photoshop, design_powerpoint_deck, write_word_document

            topic = str(p.get("goal") or p.get("topic") or p.get("title") or raw_input or "تصميم سوني الإبداعي").strip()
            async def _run_creative() -> dict[str, Any]:
                if skill_id == "design.photoshop":
                    return await design_on_photoshop(topic, settings=settings)
                if skill_id == "design.powerpoint":
                    return await design_powerpoint_deck(topic, slides_count=int(p.get("slides_count", 6)), settings=settings)
                return await write_word_document(topic, settings=settings)

            try:
                cres = _asyncio.run(_run_creative())
            except RuntimeError:
                return {"ok": False, "skill_id": skill_id, "text": "استخدم ComputerUseAgent للتنفيذ غير المتزامن."}
            return {"ok": bool(cres.get("ok")), "skill_id": skill_id, "path": cres.get("path", ""), "text": str(cres.get("text") or "")}

        if skill_id == "desktop.mouse_keyboard":
            import pyautogui
            import pyperclip

            spec_cmd = str(p.get("command") or p.get("keys") or raw_input or "").strip()
            if not spec_cmd:
                return {"ok": False, "skill_id": skill_id, "text": "أدخل اختصاراً مثل ctrl+c أو text:مرحبا أو إحداثيات x,y."}
            if spec_cmd.lower().startswith("text:"):
                txt = spec_cmd[5:]
                pyperclip.copy(txt)
                pyautogui.hotkey("ctrl", "v")
                return {"ok": True, "skill_id": skill_id, "text": f"تمت كتابة النص مباشرة: {txt[:40]}"}
            m_xy = re.fullmatch(r"(\d+)\s*[,x]\s*(\d+)", spec_cmd)
            if m_xy:
                px, py = int(m_xy.group(1)), int(m_xy.group(2))
                pyautogui.moveTo(px, py, duration=0.4, tween=pyautogui.easeInOutQuad)
                pyautogui.click(px, py)
                return {"ok": True, "skill_id": skill_id, "text": f"تم تحريك الماوس والنقر عند ({px}, {py})"}
            keys = [k.strip().lower() for k in re.split(r"[+\s]+", spec_cmd) if k.strip()]
            if len(keys) > 1:
                pyautogui.hotkey(*keys)
            else:
                pyautogui.press(keys[0])
            return {"ok": True, "skill_id": skill_id, "text": f"تم تنفيذ ضغط الكيبورد: {'+'.join(keys)}"}

        if skill_id in {"web.deep_research", "agent.deep_research", "document.format_studio"}:
            import asyncio as _asyncio
            import inspect as _inspect
            from concurrent.futures import ThreadPoolExecutor

            def _run_coro_sync(coro: Any) -> Any:
                try:
                    _asyncio.get_running_loop()
                except RuntimeError:
                    return _asyncio.run(coro)
                with ThreadPoolExecutor(max_workers=1) as ex:
                    return ex.submit(_asyncio.run, coro).result()

            if skill_id in {"web.deep_research", "agent.deep_research"}:
                import agent.deep_research as _dr_mod
                from agent.deep_research import run_deep_research
                from agent.reasoning import decompose_detailed_goal
                from logging_hub import EventHub
                from router.llm_router import LLMRouter

                query = str(p.get("query") or p.get("goal") or raw_input or "").strip()
                if not query:
                    return {"ok": False, "skill_id": skill_id, "text": "اكتبي موضوع البحث العميق المطلوب."}
                tmp_hub = EventHub()
                tmp_router = LLMRouter(tmp_hub)
                sig_params = _inspect.signature(run_deep_research).parameters
                dr_kwargs: dict[str, Any] = {
                    "settings": settings,
                    "router": tmp_router,
                    "hub": tmp_hub,
                    "target_sources": p.get("sources_count"),
                    "visible_chrome": bool(p.get("visible", skill_id == "web.deep_research")),
                }
                if "target_pages" in sig_params and (p.get("target_pages") or p.get("pages")):
                    dr_kwargs["target_pages"] = int(p.get("target_pages") or p.get("pages"))
                if "font_size" in sig_params and p.get("font_size") is not None:
                    dr_kwargs["font_size"] = float(p["font_size"])
                if "include_images" in sig_params and p.get("include_images") is not None:
                    dr_kwargs["include_images"] = bool(p["include_images"])
                if "min_pages" in sig_params and p.get("min_pages") is not None:
                    dr_kwargs["min_pages"] = int(p["min_pages"])
                if "exact_sources_limit" in sig_params and p.get("exact_sources_limit") is not None:
                    dr_kwargs["exact_sources_limit"] = int(p["exact_sources_limit"])
                q_det = decompose_detailed_goal(query)
                cont_from = str(p.get("continue_from") or p.get("existing_path") or p.get("path") or "").strip()
                if (not cont_from or not Path(cont_from).exists()) and q_det.get("is_continuation"):
                    finder = getattr(_dr_mod, "find_latest_continuable_document", None)
                    if callable(finder):
                        try:
                            out_d = Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()
                            found_c = finder(str(p.get("hint") or q_det.get("target_file_hint") or ""), outputs_dir=out_d)
                            if found_c and Path(found_c).exists():
                                cont_from = str(found_c)
                        except Exception:
                            pass
                if "continue_from" in sig_params and cont_from:
                    dr_kwargs["continue_from"] = cont_from
                ext_pg = p.get("extend_pages") if p.get("extend_pages") is not None else q_det.get("extend_pages")
                if "extend_pages" in sig_params and ext_pg is not None:
                    dr_kwargs["extend_pages"] = int(ext_pg)
                out_fmt = str(p.get("out_format") or "").strip().lower()
                if "output_formats" in sig_params and out_fmt in {"docx", "pdf", "md"}:
                    dr_kwargs["output_formats"] = (out_fmt,)
                elif "out_format" in sig_params and out_fmt:
                    dr_kwargs["out_format"] = out_fmt
                dres = _run_coro_sync(run_deep_research(query, **dr_kwargs))
                out_path = str(dres.get("path") or dres.get("docx_path") or dres.get("pdf_path") or dres.get("md_path") or dres.get("output_path") or "")
                if not out_path and out_fmt in {"docx", "pdf", "md"} and dres.get("report"):
                    from workspace.outputs_gen import generate_artifact_file

                    out_dir = Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()
                    out_path, _ = generate_artifact_file(query[:60], out_fmt, str(dres["report"]), out_dir)
                if dres.get("ok"):
                    try:
                        from agent.github_skills import _open_db

                        db_r, _ = _open_db(settings)
                        try:
                            for k_art, p_key in (("docx", "docx_path"), ("pdf", "pdf_path"), ("md", "md_path")):
                                ap = str(dres.get(p_key) or "")
                                if ap:
                                    db_r.upsert_media_artifact(k_art, ap, title=query[:80], prompt=query)
                            if out_path and not any(dres.get(k) for k in ("docx_path", "pdf_path", "md_path")):
                                ext_k = Path(out_path).suffix.lstrip(".").lower() or "file"
                                db_r.upsert_media_artifact(ext_k, out_path, title=query[:80], prompt=query)
                        finally:
                            db_r.close()
                    except Exception:
                        pass
                return {
                    "ok": bool(dres.get("ok")),
                    "skill_id": skill_id,
                    "sources_count": dres.get("sources_count", 0),
                    "path": out_path,
                    "docx_path": dres.get("docx_path", ""),
                    "pdf_path": dres.get("pdf_path", ""),
                    "report": dres.get("report", ""),
                    "text": str(dres.get("text") or ""),
                }

            from agent.creative import format_document_studio

            instr = str(p.get("instruction") or raw_input or "فونت 12").strip()
            fpath = str(p.get("path") or "").strip()
            if not fpath and ("|" in instr):
                left, right = instr.split("|", 1)
                if Path(left.strip()).exists():
                    fpath, instr = left.strip(), right.strip()
            fres = _run_coro_sync(
                format_document_studio(instr, file_path=fpath, settings=settings)
            )
            return {
                "ok": bool(fres.get("ok")),
                "skill_id": skill_id,
                "path": fres.get("path", ""),
                "text": str(fres.get("text") or ""),
            }

        if skill_id in {"creative.generate_image", "creative.generate_video", "learning.study_now", "learning.status", "cloud.sync_now", "cloud.status", "git.sync_now", "religion.ask", "religion.azkar", "license.status"}:
            import asyncio as _asyncio
            from concurrent.futures import ThreadPoolExecutor

            def _run_skill_coro(coro: Any) -> Any:
                try:
                    _asyncio.get_running_loop()
                except RuntimeError:
                    return _asyncio.run(coro)
                with ThreadPoolExecutor(max_workers=1) as ex:
                    return ex.submit(_asyncio.run, coro).result()

            if skill_id == "creative.generate_image":
                from agent.creative import generate_image_file
                from logging_hub import EventHub
                from router.llm_router import LLMRouter

                img_prompt = str(p.get("prompt") or raw_input or "").strip()
                vis = bool(p.get("visible", True))
                tmp_hub = EventHub()
                tmp_router = LLMRouter(tmp_hub)
                ires = _run_skill_coro(
                    generate_image_file(img_prompt, settings=settings, hub=tmp_hub, open_visible=vis, router=tmp_router)
                )
                ipath = str(ires.get("path") or "")
                if ires.get("ok") and ipath:
                    try:
                        from agent.github_skills import _open_db
                        db_c, should_c = _open_db(settings)
                        try:
                            db_c.upsert_media_artifact("image", ipath, title=img_prompt[:80], prompt=img_prompt, metadata={"provider": ires.get("provider", "")})
                        finally:
                            if should_c:
                                db_c.close()
                    except Exception:
                        pass
                return {
                    "ok": bool(ires.get("ok")),
                    "skill_id": skill_id,
                    "path": ipath,
                    "provider": ires.get("provider", ""),
                    "text": str(ires.get("text") or "تعذر توليد الصورة."),
                }

            if skill_id == "creative.generate_video":
                from agent.creative import generate_video_file
                from logging_hub import EventHub
                from router.llm_router import LLMRouter

                vid_prompt = str(p.get("prompt") or raw_input or "").strip()
                vis = bool(p.get("visible", False))
                dur = int(p.get("duration_sec") or 8)
                tmp_hub = EventHub()
                tmp_router = LLMRouter(tmp_hub)
                vres = _run_skill_coro(
                    generate_video_file(vid_prompt, settings=settings, hub=tmp_hub, router=tmp_router, duration_sec=dur, open_visible=vis)
                )
                vpath = str(vres.get("path") or "")
                if vres.get("ok") and vpath:
                    try:
                        from agent.github_skills import _open_db
                        db_c, should_c = _open_db(settings)
                        try:
                            db_c.upsert_media_artifact("video", vpath, title=vid_prompt[:80], prompt=vid_prompt, metadata={"provider": vres.get("provider", ""), "duration_sec": vres.get("duration_sec", dur)})
                        finally:
                            if should_c:
                                db_c.close()
                    except Exception:
                        pass
                return {
                    "ok": bool(vres.get("ok")),
                    "skill_id": skill_id,
                    "path": vpath,
                    "provider": vres.get("provider", ""),
                    "text": str(vres.get("text") or "تعذر إنشاء الفيديو."),
                }

            if skill_id in {"religion.ask", "religion.azkar"}:
                q_rel = str(p.get("query") or p.get("topic") or raw_input or ("أذكار الصباح والمساء" if skill_id == "religion.azkar" else "")).strip()
                if skill_id == "religion.azkar" and "اذكار" not in q_rel and "أذكار" not in q_rel:
                    q_rel = f"أذكار {q_rel}"
                try:
                    from agent.religious_knowledge import lookup_religious_knowledge

                    rel_res = lookup_religious_knowledge(q_rel, max_items=int(p.get("limit") or 5))
                    txt_rel = str(rel_res.get("formatted_context") or "").strip()
                    if not txt_rel and rel_res.get("items"):
                        txt_rel = "\n\n".join(
                            f"• {it.get('title', '')}: {it.get('content', it.get('summary', ''))}"
                            for it in rel_res["items"][:5]
                            if isinstance(it, dict)
                        )
                    return {
                        "ok": bool(rel_res.get("matched") or txt_rel),
                        "skill_id": skill_id,
                        "matched": bool(rel_res.get("matched")),
                        "items": rel_res.get("items") or [],
                        "text": txt_rel or f"لم يتم العثور على مرجع مباشر لـ «{q_rel}» في قاعدة المعرفة الدينية.",
                    }
                except ImportError:
                    return {"ok": False, "skill_id": skill_id, "text": "وحدة المعرفة الدينية غير مفعلة حالياً."}

            from agent.github_skills import _open_db
            db_l, should_c = _open_db(settings)
            try:
                if skill_id == "license.status":
                    if hasattr(db_l, "ensure_license_codes_seeded"):
                        db_l.ensure_license_codes_seeded(100)
                    try:
                        st_lic = db_l.get_license_status(current_version=get_app_version())
                    except TypeError:
                        st_lic = db_l.get_license_status()
                    if st_lic.get("admin_active"):
                        rem_sec = max(0, int(st_lic.get("admin_remaining_sec") or 0))
                        rem_min = max(1, (rem_sec + 59) // 60) if rem_sec > 0 else 0
                        act_txt = f"وضع الأدمن المؤقت ✓ (متبقي {rem_min} دقيقة على المسح التلقائي عند الخمول)"
                        bound_txt = "وضع الأدمن (بدون ربط IP)"
                    else:
                        act_txt = (
                            "مفعّل ✓"
                            if st_lic.get("activated")
                            else ("مقفل ⚠" if st_lic.get("app_locked") else "غير مفعّل")
                        )
                        bound_txt = st_lic.get("bound_ip") or "غير مربوط بعد"
                    total_codes = int(st_lic.get("total_codes") or 100)
                    std_codes = int(st_lic.get("standard_codes") or 0)
                    online_codes = int(st_lic.get("online_codes") or total_codes)
                    codes_summary = (
                        f"{total_codes} كود سحابي (cloud_online)"
                        if std_codes == 0
                        else f"{total_codes} كود ({std_codes} عادي + {online_codes} سحابي cloud_online)"
                    )
                    return {
                        "ok": True,
                        "skill_id": skill_id,
                        "license": st_lic,
                        "text": (
                            f"حالة الترخيص: {act_txt} · الإصدار: {st_lic.get('version')}\n"
                            f"IP الحالي: {st_lic.get('current_ip')} · IP المربوط: {bound_txt}\n"
                            f"الأكواد المسجلة بالنظام: {codes_summary} · محاولات التجاوز: {st_lic.get('mismatch_attempts', 0)}"
                        ),
                    }
                if skill_id == "learning.status":
                    from agent.self_trainer import get_self_trainer
                    st = get_self_trainer(db=db_l).status()
                    return {
                        "ok": True,
                        "skill_id": skill_id,
                        "status": st,
                        "text": (
                            f"التعلم الذاتي اليوم ({st.get('study_date')}): "
                            f"{st.get('active_minutes', 0)} / {st.get('target_minutes', 60)} دقيقة "
                            f"({st.get('progress_pct', 0)}%) · مستودعات متعلمة: {st.get('total_learned_repos', 0)} "
                            f"· توجيهات ذاتية: {st.get('total_directives', 0)}"
                        ),
                    }
                if skill_id == "learning.study_now":
                    from agent.self_trainer import get_self_trainer
                    trainer = get_self_trainer(db=db_l)
                    rep = _run_skill_coro(trainer.run_study_cycle(max_seconds=25.0, download_repos=True))
                    return {
                        "ok": bool(rep.get("ok")),
                        "skill_id": skill_id,
                        "report": rep,
                        "text": f"تم إتمام دورة تعلم ذاتي من GitHub ({rep.get('topic')}): مستودعات={len(rep.get('studied_repos') or [])}, مهارات+={rep.get('skills_added', 0)}, توجيهات+={rep.get('directives_added', 0)}.",
                    }
                if skill_id == "cloud.status":
                    from storage.cloud_sync import get_cloud_sync
                    cs = get_cloud_sync(db=db_l, settings=settings).status()
                    return {
                        "ok": True,
                        "skill_id": skill_id,
                        "status": cs,
                        "text": f"معرّف النسخة: {cs.get('device_id')} · المزود: {cs.get('provider')} · المعلقة بالـ outbox: {cs.get('pending_count', 0)} · مرفوع: {cs.get('synced_count', 0)}",
                    }
                if skill_id == "cloud.sync_now":
                    from storage.cloud_sync import get_cloud_sync
                    res_s = _run_skill_coro(get_cloud_sync(db=db_l, settings=settings).sync_pending(limit=100))
                    return {
                        "ok": bool(res_s.get("ok")),
                        "skill_id": skill_id,
                        "sync": res_s,
                        "text": str(res_s.get("message") or f"مزامنة السحابة: pushed={res_s.get('pushed', 0)}, pulled={res_s.get('pulled', 0)}"),
                    }
            finally:
                if should_c:
                    db_l.close()

            if skill_id == "git.sync_now":
                import shutil
                import subprocess

                repo_dir = get_repo_root()
                if not (repo_dir / ".git").exists():
                    return {"ok": False, "skill_id": skill_id, "text": "مجلد المشروع ليس مستودع Git بعد."}
                msg = str(p.get("message") or raw_input or "chore(soony): sync updates")[:100]
                if not shutil.which("git"):
                    return {"ok": False, "skill_id": skill_id, "text": "أداة git غير متوفرة."}
                rc_rem = subprocess.run(["git", "-C", str(repo_dir), "remote", "get-url", "origin"], capture_output=True, text=True)
                if rc_rem.returncode != 0 or not rc_rem.stdout.strip():
                    return {"ok": False, "skill_id": skill_id, "text": "المستودع المحلي `soony` مهيأ، لكن لم يتم ربط `origin` / تسجيل دخول GitHub بعد (`gh auth login`)."}
                subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], capture_output=True, text=True)
                subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", msg], capture_output=True, text=True)
                pr = subprocess.run(["git", "-C", str(repo_dir), "push"], capture_output=True, text=True, timeout=20.0)
                if pr.returncode == 0:
                    return {"ok": True, "skill_id": skill_id, "text": "تم رفع أحدث تعديلات `soony` إلى GitHub بنجاح."}
                return {"ok": False, "skill_id": skill_id, "text": f"تعذر الرفع على GitHub (تأكد من `gh auth login`): {pr.stderr.strip()[:220]}"}

        return {"ok": False, "skill_id": skill_id, "text": f"مهارة غير منفذة: {skill_id}"}
