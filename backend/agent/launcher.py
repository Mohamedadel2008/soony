"""Universal Windows app, game, UWP, folder, file, and URI launcher."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

from powershell import run_powershell_capture

_AR_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670]")

def _norm(text: str) -> str:
    clean = _AR_DIACRITICS.sub("", text.strip().lower())
    return (
        clean.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )


_FOLDER_ALIASES: dict[str, Path] = {
    "downloads": Path.home() / "Downloads",
    "التحميلات": Path.home() / "Downloads",
    "التنزيلات": Path.home() / "Downloads",
    "داونلود": Path.home() / "Downloads",
    "الداونلود": Path.home() / "Downloads",
    "desktop": Path.home() / "Desktop",
    "سطح المكتب": Path.home() / "Desktop",
    "ديسك توب": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "المستندات": Path.home() / "Documents",
    "دوكومنتس": Path.home() / "Documents",
    "pictures": Path.home() / "Pictures",
    "الصور": Path.home() / "Pictures",
    "videos": Path.home() / "Videos",
    "الفيديوهات": Path.home() / "Videos",
    "music": Path.home() / "Music",
    "الموسيقى": Path.home() / "Music",
}

_BUILTIN_APPS_AND_URIS: dict[str, dict[str, str]] = {
    "calculator": {"name": "Calculator", "target": "calc.exe", "kind": "exe"},
    "calc": {"name": "Calculator", "target": "calc.exe", "kind": "exe"},
    "الحاسبة": {"name": "Calculator", "target": "calc.exe", "kind": "exe"},
    "الآلة الحاسبة": {"name": "Calculator", "target": "calc.exe", "kind": "exe"},
    "الاله الحاسبه": {"name": "Calculator", "target": "calc.exe", "kind": "exe"},
    "paint": {"name": "Paint", "target": "mspaint.exe", "kind": "exe"},
    "الرسام": {"name": "Paint", "target": "mspaint.exe", "kind": "exe"},
    "taskmgr": {"name": "Task Manager", "target": "taskmgr.exe", "kind": "exe"},
    "ادارة المهام": {"name": "Task Manager", "target": "taskmgr.exe", "kind": "exe"},
    "تاسك مانجر": {"name": "Task Manager", "target": "taskmgr.exe", "kind": "exe"},
    "settings": {"name": "Windows Settings", "target": "ms-settings:", "kind": "uri"},
    "الاعدادات": {"name": "Windows Settings", "target": "ms-settings:", "kind": "uri"},
    "الستينجز": {"name": "Windows Settings", "target": "ms-settings:", "kind": "uri"},
    "camera": {"name": "Windows Camera", "target": "microsoft.windows.camera:", "kind": "uri"},
    "تطبيق الكاميرا": {"name": "Windows Camera", "target": "microsoft.windows.camera:", "kind": "uri"},
    "store": {"name": "Microsoft Store", "target": "ms-windows-store:", "kind": "uri"},
    "المتجر": {"name": "Microsoft Store", "target": "ms-windows-store:", "kind": "uri"},
    "control": {"name": "Control Panel", "target": "control.exe", "kind": "exe"},
    "لوحة التحكم": {"name": "Control Panel", "target": "control.exe", "kind": "exe"},
    "snip": {"name": "Snipping Tool", "target": "ms-screenclip:", "kind": "uri"},
    "القص": {"name": "Snipping Tool", "target": "ms-screenclip:", "kind": "uri"},
    "notepad": {"name": "Notepad", "target": "notepad.exe", "kind": "exe"},
    "المفكرة": {"name": "Notepad", "target": "notepad.exe", "kind": "exe"},
    "نوتباد": {"name": "Notepad", "target": "notepad.exe", "kind": "exe"},
    "cmd": {"name": "Command Prompt", "target": "cmd.exe", "kind": "exe"},
    "explorer": {"name": "File Explorer", "target": "explorer.exe", "kind": "exe"},
    "مستكشف الملفات": {"name": "File Explorer", "target": "explorer.exe", "kind": "exe"},
    "powershell": {"name": "PowerShell", "target": "powershell.exe", "kind": "exe"},
    "باورشيل": {"name": "PowerShell", "target": "powershell.exe", "kind": "exe"},
    "devmgmt": {"name": "Device Manager", "target": "devmgmt.msc", "kind": "uri"},
    "ادارة الاجهزة": {"name": "Device Manager", "target": "devmgmt.msc", "kind": "uri"},
    "services": {"name": "Windows Services", "target": "services.msc", "kind": "uri"},
    "الخدمات": {"name": "Windows Services", "target": "services.msc", "kind": "uri"},
    "regedit": {"name": "Registry Editor", "target": "regedit.exe", "kind": "exe"},
    "diskmgmt": {"name": "Disk Management", "target": "diskmgmt.msc", "kind": "uri"},
    "ادارة الاقراص": {"name": "Disk Management", "target": "diskmgmt.msc", "kind": "uri"},
    "network settings": {"name": "Network Settings", "target": "ms-settings:network", "kind": "uri"},
    "اعدادات الشبكة": {"name": "Network Settings", "target": "ms-settings:network", "kind": "uri"},
    "sound settings": {"name": "Sound Settings", "target": "ms-settings:sound", "kind": "uri"},
    "اعدادات الصوت": {"name": "Sound Settings", "target": "ms-settings:sound", "kind": "uri"},
    "windows update": {"name": "Windows Update", "target": "ms-settings:windowsupdate", "kind": "uri"},
    "تحديثات ويندوز": {"name": "Windows Update", "target": "ms-settings:windowsupdate", "kind": "uri"},
    "display settings": {"name": "Display Settings", "target": "ms-settings:display", "kind": "uri"},
    "اعدادات الشاشة": {"name": "Display Settings", "target": "ms-settings:display", "kind": "uri"},
}

_AR_APP_SYNONYMS: tuple[tuple[str, str], ...] = (
    ("واتساب", "whatsapp"),
    ("واتس اب", "whatsapp"),
    ("واتس", "whatsapp"),
    ("تليجرام", "telegram"),
    ("تيليجرام", "telegram"),
    ("ديسكورد", "discord"),
    ("سبوتيفاي", "spotify"),
    ("ستيم", "steam"),
    ("فوتوشوب", "photoshop"),
    ("الفتوشوب", "photoshop"),
    ("اليستريتور", "illustrator"),
    ("انديزاين", "indesign"),
    ("ان ديزاين", "indesign"),
    ("بريمير", "premiere"),
    ("ادوبي اكس دي", "adobe xd"),
    ("في اس كود", "visual studio code"),
    ("فيس كود", "visual studio code"),
    ("كود", "visual studio code"),
    ("كورسور", "cursor"),
    ("كيرسور", "cursor"),
    ("انتجراف", "antigravity"),
    ("انتجرافيتي", "antigravity"),
    ("انتيجرافيتي", "antigravity"),
    ("اندرويد ستوديو", "android studio"),
    ("انتلي جي", "intellij idea"),
    ("بوستجريس", "postgresql"),
    ("نود", "nodejs"),
    ("زوم", "zoom"),
    ("تيمز", "teams"),
    ("اوبس", "obs"),
    ("او بي اس", "obs studio"),
    ("كاب كات", "capcut"),
    ("كابكت", "capcut"),
    ("في ال سي", "vlc"),
    ("تورنت", "torrent"),
    ("اكسل", "excel"),
    ("اكسيل", "excel"),
    ("إكسيل", "excel"),
    ("وورد", "word"),
    ("ورد", "word"),
    ("باوربوينت", "powerpoint"),
    ("بوربوينت", "powerpoint"),
    ("فيزيو", "visio"),
    ("باورشيل", "powershell"),
    ("باور شيل", "powershell"),
    ("بور شيل", "powershell"),
    ("كروم", "chrome"),
    ("ايدج", "edge"),
    ("فايرفوكس", "firefox"),
    ("بريف", "brave"),
    ("ون نوت", "onenote"),
    ("كلود", "claude"),
    ("كوبيلوت", "copilot"),
    ("بيربليكسيتي", "perplexity"),
    ("ديب سيك", "deepseek"),
    ("كوين", "qwen chat"),
    ("اني ديسك", "anydesk"),
    ("تيك تيك", "ticktick"),
    ("وينرار", "winrar"),
    ("وين رار", "winrar"),
    ("ريفو", "revo uninstaller"),
    ("اوقات الصلاه", "awqat salaat"),
    ("مواقيت الصلاه", "awqat salaat"),
    ("بلوستاكس", "bluestacks"),
    ("بلور", "blur"),
    ("بيس", "pes 2021"),
    ("صلاح الدين", "stronghold crusader"),
    ("سترونج هولد", "stronghold crusader"),
    ("روبلوكس", "roblox"),
    ("يوبيسوفت", "ubisoft game launcher"),
    ("الرسام", "paint"),
    ("الحاسبه", "calculator"),
)

_WEB_SHORTCUTS: dict[str, str] = {
    "يوتيوب": "https://www.youtube.com",
    "youtube": "https://www.youtube.com",
    "جوجل": "https://www.google.com",
    "google": "https://www.google.com",
    "فيسبوك": "https://www.facebook.com",
    "facebook": "https://www.facebook.com",
    "انستجرام": "https://www.instagram.com",
    "instagram": "https://www.instagram.com",
    "تويتر": "https://x.com",
    "جيميل": "https://mail.google.com",
    "gmail": "https://mail.google.com",
    "جيت هاب": "https://github.com",
    "github": "https://github.com",
    "شات جي بي تي": "https://chatgpt.com",
    "chatgpt": "https://chatgpt.com",
    "نتفليكس": "https://www.netflix.com",
    "netflix": "https://www.netflix.com",
}

_APPS_CACHE: tuple[float, list[dict[str, str]]] = (0.0, [])


def discover_installed_apps(force_refresh: bool = False) -> list[dict[str, str]]:
    """Discovers Start Menu shortcuts, UWP/Store apps, Registry App Paths, and built-in tools."""
    global _APPS_CACHE
    now = time.monotonic()
    if not force_refresh and _APPS_CACHE[1] and (now - _APPS_CACHE[0]) < 90.0:
        return list(_APPS_CACHE[1])

    items: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(name: str, target: str, kind: str) -> None:
        clean_n = name.strip()
        if not clean_n or not target.strip():
            return
        low = clean_n.lower()
        if low in seen:
            return
        seen.add(low)
        items.append({"name": clean_n, "target": target.strip(), "kind": kind})

    # 1. Start Menu .lnk / .url shortcuts (very fast, no PowerShell needed)
    if sys.platform == "win32":
        start_dirs = [
            Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for sd_root in start_dirs:
            if not sd_root.exists():
                continue
            try:
                for lnk in sd_root.rglob("*"):
                    if lnk.suffix.lower() in {".lnk", ".url"} and lnk.is_file():
                        stem = lnk.stem
                        if any(skip in stem.lower() for skip in ("uninstall", "إلغاء التثبيت", "readme", "help")):
                            continue
                        _add(stem, str(lnk), "shortcut")
            except Exception:
                continue

        # 2. Get-StartApps (catches Microsoft Store apps like WhatsApp, Telegram, Photos & custom drives)
        ps_res = run_powershell_capture(
            "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress",
            timeout=8,
        )
        if ps_res.get("ok") and ps_res.get("stdout"):
            try:
                parsed = json.loads(ps_res["stdout"])
                if isinstance(parsed, dict):
                    parsed = [parsed]
                if isinstance(parsed, list):
                    for row in parsed:
                        if not isinstance(row, dict):
                            continue
                        n = str(row.get("Name") or "").strip()
                        aid = str(row.get("AppID") or "").strip()
                        if not n or not aid or any(skip in n.lower() for skip in ("uninstall", "إلغاء التثبيت")):
                            continue
                        if Path(aid).exists() or aid.lower().endswith((".exe", ".url")):
                            _add(n, aid, "exe")
                        else:
                            _add(n, aid, "uwp")
            except Exception:
                pass

        # 3. Registry App Paths
        try:
            import winreg

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as rk:
                        idx = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(rk, idx)
                                idx += 1
                                with winreg.OpenKey(rk, sub) as sk:
                                    val, _ = winreg.QueryValueEx(sk, "")
                                    exe_p = str(val or "").strip().strip('"')
                                    if exe_p and os.path.exists(exe_p):
                                        _add(Path(sub).stem, exe_p, "exe")
                            except OSError:
                                break
                except OSError:
                    continue
        except Exception:
            pass

    # 4b. Catalog apps from app_catalog (E:\app for work, E:\games, Registry Uninstall, PATH tools, UWP)
    if sys.platform == "win32":
        try:
            from agent.app_catalog import scan_pc_apps

            for entry in scan_pc_apps(include_uwp=True, force=force_refresh):
                t = str(entry.get("exe_path") or "").strip()
                k = str(entry.get("launch_kind") or "exe")
                if t and k in {"exe", "uwp", "shortcut", "cli"}:
                    _add(str(entry.get("name") or ""), t, k)
                    for alias in entry.get("aliases") or []:
                        if alias and len(str(alias)) >= 3 and re.search(r"[a-zA-Z0-9]", str(alias)):
                            items.append({"name": str(alias), "target": t, "kind": k})
        except Exception:
            pass

    _APPS_CACHE = (now, items)
    return list(items)


def _extract_open_target(raw_query: str) -> str:
    q = raw_query.strip()
    cleaned = re.sub(
        r"^(?:لو سمحتي?|يا سوني|سوني|ممكن|تقدري?|تعرفي?|افتحي?لي?|شغلي?لي?|افتحي?|افتح|شغل|شغلي|روح|روحي|اعرض|اعرضي|برنامج|تطبيق|ملف|مجلد|فولدر|لعبة|موقع)\s+",
        "",
        q,
        flags=re.I,
    ).strip()
    cleaned = re.sub(
        r"^(?:لي|لينا|على|في|قدامي|برنامج|تطبيق|ملف|مجلد|فولدر|موقع)\s+",
        "",
        cleaned,
        flags=re.I,
    ).strip()
    cleaned = re.sub(r"\s+(?:قدامي|دلوقتي|على الجهاز|عادي)$", "", cleaned, flags=re.I).strip()
    return cleaned or q


def _launch_target(target: str, kind: str) -> None:
    if sys.platform != "win32":
        if kind == "url":
            webbrowser.open(target)
        return
    if kind == "uwp":
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"], shell=False)
        return
    if kind == "folder":
        subprocess.Popen(["explorer.exe", os.path.normpath(target)], shell=False)
        return
    if kind in {"shortcut", "file", "uri"}:
        os.startfile(target)  # type: ignore[attr-defined]
        return
    if kind == "exe":
        if os.path.exists(target):
            os.startfile(target)  # type: ignore[attr-defined]
        else:
            resolved = shutil.which(target) or target
            subprocess.Popen([resolved], shell=False)
        return
    if kind == "url":
        webbrowser.open(target)


def _find_matching_file(query: str, search_roots: list[Path]) -> Path | None:
    q_low = _norm(query)
    if not q_low or len(q_low) < 2:
        return None
    skip_dirs = {"windows", "$recycle.bin", "system volume information", "node_modules", ".git", ".venv", "__pycache__", "appdata"}
    scanned = 0
    best_match: tuple[int, Path] | None = None
    for root in search_roots:
        if not root.exists() or not root.is_dir():
            continue
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d.lower() not in skip_dirs]
                dp = Path(dirpath)
                for name in list(dirnames) + list(filenames):
                    scanned += 1
                    if scanned > 4000:
                        return best_match[1] if best_match else None
                    item = dp / name
                    name_n = _norm(name)
                    if q_low == name_n or q_low == _norm(item.stem):
                        return item
                    if q_low in name_n:
                        score = 100 - abs(len(name_n) - len(q_low))
                        if best_match is None or score > best_match[0]:
                            best_match = (score, item)
        except Exception:
            continue
    return best_match[1] if best_match else None


def open_anything_on_device(query: str, extra_roots: list[str] | None = None) -> dict[str, Any]:
    """Resolves and opens any Windows app, UWP/Store app, shortcut, folder, file, drive, or web URL."""
    target_q = _extract_open_target(query)
    norm_q = _norm(target_q)
    raw_norm = _norm(query)

    # 1. Explicit filesystem path or drive letter (e.g., C:\Projects\App or E:\)
    p_cand = Path(target_q.strip('"')).expanduser()
    if (":\\" in target_q or target_q.startswith(("/", "\\"))) and p_cand.exists():
        kind = "folder" if p_cand.is_dir() else "file"
        _launch_target(str(p_cand), kind)
        return {"ok": True, "kind": kind, "target": str(p_cand), "text": f"فتحتلك {p_cand} قدامك."}

    drive_m = re.search(r"(?:قرص|بارتشن|drive)\s*([c-z])\b|^([c-z]):?$", norm_q, re.I)
    if drive_m:
        letter = (drive_m.group(1) or drive_m.group(2)).upper()
        drive_p = Path(f"{letter}:\\")
        if drive_p.exists():
            _launch_target(str(drive_p), "folder")
            return {"ok": True, "kind": "folder", "target": str(drive_p), "text": f"فتحتلك بارتشن {letter}:\\ قدامك."}

    # 2. Known user folders (Downloads, Desktop, Documents, Pictures, Outputs, Project)
    for key, fpath in _FOLDER_ALIASES.items():
        if _norm(key) == norm_q or (_norm(key) in raw_norm and any(w in raw_norm for w in ("مجلد", "فولدر", "folder", "افتح", "شوف"))):
            if fpath.exists():
                _launch_target(str(fpath), "folder")
                return {"ok": True, "kind": "folder", "target": str(fpath), "text": f"فتحتلك مجلد {fpath.name} قدامك."}

    # 3. Built-in Windows apps & URIs
    for key, spec in _BUILTIN_APPS_AND_URIS.items():
        if _norm(key) == norm_q:
            _launch_target(spec["target"], spec["kind"])
            return {"ok": True, "kind": spec["kind"], "target": spec["target"], "text": f"فتحتلك {spec['name']} قدامك."}

    # 4. Expand Arabic-to-English app synonyms + app_catalog aliases
    search_terms = [norm_q]
    for ar, en in _AR_APP_SYNONYMS:
        if _norm(ar) in norm_q or _norm(ar) in raw_norm:
            search_terms.append(en)
    try:
        from agent.app_catalog import APP_INTEGRATION_RECIPES

        for _rid, _rec in APP_INTEGRATION_RECIPES.items():
            for _al in [_rec["name"], *(_rec.get("aliases") or [])]:
                _na = _norm(str(_al))
                if len(_na) >= 3 and (_na == norm_q or _na in raw_norm):
                    search_terms.append(_norm(_rec["name"]))
                    break
    except Exception:
        pass
    search_terms = list(dict.fromkeys([t for t in search_terms if t]))

    # 5. Match against discovered installed Windows apps / shortcuts / Store apps
    apps = discover_installed_apps()
    scored: list[tuple[int, dict[str, str]]] = []
    for app_item in apps:
        aname = _norm(app_item["name"])
        for term in search_terms:
            if not term or len(term) < 2:
                continue
            if aname == term:
                scored.append((1000, app_item))
            elif aname.startswith(term):
                scored.append((700 - len(aname), app_item))
            elif term in aname:
                scored.append((450 - len(aname), app_item))
    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        chosen = scored[0][1]
        _launch_target(chosen["target"], chosen["kind"])
        return {
            "ok": True,
            "kind": chosen["kind"],
            "name": chosen["name"],
            "target": chosen["target"],
            "text": f"فتحتلك {chosen['name']} قدامك دلوقتي.",
        }

    # 6. Check common executable on PATH directly
    for term in search_terms:
        exe = shutil.which(term) or shutil.which(f"{term}.exe")
        if exe:
            _launch_target(exe, "exe")
            return {"ok": True, "kind": "exe", "target": exe, "text": f"فتحتلك {term} قدامك."}

    # 7. Check user files (Desktop, Downloads, Documents, allowed_directories)
    roots: list[Path] = [Path(r).expanduser() for r in (extra_roots or []) if str(r).strip()]
    for d in (Path.home() / "Desktop", Path.home() / "Downloads", Path.home() / "Documents"):
        if d not in roots:
            roots.append(d)
    matched_file = _find_matching_file(target_q, roots)
    if matched_file is not None:
        kind = "folder" if matched_file.is_dir() else "file"
        _launch_target(str(matched_file), kind)
        return {"ok": True, "kind": kind, "target": str(matched_file), "text": f"فتحتلك {matched_file.name} قدامك."}

    # 8. Web shortcut or domain URL fallback
    for wk, wurl in _WEB_SHORTCUTS.items():
        if _norm(wk) in norm_q or _norm(wk) in raw_norm:
            _launch_target(wurl, "url")
            return {"ok": True, "kind": "url", "target": wurl, "text": f"فتحتلك {wk} في المتصفح قدامك."}

    if re.search(r"[a-z0-9-]+\.(com|org|net|io|dev|ai|eg|edu)\b", target_q, re.I):
        url = target_q if target_q.startswith(("http://", "https://")) else f"https://{target_q}"
        _launch_target(url, "url")
        return {"ok": True, "kind": "url", "target": url, "text": f"فتحتلك {url} في المتصفح."}

    return {
        "ok": False,
        "kind": "not_found",
        "target": target_q,
        "text": f"ملقيتش «{target_q}» متثبت على الجهاز حالياً. لو تحب أنزلهولك وأثبته قوليلي «نزلي {target_q}».",
    }
