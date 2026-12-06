from __future__ import annotations

import ctypes
import logging
import sys
from dataclasses import dataclass

import psutil

from config import SoonySettings

_log = logging.getLogger("soony.vision.privacy")


@dataclass
class PrivacyCheckResult:
    allowed: bool
    reason: str
    active_process: str = ""
    window_title: str = ""


def get_active_window_info() -> tuple[str, str]:
    """Returns (process_name, window_title) of the current foreground window on Windows."""
    if sys.platform != "win32":
        return "", ""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return "", ""
    try:
        user32 = windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "", ""

        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value

        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        if pid.value:
            try:
                proc_name = psutil.Process(pid.value).name()
            except Exception as exc:
                _log.debug("Could not resolve process name for pid %s: %s", pid.value, exc)
                proc_name = ""
        return proc_name, title
    except Exception as exc:
        _log.debug("Failed to read active window info: %s", exc)
        return "", ""


def check_screen_privacy(
    settings: SoonySettings,
    force_screen: bool = False,
    process_name: str | None = None,
    window_title: str | None = None,
) -> PrivacyCheckResult:
    """Evaluates whether screen capture is allowed under Incognito & Privacy Blacklist rules."""
    if settings.incognito:
        return PrivacyCheckResult(
            allowed=False,
            reason="الوضع الخفي مفعّل — تم منع تصوير الشاشة وحفظ البيانات.",
        )

    if not settings.screen_awareness and not force_screen:
        return PrivacyCheckResult(
            allowed=False,
            reason="إدراك الشاشة متوقف من الإعدادات.",
        )

    if process_name is None or window_title is None:
        detected_proc, detected_title = get_active_window_info()
        process_name = detected_proc if process_name is None else process_name
        window_title = detected_title if window_title is None else window_title

    haystack = f"{process_name} {window_title}".lower()
    for rule in settings.privacy_blacklist:
        token = rule.strip().lower()
        if token and token in haystack:
            return PrivacyCheckResult(
                allowed=False,
                reason=f"حماية الخصوصية: تم حجب تصوير الشاشة لوجود نافذة حساسة ({rule}).",
                active_process=process_name,
                window_title=window_title,
            )

    return PrivacyCheckResult(
        allowed=True,
        reason="ok",
        active_process=process_name,
        window_title=window_title,
    )
