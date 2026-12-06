from __future__ import annotations

import os
import subprocess
import webbrowser
from typing import Any

from config import SettingsManager
from logging_hub import EventHub
from storage.db import SoonyDB


SAFE_APP_LAUNCHERS: dict[str, list[str]] = {
    "winword.exe": [r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE"],
    "excel.exe": [r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE"],
    "powerpnt.exe": [r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE"],
    "chrome.exe": [r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "msedge.exe": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
    "code": ["code"],
    "notepad.exe": ["notepad.exe"],
    "calc.exe": ["calc.exe"],
}


def activate_routine(
    routine_id: str,
    db: SoonyDB,
    settings_mgr: SettingsManager,
    hub: EventHub,
) -> dict[str, Any]:
    routine = db.get_routine(routine_id)
    if not routine:
        return {"ok": False, "error": "الوضع غير موجود"}

    launched: list[str] = []
    for app_name in routine.get("apps", []):
        key = app_name.strip().lower()
        candidates = SAFE_APP_LAUNCHERS.get(key, [])
        started = False
        for c in candidates:
            if os.path.isabs(c) and not os.path.exists(c):
                continue
            try:
                subprocess.Popen(
                    [c],
                    shell=False,
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                launched.append(app_name)
                started = True
                break
            except Exception:
                continue
        if not started and key.endswith(".exe"):
            try:
                os.startfile(app_name)  # type: ignore[attr-defined]
                launched.append(app_name)
            except Exception:
                pass

    for url in routine.get("urls", []):
        if url.startswith(("http://", "https://")):
            try:
                webbrowser.open(url)
                launched.append(url)
            except Exception:
                pass

    patch: dict[str, Any] = {"gaming_mode": bool(routine.get("gaming_mode", False))}
    if routine.get("theme"):
        patch["theme"] = routine["theme"]
    updated_settings = settings_mgr.update(patch)
    updated_routine = db.mark_routine_used(routine_id)

    hub.log("system", "routines", f"تم تفعيل وضع «{routine['name']}» ({len(launched)} عناصر)")
    hub.broadcast("settings", settings_mgr.masked_public_view())

    open_tasks = [t for t in db.list_tasks() if t.get("status") != "done"]
    pending_rems = [r for r in db.list_reminders() if r.get("status") == "pending"]
    briefing = {
        "routine_id": routine_id,
        "routine_name": routine["name"],
        "theme": updated_settings.theme,
        "gaming_mode": updated_settings.gaming_mode,
        "launched": launched,
        "system_hint": routine.get("system_hint", ""),
        "open_tasks": [{"id": t["id"], "title": t["title"], "priority": t["priority"]} for t in open_tasks[:3]],
        "open_tasks_count": len(open_tasks),
        "pending_reminders_count": len(pending_rems),
    }
    hub.broadcast("mode_briefing", briefing)
    return {
        "ok": True,
        "routine": updated_routine,
        "launched": launched,
        "briefing": briefing,
        "settings": updated_settings.model_dump(),
    }
