"""Universal Windows UI Automation (UIA), window focusing, bilingual control search, and UI state verification."""

from __future__ import annotations

import asyncio
import hashlib
import re
import sys
import time
from typing import Any

_AR_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670]")

_BILINGUAL_UI_SYNONYMS: tuple[tuple[str, ...], ...] = (
    ("save", "حفظ", "save as", "حفظ باسم"),
    ("open", "فتح"),
    ("new", "جديد", "جديدة"),
    ("close", "اغلاق", "إغلاق", "قفل", "exit", "خروج"),
    ("file", "ملف"),
    ("edit", "تحرير", "تعديل"),
    ("view", "عرض"),
    ("search", "find", "بحث", "ابحث"),
    ("address", "url", "عنوان", "شريط العنوان", "address bar"),
    ("blank document", "مستند فارغ", "صفحة جديدة"),
    ("blank workbook", "مصنف فارغ"),
    ("blank presentation", "عرض تقديمي فارغ"),
    ("brush", "brushes", "فرش", "الفرش", "فرشاة", "فرشاه"),
    ("pencil", "قلم", "قلم رصاص"),
    ("eraser", "ممحاه", "ممحاة", "استيكة"),
    ("fill", "bucket", "تعبئة", "تعبئه", "دلو"),
    ("shapes", "اشكال", "أشكال"),
    ("colors", "edit colors", "الوان", "ألوان", "تحرير الالوان"),
    ("size", "thickness", "حجم", "سمك"),
    ("text", "نص"),
    ("send", "ارسال", "إرسال", "submit"),
    ("reply", "رد"),
    ("ok", "موافق", "confirm", "تأكيد"),
    ("cancel", "الغاء", "إلغاء"),
    ("yes", "نعم"),
    ("no", "لا"),
    ("apply", "تطبيق"),
    ("next", "التالي"),
    ("back", "previous", "رجوع", "السابق"),
    ("settings", "preferences", "اعدادات", "إعدادات", "تفضيلات"),
    ("copy", "نسخ"),
    ("paste", "لصق"),
    ("cut", "قص"),
    ("undo", "تراجع"),
    ("redo", "اعادة", "إعادة"),
    ("delete", "remove", "حذف", "ازالة"),
    ("maximize", "تكبير"),
    ("minimize", "تصغير"),
    ("restore", "استعادة"),
    ("tab", "new tab", "تبويب", "علامة تبويب جديدة"),
    ("menu", "قائمة"),
    ("download", "تنزيل", "تحميل"),
    ("print", "طباعة"),
    ("share", "مشاركة"),
    ("play", "تشغيل"),
    ("pause", "ايقاف مؤقت", "إيقاف مؤقت"),
    ("mute", "كتم"),
    ("run", "تشغيل", "start", "بدء"),
    ("folder", "مجلد"),
)

_WINDOW_ALIASES: dict[str, tuple[str, ...]] = {
    "photoshop": ("photoshop", "adobe photoshop", "فوتوشوب"),
    "illustrator": ("illustrator", "adobe illustrator", "اليستريتور"),
    "paint": ("paint", "mspaint", "الرسام"),
    "mspaint": ("paint", "mspaint", "الرسام"),
    "الرسام": ("paint", "mspaint", "الرسام"),
    "word": ("word", "winword", "document", "مستند", "وورد"),
    "powerpoint": ("powerpoint", "powerpnt", "presentation", "عرض تقديمي", "باوربوينت"),
    "excel": ("excel", "اكسيل", "إكسيل"),
    "chrome": ("chrome", "google chrome", "كروم"),
    "edge": ("edge", "msedge", "ايدج"),
    "firefox": ("firefox", "فايرفوكس"),
    "vscode": ("visual studio code", "code.exe", "code"),
    "code": ("visual studio code", "code.exe", "code"),
    "powershell": ("powershell", "windows terminal", "windowsterminal", "pwsh"),
    "cmd": ("command prompt", "cmd.exe", "موجه الأوامر"),
    "notepad": ("notepad", "المفكرة"),
    "المفكرة": ("notepad", "المفكرة"),
    "explorer": ("file explorer", "explorer", "مستكشف الملفات"),
    "مستكشف الملفات": ("file explorer", "explorer", "مستكشف الملفات"),
    "calculator": ("calculator", "calc", "الحاسبة", "الآلة الحاسبة"),
    "الحاسبة": ("calculator", "calc", "الحاسبة"),
    "settings": ("settings", "الإعدادات", "الاعدادات"),
    "whatsapp": ("whatsapp", "واتساب"),
    "telegram": ("telegram", "تيليجرام", "تليجرام"),
    "discord": ("discord", "ديسكورد"),
    "spotify": ("spotify", "سبوتيفاي"),
    "vlc": ("vlc", "vlc media player"),
}

_INTERACTIVE_CONTROL_TYPES: set[str] = {
    "ButtonControl",
    "SplitButtonControl",
    "EditControl",
    "DocumentControl",
    "MenuItemControl",
    "TabItemControl",
    "HyperlinkControl",
    "ListItemControl",
    "TreeItemControl",
    "DataItemControl",
    "ComboBoxControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "SliderControl",
}

_CONTAINER_NAMED_TYPES: set[str] = {
    "CustomControl",
    "TextControl",
    "ImageControl",
    "PaneControl",
}


def _norm_ui_text(text: str) -> str:
    clean = _AR_DIACRITICS.sub("", (text or "").strip().lower())
    clean = (
        clean.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )
    return re.sub(r"\s+", " ", clean).strip()


def _expand_ui_keywords(keywords: list[str]) -> tuple[list[str], list[str]]:
    """Returns (primary_normalized_keys, synonym_expanded_keys) covering Arabic & English UI labels."""
    primary: list[str] = []
    expanded: list[str] = []
    seen_p: set[str] = set()
    seen_e: set[str] = set()

    for raw in keywords:
        nk = _norm_ui_text(str(raw))
        if nk and nk not in seen_p:
            seen_p.add(nk)
            primary.append(nk)
            if nk not in seen_e:
                seen_e.add(nk)
                expanded.append(nk)
        for group in _BILINGUAL_UI_SYNONYMS:
            norm_group = [_norm_ui_text(g) for g in group]
            if nk and any(nk == g or (len(nk) >= 3 and (nk in g or g in nk)) for g in norm_group):
                for g in norm_group:
                    if g and g not in seen_e:
                        seen_e.add(g)
                        expanded.append(g)
    return primary, expanded


def _get_process_name(pid: int) -> str:
    if not pid:
        return ""
    try:
        import psutil

        return psutil.Process(int(pid)).name()
    except Exception:
        return ""


def _get_window_title_ctypes(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        ln = user32.GetWindowTextLengthW(hwnd)
        if ln <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(ln + 1)
        user32.GetWindowTextW(hwnd, buf, ln + 1)
        return (buf.value or "").strip()
    except Exception:
        return ""


def _resolve_target_hwnd(window_query: str = "") -> int:
    """Finds HWND for a matching window query (title, process, or UWP child) or returns foreground HWND."""
    if sys.platform != "win32":
        return 0
    import ctypes

    user32 = ctypes.windll.user32
    q = (window_query or "").strip()
    if not q:
        return int(user32.GetForegroundWindow() or 0)
    wins = list_windows_detailed(limit=40, include_soony=False)
    q_norm = _norm_ui_text(q)
    terms = [q_norm]
    for alias_k, alias_vals in _WINDOW_ALIASES.items():
        if _norm_ui_text(alias_k) in q_norm or q_norm in _norm_ui_text(alias_k):
            terms.extend(_norm_ui_text(v) for v in alias_vals)

    best_hwnd = 0
    best_score = -1
    for w in wins:
        t_norm = _norm_ui_text(w.get("title", ""))
        p_norm = _norm_ui_text(w.get("process", ""))
        c_norm = _norm_ui_text(w.get("child_processes", ""))
        hay = f"{t_norm} {p_norm} {c_norm}"
        for term in terms:
            if not term or term not in hay:
                continue
            score = 10 if term == p_norm.replace(".exe", "") else 5
            if not w.get("is_iconic"):
                score += 20
            if w.get("is_foreground"):
                score += 5
            if score > best_score:
                best_score = score
                best_hwnd = int(w["hwnd"])
    return best_hwnd or int(user32.GetForegroundWindow() or 0)


def list_windows_detailed(limit: int = 24, *, include_soony: bool = False) -> list[dict[str, Any]]:
    """Lists visible top-level Windows apps with title, process, UWP child process, HWND, and rect."""
    if sys.platform != "win32":
        return []
    results: list[dict[str, Any]] = []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        fg_hwnd = int(user32.GetForegroundWindow() or 0)
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _child_procs_for_uwp(parent_hwnd: int) -> str:
            procs: set[str] = set()

            def _ccb(chwnd: int, _lp: int) -> bool:
                cpid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(chwnd, ctypes.byref(cpid))
                if cpid.value:
                    pn = _get_process_name(cpid.value)
                    if pn and pn.lower() != "applicationframehost.exe":
                        procs.add(pn)
                return len(procs) < 4

            try:
                user32.EnumChildWindows(parent_hwnd, WNDENUMPROC(_ccb), 0)
            except Exception:
                pass
            return " ".join(sorted(procs))

        def _cb(hwnd: int, _lp: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            title = _get_window_title_ctypes(hwnd)
            if not title:
                return True
            t_low = title.lower()
            if not include_soony and ("soony" in t_low or "سوني" in t_low):
                return True
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            if (rect.right - rect.left) < 40 or (rect.bottom - rect.top) < 40:
                return True
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc = _get_process_name(pid.value)
            child_procs = _child_procs_for_uwp(hwnd) if proc.lower() == "applicationframehost.exe" else ""
            results.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "process": proc,
                    "child_processes": child_procs,
                    "pid": int(pid.value),
                    "is_iconic": bool(user32.IsIconic(hwnd)),
                    "is_foreground": int(hwnd) == fg_hwnd,
                    "rect": (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                }
            )
            return len(results) < limit

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return results[:limit]


def get_foreground_window_meta() -> dict[str, Any]:
    """Returns structured metadata about the active Windows foreground application."""
    if sys.platform != "win32":
        return {"hwnd": 0, "title": "", "process": "", "pid": 0, "class_name": "", "rect": (0, 0, 0, 0)}
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow() or 0)
        if not hwnd:
            return {"hwnd": 0, "title": "", "process": "", "pid": 0, "class_name": "", "rect": (0, 0, 0, 0)}

        title = _get_window_title_ctypes(hwnd)
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        class_name = (cls_buf.value or "").strip()

        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc = _get_process_name(pid.value)

        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        l, t, r, b = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        pl = proc.lower()
        return {
            "hwnd": hwnd,
            "title": title,
            "process": proc,
            "pid": int(pid.value),
            "class_name": class_name,
            "rect": (l, t, r, b),
            "is_uwp": pl == "applicationframehost.exe" or "corewindow" in class_name.lower(),
            "is_electron": "chrome_widgetwin" in class_name.lower() and pl not in {"chrome.exe", "msedge.exe", "brave.exe"},
            "is_browser": pl in {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"},
        }
    except Exception:
        return {"hwnd": 0, "title": "", "process": "", "pid": 0, "class_name": "", "rect": (0, 0, 0, 0)}


def _extract_control_value(ctrl: Any, auto: Any) -> str:
    try:
        vp = ctrl.GetPattern(auto.PatternId.ValuePattern)
        if vp:
            val = getattr(vp, "Value", None)
            if val is not None:
                return str(val).strip()[:120]
    except Exception:
        pass
    return ""


def _sync_inspect_controls_impl(
    limit: int = 36,
    *,
    window_query: str = "",
    hwnd: int = 0,
    include_offscreen: bool = False,
    max_depth: int = 12,
    timeout_sec: float = 1.6,
) -> list[dict[str, Any]]:
    if sys.platform != "win32":
        return []
    controls: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, int, int]] = set()
    try:
        import uiautomation as auto

        deadline = time.monotonic() + max(0.3, float(timeout_sec))
        visited = 0
        max_nodes = 520

        with auto.UIAutomationInitializerInThread():
            target_hwnd = int(hwnd or 0)
            if not target_hwnd and window_query.strip():
                target_hwnd = _resolve_target_hwnd(window_query)

            win = None
            if target_hwnd:
                try:
                    win = auto.ControlFromHandle(target_hwnd)
                except Exception:
                    win = None
            if not win:
                win = auto.GetForegroundControl()
            if not win:
                import ctypes

                fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
                if fg:
                    win = auto.ControlFromHandle(fg)
            if not win:
                return []

            def _safe_children(node: Any) -> list[Any]:
                if time.monotonic() > deadline or visited >= max_nodes:
                    return []
                try:
                    return node.GetChildren() or []
                except Exception:
                    return []

            for ctrl, depth in auto.WalkTree(win, getChildren=_safe_children, maxDepth=max_depth):
                visited += 1
                if len(controls) >= limit or visited >= max_nodes or time.monotonic() > deadline:
                    break

                ctype = getattr(ctrl, "ControlTypeName", "") or ""
                is_primary = ctype in _INTERACTIVE_CONTROL_TYPES
                is_named_container = ctype in _CONTAINER_NAMED_TYPES
                if not (is_primary or is_named_container):
                    continue

                if not include_offscreen:
                    try:
                        if getattr(ctrl, "IsOffscreen", False):
                            continue
                    except Exception:
                        pass

                name = (getattr(ctrl, "Name", "") or "").strip()
                auto_id = (getattr(ctrl, "AutomationId", "") or "").strip()
                if is_named_container and not (name or auto_id):
                    continue
                if ctype == "PaneControl" and not auto_id:
                    continue

                # Skip silent nameless primary items unless they have a clear AutomationId
                display_name = name or auto_id
                if not display_name:
                    continue

                try:
                    rect = ctrl.BoundingRectangle
                    w = int(rect.width())
                    h = int(rect.height())
                    if w < 6 or h < 6:
                        continue
                    # Ignore giant full-window wrapper panes unless Edit/Document
                    if ctype in {"PaneControl", "CustomControl"} and (w > 1400 and h > 800):
                        continue
                    cx = int((rect.left + rect.right) // 2)
                    cy = int((rect.top + rect.bottom) // 2)
                except Exception:
                    continue

                short_type = ctype.replace("Control", "")
                dedup = (display_name[:60].lower(), short_type, cx // 8, cy // 8)
                if dedup in seen_keys:
                    continue
                seen_keys.add(dedup)

                try:
                    enabled = bool(getattr(ctrl, "IsEnabled", True))
                except Exception:
                    enabled = True

                val = _extract_control_value(ctrl, auto) if short_type in {"Edit", "ComboBox", "Document", "Slider"} else ""
                cls_name = (getattr(ctrl, "ClassName", "") or "").strip()
                controls.append(
                    {
                        "name": display_name[:90],
                        "type": short_type,
                        "automation_id": auto_id[:60],
                        "class_name": cls_name[:50],
                        "value": val,
                        "enabled": enabled,
                        "rect": (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                        "x": cx,
                        "y": cy,
                        "depth": int(depth),
                    }
                )
    except Exception:
        return []
    return controls


def _sync_inspect_controls(limit: int = 24) -> list[dict[str, Any]]:
    """Inspects interactive controls in the foreground Windows application via UIA."""
    return _sync_inspect_controls_impl(limit=limit)


def _score_control_match(
    item: dict[str, Any],
    primary_keys: list[str],
    expanded_keys: list[str],
    control_types: tuple[str, ...] = (),
) -> float:
    if control_types and item.get("type") not in control_types:
        return -1.0
    nm_norm = _norm_ui_text(str(item.get("name") or ""))
    aid_norm = _norm_ui_text(str(item.get("automation_id") or ""))
    if not nm_norm and not aid_norm:
        return -1.0

    best = -1.0
    for idx, key in enumerate(expanded_keys):
        if not key:
            continue
        is_primary = key in primary_keys
        bonus = 18.0 if is_primary else 0.0
        for field_val, aid_penalty in ((nm_norm, 0.0), (aid_norm, -6.0)):
            if not field_val:
                continue
            score = -1.0
            if field_val == key:
                score = 120.0 + bonus + aid_penalty
            elif field_val.startswith(key) or key.startswith(field_val):
                score = 80.0 + bonus + aid_penalty
            elif key in field_val:
                score = 55.0 + bonus + aid_penalty
            elif len(field_val) >= 4 and field_val in key:
                score = 35.0 + bonus + aid_penalty
            if score > best:
                best = score - (idx * 0.2)

    if best < 0:
        return -1.0
    if item.get("enabled", True) is False:
        best -= 50.0
    if item.get("type") in {"Button", "Edit", "MenuItem", "TabItem", "SplitButton", "ComboBox"}:
        best += 8.0
    return best


def _sync_find_control(
    keywords: list[str],
    control_types: tuple[str, ...] = (),
    *,
    window_query: str = "",
) -> dict[str, Any] | None:
    primary_keys, expanded_keys = _expand_ui_keywords([str(k) for k in keywords if str(k).strip()])
    if not expanded_keys:
        return None
    # Keep calling _sync_inspect_controls(48) directly when window_query is empty so tests mocking it pass seamlessly
    items = (
        _sync_inspect_controls(48)
        if not window_query.strip()
        else _sync_inspect_controls_impl(limit=64, window_query=window_query)
    )
    best_item: dict[str, Any] | None = None
    best_score = 0.0
    for item in items:
        sc = _score_control_match(item, primary_keys, expanded_keys, control_types)
        if sc > best_score:
            best_score = sc
            best_item = item
    return best_item


def _sync_find_control_center(
    keywords: list[str],
    control_types: tuple[str, ...] = (),
) -> tuple[int, int] | None:
    hit = _sync_find_control(keywords, control_types)
    if not hit:
        return None
    return int(hit["x"]), int(hit["y"])


async def inspect_foreground_controls(
    limit: int = 20,
    *,
    window_query: str = "",
    include_offscreen: bool = False,
    max_depth: int = 12,
) -> list[dict[str, Any]]:
    """Inspects interactive Windows UI Automation controls in the active or named window."""
    if not window_query and not include_offscreen and max_depth == 12:
        return await asyncio.to_thread(_sync_inspect_controls, limit)
    return await asyncio.to_thread(
        _sync_inspect_controls_impl,
        limit,
        window_query=window_query,
        include_offscreen=include_offscreen,
        max_depth=max_depth,
    )


async def find_control(
    keywords: list[str],
    control_types: tuple[str, ...] = (),
    *,
    window_query: str = "",
) -> dict[str, Any] | None:
    """Finds the best-scoring interactive UI control dict matching bilingual Arabic/English keywords."""
    return await asyncio.to_thread(_sync_find_control, keywords, control_types, window_query=window_query)


async def find_control_center(
    keywords: list[str],
    control_types: tuple[str, ...] = (),
) -> tuple[int, int] | None:
    """Locates the screen center (x, y) of a matching UI control for reliable clicking."""
    return await asyncio.to_thread(_sync_find_control_center, keywords, control_types)


async def get_ui_context_summary(limit: int = 12, *, window_query: str = "") -> str:
    """Builds a concise list of clickable controls in the active app for the planner."""
    items = (
        await inspect_foreground_controls(limit)
        if not window_query
        else await inspect_foreground_controls(limit, window_query=window_query)
    )
    if not items:
        return ""
    parts: list[str] = []
    for it in items[:limit]:
        extra = f"={it['value'][:24]}" if it.get("value") else ""
        parts.append(f"{it['name']}({it['type']}{extra}@{it['x']},{it['y']})")
    return ", ".join(parts)


def get_active_monitor_bounds() -> tuple[int, int, int, int]:
    """Returns (left, top, width, height) in physical desktop pixels of the monitor holding the cursor."""
    if sys.platform == "win32":
        try:
            import ctypes
            import mss

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            pt = POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            with mss.mss() as sct:
                mons = sct.monitors
                for m in mons[1:]:
                    if m["left"] <= pt.x < m["left"] + m["width"] and m["top"] <= pt.y < m["top"] + m["height"]:
                        return int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"])
                if len(mons) > 1:
                    m = mons[1]
                    return int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"])
        except Exception:
            pass
    try:
        import pyautogui

        sw, sh = pyautogui.size()
        return 0, 0, int(sw), int(sh)
    except Exception:
        return 0, 0, 1920, 1080


def get_client_canvas_bounds_sync(window_query: str = "") -> tuple[int, int, int, int] | None:
    """Locates the interactive document/canvas area inside an app window (e.g. Paint, Photoshop, Editor)."""
    if sys.platform != "win32":
        return None
    target_hwnd = _resolve_target_hwnd(window_query)
    if not target_hwnd:
        return None

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    win_rect = wintypes.RECT()
    if not user32.GetWindowRect(target_hwnd, ctypes.byref(win_rect)):
        return None
    wl, wt, wr, wb = int(win_rect.left), int(win_rect.top), int(win_rect.right), int(win_rect.bottom)
    ww, wh = wr - wl, wb - wt
    if ww < 200 or wh < 200:
        return None

    # First check UIA for a large Document / Image / Custom / Paint canvas element
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            win = auto.ControlFromHandle(target_hwnd)
            if win:
                best_area = 0
                best_rect: tuple[int, int, int, int] | None = None
                for ctrl, _d in auto.WalkTree(win, getChildren=lambda c: c.GetChildren(), maxDepth=9):
                    ctype = getattr(ctrl, "ControlTypeName", "") or ""
                    cls = (getattr(ctrl, "ClassName", "") or "").lower()
                    nm = (getattr(ctrl, "Name", "") or "").lower()
                    if ctype not in {"DocumentControl", "ImageControl", "PaneControl", "CustomControl"}:
                        continue
                    try:
                        r = ctrl.BoundingRectangle
                        rw, rh = int(r.width()), int(r.height())
                    except Exception:
                        continue
                    if rw < 180 or rh < 140:
                        continue
                    # Skip the outer top-level window frame itself
                    if rw >= ww - 12 and rh >= wh - 12:
                        continue
                    # Prefer explicit canvas/document/scroll client panels
                    bonus = 1.4 if (
                        ctype in {"DocumentControl", "ImageControl"}
                        or any(k in cls or k in nm for k in ("canvas", "paint", "scroll", "view", "editor"))
                    ) else 1.0
                    area = int(rw * rh * bonus)
                    if area > best_area and r.top >= wt + 70:
                        best_area = area
                        best_rect = (
                            max(wl + 16, int(r.left) + 12),
                            max(wt + 90, int(r.top) + 12),
                            min(wr - 16, int(r.right) - 12),
                            min(wb - 32, int(r.bottom) - 12),
                        )
                if best_rect and (best_rect[2] - best_rect[0]) >= 160 and (best_rect[3] - best_rect[1]) >= 120:
                    return best_rect
    except Exception:
        pass

    # Safe fallback interior inside the window (avoids title bar, ribbon ~190px, and bottom status bar ~48px)
    top_margin = min(215, max(120, int(wh * 0.24)))
    bot_margin = max(46, int(wh * 0.07))
    side_margin = max(36, int(ww * 0.06))
    return (wl + side_margin, wt + top_margin, wr - side_margin, wb - bot_margin)


async def get_client_canvas_bounds(window_query: str = "") -> tuple[int, int, int, int] | None:
    return await asyncio.to_thread(get_client_canvas_bounds_sync, window_query)


def get_ui_state_signature_sync(window_query: str = "") -> dict[str, Any]:
    """Captures a lightweight UIA state fingerprint (window title, process, focused control, controls digest)."""
    meta = get_foreground_window_meta()
    controls = _sync_inspect_controls_impl(limit=24, window_query=window_query, max_depth=8, timeout_sec=0.9)
    digest_src = "|".join(
        f"{c['name']}:{c['type']}:{c.get('value','')}:{c['x']},{c['y']}" for c in controls[:20]
    )
    focused_name = ""
    if sys.platform == "win32":
        try:
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                fc = auto.GetFocusedControl()
                if fc:
                    focused_name = (getattr(fc, "Name", "") or getattr(fc, "AutomationId", "") or "").strip()[:60]
        except Exception:
            pass
    return {
        "hwnd": meta.get("hwnd", 0),
        "title": meta.get("title", ""),
        "process": meta.get("process", ""),
        "focused": focused_name,
        "controls_count": len(controls),
        "controls_hash": hashlib.sha1(digest_src.encode("utf-8", errors="ignore")).hexdigest()[:16],
    }


async def get_ui_state_signature(window_query: str = "") -> dict[str, Any]:
    return await asyncio.to_thread(get_ui_state_signature_sync, window_query)


def verify_ui_state_changed_sync(
    before: dict[str, Any], after: dict[str, Any] | None = None, *, window_query: str = ""
) -> dict[str, Any]:
    """Verifies whether UI state changed between before and after snapshots."""
    cur = after if after is not None else get_ui_state_signature_sync(window_query)
    reasons: list[str] = []
    if before.get("hwnd") != cur.get("hwnd"):
        reasons.append("active_window_changed")
    if before.get("title") != cur.get("title"):
        reasons.append("window_title_changed")
    if before.get("focused") != cur.get("focused"):
        reasons.append("focus_changed")
    if before.get("controls_hash") != cur.get("controls_hash"):
        reasons.append("controls_tree_or_value_changed")
    return {"changed": bool(reasons), "reasons": reasons, "before": before, "after": cur}


async def verify_ui_state_changed(
    before: dict[str, Any], after: dict[str, Any] | None = None, *, window_query: str = ""
) -> dict[str, Any]:
    return await asyncio.to_thread(verify_ui_state_changed_sync, before, after, window_query=window_query)


def _try_invoke_uia_control_sync(
    keywords: list[str],
    control_types: tuple[str, ...] = (),
    *,
    window_query: str = "",
) -> bool:
    """Attempts native UIA pattern invocation (Invoke/Select/Toggle/Expand) without needing screen visibility."""
    if sys.platform != "win32":
        return False
    primary_keys, expanded_keys = _expand_ui_keywords([str(k) for k in keywords if str(k).strip()])
    if not expanded_keys:
        return False
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            target_hwnd = _resolve_target_hwnd(window_query)
            win = auto.ControlFromHandle(target_hwnd) if target_hwnd else auto.GetForegroundControl()
            if not win:
                return False
            best_ctrl = None
            best_score = 0.0
            for ctrl, _d in auto.WalkTree(win, getChildren=lambda c: c.GetChildren(), maxDepth=12):
                ctype = getattr(ctrl, "ControlTypeName", "") or ""
                short_type = ctype.replace("Control", "")
                if control_types and short_type not in control_types:
                    continue
                nm = (getattr(ctrl, "Name", "") or "").strip()
                aid = (getattr(ctrl, "AutomationId", "") or "").strip()
                if not (nm or aid):
                    continue
                item = {
                    "name": nm or aid,
                    "automation_id": aid,
                    "type": short_type,
                    "enabled": bool(getattr(ctrl, "IsEnabled", True)),
                }
                sc = _score_control_match(item, primary_keys, expanded_keys, control_types)
                if sc > best_score:
                    best_score = sc
                    best_ctrl = ctrl
            if best_ctrl is None:
                return False
            for pid, method in (
                (auto.PatternId.InvokePattern, "Invoke"),
                (auto.PatternId.SelectionItemPattern, "Select"),
                (auto.PatternId.TogglePattern, "Toggle"),
                (auto.PatternId.ExpandCollapsePattern, "Expand"),
            ):
                try:
                    pat = best_ctrl.GetPattern(pid)
                    if pat and hasattr(pat, method):
                        getattr(pat, method)()
                        return True
                except Exception:
                    continue
    except Exception:
        return False
    return False


async def click_control(
    keywords: list[str],
    *,
    control_types: tuple[str, ...] = (),
    window_query: str = "",
    prefer_uia_invoke: bool = False,
    button: str = "left",
    clicks: int = 1,
    verify: bool = True,
) -> dict[str, Any]:
    """Finds any Windows UI control by Arabic/English name and clicks or invokes it human-like, verifying UI change."""
    before_sig = await get_ui_state_signature(window_query) if verify else {}

    if prefer_uia_invoke and button == "left" and clicks == 1:
        invoked = await asyncio.to_thread(
            _try_invoke_uia_control_sync, keywords, control_types, window_query=window_query
        )
        if invoked:
            await asyncio.sleep(0.18)
            ver = await verify_ui_state_changed(before_sig, window_query=window_query) if verify else {"changed": True, "reasons": ["uia_invoke"]}
            return {"ok": True, "method": "uia_invoke", "state_changed": ver["changed"], "reasons": ver.get("reasons", [])}

    hit = await find_control(keywords, control_types=control_types, window_query=window_query)
    if hit:
        from agent.human_input import human_hover_and_click_sync

        tx, ty = await asyncio.to_thread(
            human_hover_and_click_sync, int(hit["x"]), int(hit["y"]), button=button, clicks=clicks, duration=0.38
        )
        await asyncio.sleep(0.18)
        ver = await verify_ui_state_changed(before_sig, window_query=window_query) if verify else {"changed": True, "reasons": []}
        return {
            "ok": True,
            "method": "human_mouse",
            "control": hit,
            "x": tx,
            "y": ty,
            "state_changed": ver["changed"],
            "reasons": ver.get("reasons", []),
        }

    # Final attempt via direct UIA Invoke in case control was offscreen/virtualized
    invoked = await asyncio.to_thread(
        _try_invoke_uia_control_sync, keywords, control_types, window_query=window_query
    )
    if invoked:
        await asyncio.sleep(0.18)
        ver = await verify_ui_state_changed(before_sig, window_query=window_query) if verify else {"changed": True, "reasons": ["uia_invoke"]}
        return {"ok": True, "method": "uia_invoke", "state_changed": ver["changed"], "reasons": ver.get("reasons", [])}

    return {"ok": False, "method": "none", "state_changed": False, "reasons": ["control_not_found"]}


async def type_into_control(
    keywords: list[str],
    text: str,
    *,
    control_types: tuple[str, ...] = ("Edit", "Document", "ComboBox"),
    window_query: str = "",
    clear_existing: bool = True,
    press_enter: bool = False,
) -> dict[str, Any]:
    """Finds an Edit/Document/ComboBox control, focuses it with human click, and types Arabic/English text naturally."""
    hit = await find_control(keywords, control_types=control_types, window_query=window_query)
    if not hit:
        return {"ok": False, "reason": "input_control_not_found"}

    from agent.human_input import human_hover_and_click_sync, human_select_and_type_sync, human_type_text_sync

    before_sig = await get_ui_state_signature(window_query)
    await asyncio.to_thread(human_hover_and_click_sync, int(hit["x"]), int(hit["y"]), clicks=1, duration=0.36)
    await asyncio.sleep(0.08)
    if clear_existing:
        await asyncio.to_thread(human_select_and_type_sync, text, press_enter=press_enter)
    else:
        await asyncio.to_thread(human_type_text_sync, text, press_enter=press_enter)
    await asyncio.sleep(0.15)
    ver = await verify_ui_state_changed(before_sig, window_query=window_query)
    return {
        "ok": True,
        "control": hit,
        "x": int(hit["x"]),
        "y": int(hit["y"]),
        "state_changed": ver["changed"],
        "reasons": ver.get("reasons", []),
    }


def click_at_sync(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    duration: float = 0.42,
    window_query: str = "",
    verify: bool = False,
) -> dict[str, Any]:
    """Routes a screen click through human_input Fitts Bezier glide + hover settle + realistic click."""
    from agent.human_input import human_hover_and_click_sync

    if window_query.strip():
        focus_window_sync(window_query)
        time.sleep(0.10)
    before_sig = get_ui_state_signature_sync(window_query) if verify else {}
    tx, ty = human_hover_and_click_sync(int(x), int(y), button=button, clicks=clicks, duration=duration)
    ver = verify_ui_state_changed_sync(before_sig, window_query=window_query) if verify else {"changed": True, "reasons": []}
    return {"ok": True, "x": tx, "y": ty, "button": button, "clicks": clicks, "state_changed": ver["changed"]}


async def click_at(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    duration: float = 0.42,
    window_query: str = "",
    verify: bool = False,
) -> dict[str, Any]:
    """Async human-paced click at screen coordinates (x, y)."""
    return await asyncio.to_thread(
        click_at_sync, x, y, button=button, clicks=clicks, duration=duration, window_query=window_query, verify=verify
    )


def double_click_at_sync(
    x: int, y: int, *, duration: float = 0.42, window_query: str = "", verify: bool = False
) -> dict[str, Any]:
    """Human-paced double click at screen coordinates (x, y)."""
    return click_at_sync(x, y, button="left", clicks=2, duration=duration, window_query=window_query, verify=verify)


async def double_click_at(
    x: int, y: int, *, duration: float = 0.42, window_query: str = "", verify: bool = False
) -> dict[str, Any]:
    """Async human-paced double click at screen coordinates (x, y)."""
    return await click_at(x, y, button="left", clicks=2, duration=duration, window_query=window_query, verify=verify)


def right_click_at_sync(
    x: int, y: int, *, duration: float = 0.42, window_query: str = "", verify: bool = False
) -> dict[str, Any]:
    """Human-paced right click at screen coordinates (x, y)."""
    return click_at_sync(x, y, button="right", clicks=1, duration=duration, window_query=window_query, verify=verify)


async def right_click_at(
    x: int, y: int, *, duration: float = 0.42, window_query: str = "", verify: bool = False
) -> dict[str, Any]:
    """Async human-paced right click at screen coordinates (x, y)."""
    return await click_at(x, y, button="right", clicks=1, duration=duration, window_query=window_query, verify=verify)


def type_text_sync(
    text: str,
    *,
    x: int | None = None,
    y: int | None = None,
    press_enter: bool = False,
    clear_existing: bool = False,
    window_query: str = "",
    duration: float = 0.38,
) -> dict[str, Any]:
    """Optionally focuses target window/point with human click, then types with natural keystroke cadence."""
    from agent.human_input import human_hover_and_click_sync, human_select_and_type_sync, human_type_text_sync

    if window_query.strip():
        focus_window_sync(window_query)
        time.sleep(0.10)
    if x is not None and y is not None:
        human_hover_and_click_sync(int(x), int(y), clicks=1, duration=duration)
        time.sleep(0.08)
    if clear_existing:
        human_select_and_type_sync(text, press_enter=press_enter)
    else:
        human_type_text_sync(text, press_enter=press_enter)
    return {"ok": True, "chars": len(str(text or "")), "x": x, "y": y}


async def type_text(
    text: str,
    *,
    x: int | None = None,
    y: int | None = None,
    press_enter: bool = False,
    clear_existing: bool = False,
    window_query: str = "",
    duration: float = 0.38,
) -> dict[str, Any]:
    """Async human-paced text typing through human_input."""
    return await asyncio.to_thread(
        type_text_sync,
        text,
        x=x,
        y=y,
        press_enter=press_enter,
        clear_existing=clear_existing,
        window_query=window_query,
        duration=duration,
    )


def scroll_sync(clicks: int = -4, *, x: int | None = None, y: int | None = None, window_query: str = "") -> dict[str, Any]:
    """Routes mouse wheel scrolling through human_input eased notched steps."""
    from agent.human_input import human_scroll_sync

    if window_query.strip():
        focus_window_sync(window_query)
        time.sleep(0.08)
    human_scroll_sync(int(clicks), x=x, y=y)
    return {"ok": True, "clicks": int(clicks), "x": x, "y": y}


async def scroll(clicks: int = -4, *, x: int | None = None, y: int | None = None, window_query: str = "") -> dict[str, Any]:
    """Async human-paced wheel scroll."""
    return await asyncio.to_thread(scroll_sync, clicks, x=x, y=y, window_query=window_query)


def drag_sync(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    button: str = "left",
    duration: float = 0.55,
    window_query: str = "",
) -> dict[str, Any]:
    """Routes drag gesture through human_input Bezier trajectory + hover settle."""
    from agent.human_input import human_drag_sync

    if window_query.strip():
        focus_window_sync(window_query)
        time.sleep(0.10)
    human_drag_sync(int(x1), int(y1), int(x2), int(y2), button=button, duration=duration)
    return {"ok": True, "from": (int(x1), int(y1)), "to": (int(x2), int(y2)), "button": button}


async def drag(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    button: str = "left",
    duration: float = 0.55,
    window_query: str = "",
) -> dict[str, Any]:
    """Async human-paced drag gesture."""
    return await asyncio.to_thread(drag_sync, x1, y1, x2, y2, button=button, duration=duration, window_query=window_query)


def focus_window_sync(query: str, *, maximize: bool = False) -> str | None:
    """Brings any matching visible Windows application window cleanly to the foreground (title, process, or UWP)."""
    if sys.platform != "win32" or not (query or "").strip():
        return None
    try:
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        q_norm = _norm_ui_text(query)
        terms = [q_norm]
        for k, vals in _WINDOW_ALIASES.items():
            kn = _norm_ui_text(k)
            if kn in q_norm or q_norm in kn:
                terms.extend(_norm_ui_text(v) for v in vals)

        wins = list_windows_detailed(limit=50, include_soony=False)
        matches: list[tuple[bool, int, int, str]] = []
        for w in wins:
            t_norm = _norm_ui_text(w["title"])
            p_norm = _norm_ui_text(w["process"])
            c_norm = _norm_ui_text(w["child_processes"])
            hay = f"{t_norm} {p_norm} {c_norm}"
            for term in terms:
                if term and term in hay:
                    proc_exact = 0 if (term == p_norm.replace(".exe", "") or term in c_norm) else 1
                    matches.append((bool(w["is_iconic"]), proc_exact, int(w["hwnd"]), str(w["title"])))
                    break

        if not matches:
            return None
        matches.sort(key=lambda item: (item[0], item[1]))
        is_iconic, _pe, hwnd, title = matches[0]

        try:
            user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:
            pass

        fg_hwnd = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

        attached_fg = False
        attached_tgt = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            if tgt_tid and tgt_tid != cur_tid:
                attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))

            if maximize:
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE first in case minimized
                user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
            else:
                user32.ShowWindow(hwnd, 9 if is_iconic else 5)  # SW_RESTORE / SW_SHOW

            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached_tgt:
                user32.AttachThreadInput(cur_tid, tgt_tid, False)
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)

        return title
    except Exception:
        return None


async def focus_window(query: str, *, maximize: bool = False) -> str | None:
    return await asyncio.to_thread(focus_window_sync, query, maximize=maximize)
