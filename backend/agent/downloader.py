"""File download (HTTP streaming) and Windows package installation (winget) helpers."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from logging_hub import EventHub
from powershell import run_powershell_capture

DANGEROUS_DOWNLOAD_EXTS = {".exe", ".msi", ".msix", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".reg"}

# 38+ popular Windows desktop apps mapped by Arabic & English aliases -> (winget_id, display_name, fallback_installer_url)
POPULAR_WINGET_APPS: dict[str, tuple[str, str, str]] = {
    # Browsers
    "chrome": ("Google.Chrome", "Google Chrome", "https://dl.google.com/chrome/install/ChromeStandaloneSetup64.exe"),
    "google chrome": ("Google.Chrome", "Google Chrome", "https://dl.google.com/chrome/install/ChromeStandaloneSetup64.exe"),
    "كروم": ("Google.Chrome", "Google Chrome", "https://dl.google.com/chrome/install/ChromeStandaloneSetup64.exe"),
    "جوجل كروم": ("Google.Chrome", "Google Chrome", "https://dl.google.com/chrome/install/ChromeStandaloneSetup64.exe"),
    "firefox": ("Mozilla.Firefox", "Mozilla Firefox", "https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US"),
    "mozilla firefox": ("Mozilla.Firefox", "Mozilla Firefox", "https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US"),
    "فايرفوكس": ("Mozilla.Firefox", "Mozilla Firefox", "https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US"),
    "brave": ("Brave.Brave", "Brave Browser", "https://laptop-updates.brave.com/latest/winx64"),
    "بريف": ("Brave.Brave", "Brave Browser", "https://laptop-updates.brave.com/latest/winx64"),
    "opera": ("Opera.Opera", "Opera Browser", ""),
    "اوبرا": ("Opera.Opera", "Opera Browser", ""),
    "opera gx": ("Opera.OperaGX", "Opera GX", ""),
    "edge": ("Microsoft.Edge", "Microsoft Edge", ""),
    "ايدج": ("Microsoft.Edge", "Microsoft Edge", ""),
    # Communication & Social
    "discord": ("Discord.Discord", "Discord", "https://discord.com/api/downloads/distributions/app/installers/latest?channel=stable&platform=win&arch=x64"),
    "ديسكورد": ("Discord.Discord", "Discord", "https://discord.com/api/downloads/distributions/app/installers/latest?channel=stable&platform=win&arch=x64"),
    "telegram": ("Telegram.TelegramDesktop", "Telegram Desktop", "https://telegram.org/dl/desktop/win64"),
    "تيليجرام": ("Telegram.TelegramDesktop", "Telegram Desktop", "https://telegram.org/dl/desktop/win64"),
    "تليجرام": ("Telegram.TelegramDesktop", "Telegram Desktop", "https://telegram.org/dl/desktop/win64"),
    "whatsapp": ("9NKSQGP7F2NH", "WhatsApp", ""),
    "واتساب": ("9NKSQGP7F2NH", "WhatsApp", ""),
    "واتس اب": ("9NKSQGP7F2NH", "WhatsApp", ""),
    "zoom": ("Zoom.Zoom", "Zoom Workplace", "https://zoom.us/client/latest/ZoomInstallerFull.msi?archType=x64"),
    "زووم": ("Zoom.Zoom", "Zoom Workplace", "https://zoom.us/client/latest/ZoomInstallerFull.msi?archType=x64"),
    "زوم": ("Zoom.Zoom", "Zoom Workplace", "https://zoom.us/client/latest/ZoomInstallerFull.msi?archType=x64"),
    "slack": ("SlackTechnologies.Slack", "Slack", ""),
    "سلاك": ("SlackTechnologies.Slack", "Slack", ""),
    "teams": ("Microsoft.Teams", "Microsoft Teams", ""),
    "تيمز": ("Microsoft.Teams", "Microsoft Teams", ""),
    # Media & Entertainment
    "spotify": ("Spotify.Spotify", "Spotify", "https://download.scdn.co/SpotifySetup.exe"),
    "سبوتيفاي": ("Spotify.Spotify", "Spotify", "https://download.scdn.co/SpotifySetup.exe"),
    "vlc": ("VideoLAN.VLC", "VLC Media Player", "https://get.videolan.org/vlc/last/win64/vlc-win64.exe"),
    "في ال سي": ("VideoLAN.VLC", "VLC Media Player", "https://get.videolan.org/vlc/last/win64/vlc-win64.exe"),
    "obs": ("OBSProject.OBSStudio", "OBS Studio", ""),
    "obs studio": ("OBSProject.OBSStudio", "OBS Studio", ""),
    "او بي اس": ("OBSProject.OBSStudio", "OBS Studio", ""),
    "capcut": ("ByteDance.CapCut", "CapCut", ""),
    "كاب كات": ("ByteDance.CapCut", "CapCut", ""),
    "audacity": ("Audacity.Audacity", "Audacity", ""),
    "handbrake": ("HandBrake.HandBrake", "HandBrake", ""),
    # Gaming
    "steam": ("Valve.Steam", "Steam", "https://cdn.akamai.steamstatic.com/client/installer/SteamSetup.exe"),
    "ستيم": ("Valve.Steam", "Steam", "https://cdn.akamai.steamstatic.com/client/installer/SteamSetup.exe"),
    "epic games": ("EpicGames.EpicGamesLauncher", "Epic Games Launcher", ""),
    "ايبك جيمز": ("EpicGames.EpicGamesLauncher", "Epic Games Launcher", ""),
    "ايبك": ("EpicGames.EpicGamesLauncher", "Epic Games Launcher", ""),
    # Developer Tools
    "vscode": ("Microsoft.VisualStudioCode", "Visual Studio Code", "https://code.visualstudio.com/sha/download?build=stable&os=win32-x64-user"),
    "vs code": ("Microsoft.VisualStudioCode", "Visual Studio Code", "https://code.visualstudio.com/sha/download?build=stable&os=win32-x64-user"),
    "visual studio code": ("Microsoft.VisualStudioCode", "Visual Studio Code", "https://code.visualstudio.com/sha/download?build=stable&os=win32-x64-user"),
    "في اس كود": ("Microsoft.VisualStudioCode", "Visual Studio Code", "https://code.visualstudio.com/sha/download?build=stable&os=win32-x64-user"),
    "فيجوال ستوديو كود": ("Microsoft.VisualStudioCode", "Visual Studio Code", "https://code.visualstudio.com/sha/download?build=stable&os=win32-x64-user"),
    "cursor": ("Anysphere.Cursor", "Cursor", ""),
    "كيرسر": ("Anysphere.Cursor", "Cursor", ""),
    "git": ("Git.Git", "Git", ""),
    "جيت": ("Git.Git", "Git", ""),
    "python": ("Python.Python.3.12", "Python 3.12", ""),
    "بايثون": ("Python.Python.3.12", "Python 3.12", ""),
    "nodejs": ("OpenJS.NodeJS.LTS", "Node.js LTS", ""),
    "node.js": ("OpenJS.NodeJS.LTS", "Node.js LTS", ""),
    "node": ("OpenJS.NodeJS.LTS", "Node.js LTS", ""),
    "نود": ("OpenJS.NodeJS.LTS", "Node.js LTS", ""),
    "postman": ("Postman.Postman", "Postman", ""),
    "بوستمان": ("Postman.Postman", "Postman", ""),
    "docker": ("Docker.DockerDesktop", "Docker Desktop", ""),
    "docker desktop": ("Docker.DockerDesktop", "Docker Desktop", ""),
    "دوكر": ("Docker.DockerDesktop", "Docker Desktop", ""),
    "notepad++": ("Notepad++.Notepad++", "Notepad++", ""),
    "نوتباد بلس": ("Notepad++.Notepad++", "Notepad++", ""),
    "github desktop": ("GitHub.GitHubDesktop", "GitHub Desktop", ""),
    # Design & Creative
    "figma": ("Figma.Figma", "Figma", ""),
    "فيجما": ("Figma.Figma", "Figma", ""),
    "canva": ("Canva.Canva", "Canva", ""),
    "كانفا": ("Canva.Canva", "Canva", ""),
    "blender": ("BlenderFoundation.Blender", "Blender", ""),
    "بلندر": ("BlenderFoundation.Blender", "Blender", ""),
    "gimp": ("GIMP.GIMP", "GIMP", ""),
    "جيمب": ("GIMP.GIMP", "GIMP", ""),
    "inkscape": ("Inkscape.Inkscape", "Inkscape", ""),
    "krita": ("KDE.Krita", "Krita", ""),
    # Productivity & Utilities
    "notion": ("Notion.Notion", "Notion", ""),
    "نوشن": ("Notion.Notion", "Notion", ""),
    "obsidian": ("Obsidian.Obsidian", "Obsidian", ""),
    "اوبسيديان": ("Obsidian.Obsidian", "Obsidian", ""),
    "libreoffice": ("TheDocumentFoundation.LibreOffice", "LibreOffice", ""),
    "ليبر اوفيس": ("TheDocumentFoundation.LibreOffice", "LibreOffice", ""),
    "7-zip": ("7zip.7zip", "7-Zip", "https://www.7-zip.org/a/7z2408-x64.exe"),
    "7zip": ("7zip.7zip", "7-Zip", "https://www.7-zip.org/a/7z2408-x64.exe"),
    "سفن زيب": ("7zip.7zip", "7-Zip", "https://www.7-zip.org/a/7z2408-x64.exe"),
    "winrar": ("RARLab.WinRAR", "WinRAR", "https://www.win-rar.com/fileadmin/winrar-versions/winrar/winrar-x64-701.exe"),
    "وينرار": ("RARLab.WinRAR", "WinRAR", "https://www.win-rar.com/fileadmin/winrar-versions/winrar/winrar-x64-701.exe"),
    "anydesk": ("AnyDesk.AnyDesk", "AnyDesk", "https://download.anydesk.com/AnyDesk.exe"),
    "اني ديسك": ("AnyDesk.AnyDesk", "AnyDesk", "https://download.anydesk.com/AnyDesk.exe"),
    "teamviewer": ("TeamViewer.TeamViewer", "TeamViewer", ""),
    "تيم فيور": ("TeamViewer.TeamViewer", "TeamViewer", ""),
    "qbittorrent": ("qBittorrent.qBittorrent", "qBittorrent", ""),
    "كيو بيت تورنت": ("qBittorrent.qBittorrent", "qBittorrent", ""),
    "idm": ("Tonec.InternetDownloadManager", "Internet Download Manager", ""),
    "powertoys": ("Microsoft.PowerToys", "Microsoft PowerToys", ""),
    "everything": ("voidtools.Everything", "Everything Search", ""),
    "cpu-z": ("CPUID.CPU-Z", "CPU-Z", ""),
    "hwinfo": ("REALiX.HWiNFO", "HWiNFO", ""),
    "google earth": ("Google.EarthPro", "Google Earth Pro", ""),
}


def _normalize_app_lookup(name: str) -> str:
    raw = (name or "").strip().lower()
    raw = (
        re.sub(r"[\u064B-\u065F\u0670]", "", raw)
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )
    raw = re.sub(r"^(?:ال|برنامج\s+|تطبيق\s+|اداه\s+|app\s+|program\s+|software\s+)+", "", raw).strip()
    return re.sub(r"\s+", " ", raw)


def resolve_popular_winget_app(query: str) -> tuple[str, str, str] | None:
    """Resolves an Arabic/English app name or alias to (winget_id, display_name, fallback_url)."""
    raw = (query or "").strip()
    if not raw:
        return None
    norm = _normalize_app_lookup(raw)
    if norm in POPULAR_WINGET_APPS:
        return POPULAR_WINGET_APPS[norm]
    low = raw.lower()
    if low in POPULAR_WINGET_APPS:
        return POPULAR_WINGET_APPS[low]
    # Also match if user wrote e.g. "الكروم" -> "كروم"
    if norm.startswith("ال") and norm[2:] in POPULAR_WINGET_APPS:
        return POPULAR_WINGET_APPS[norm[2:]]
    # Check direct winget ID match
    for entry in POPULAR_WINGET_APPS.values():
        if entry[0].lower() == low:
            return entry
    return None


def is_trusted_winget_package(package_or_query: str) -> bool:
    """Returns True when the target resolves to a curated trusted winget package or clean winget ID."""
    q = (package_or_query or "").strip()
    if not q:
        return False
    if resolve_popular_winget_app(q) is not None:
        return True
    # Safe winget ID shape like Publisher.PackageName (no shell metacharacters)
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{2,80}", q)) and "." in q


def _filename_from_response(url: str, headers: httpx.Headers, explicit_name: str | None = None) -> str:
    if explicit_name and explicit_name.strip():
        return Path(explicit_name.strip()).name
    cd = headers.get("content-disposition", "") or headers.get("Content-Disposition", "")
    m_star = re.search(r"filename\*=(?:utf-8''|UTF-8'')([^;\r\n]+)", cd)
    if m_star:
        return Path(urllib.parse.unquote(m_star.group(1).strip().strip('"'))).name
    m_plain = re.search(r'filename="?([^";\r\n]+)"?', cd)
    if m_plain:
        return Path(m_plain.group(1).strip()).name
    parsed = urllib.parse.urlparse(url)
    candidate = Path(urllib.parse.unquote(parsed.path)).name
    if candidate and "." in candidate:
        return candidate[:140]
    return "soony_download.bin"


def needs_download_confirmation(url: str, filename: str | None = None) -> bool:
    name = (filename or Path(urllib.parse.urlparse(url).path).name or "").lower()
    return any(name.endswith(ext) for ext in DANGEROUS_DOWNLOAD_EXTS)


async def download_file_from_url(
    url: str,
    dest_dir: Path | None = None,
    filename: str | None = None,
    hub: EventHub | None = None,
) -> dict[str, Any]:
    """Streams a remote HTTP/HTTPS file cleanly into Downloads (or dest_dir)."""
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return {"ok": False, "text": "الرابط لازم يبدأ بـ http:// أو https://"}

    target_dir = (dest_dir or (Path.home() / "Downloads")).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    if hub:
        hub.log("ai", "download", f"بدأت تنزيل الملف من: {clean_url[:90]}")

    try:
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            async with client.stream("GET", clean_url) as resp:
                resp.raise_for_status()
                fname = _filename_from_response(str(resp.url), resp.headers, explicit_name=filename)
                dest_path = target_dir / fname
                if dest_path.exists():
                    dest_path = target_dir / f"{dest_path.stem}_{int(asyncio.get_running_loop().time())}{dest_path.suffix}"

                total = 0
                with dest_path.open("wb") as fh:
                    async for chunk in resp.aiter_bytes(chunk_size=65536):
                        fh.write(chunk)
                        total += len(chunk)

        size_str = f"{round(total / (1024 * 1024), 2)} MB" if total >= 1024 * 1024 else f"{round(total / 1024, 1)} KB"
        if hub:
            hub.log("system", "download", f"تم تنزيل {dest_path.name} ({size_str}) في {target_dir}")
        return {
            "ok": True,
            "path": str(dest_path),
            "filename": dest_path.name,
            "bytes": total,
            "text": f"نزّلتلك {dest_path.name} ({size_str}) في {target_dir}.",
        }
    except Exception as exc:
        if hub:
            hub.log("warn", "download", f"تعذر تنزيل الملف: {exc}")
        return {"ok": False, "text": f"تعذر تنزيل الملف: {exc}"}


def search_winget_packages(query: str, limit: int = 6) -> list[dict[str, str]]:
    """Searches Windows winget repository cleanly using UTF-8 parsing."""
    if sys.platform != "win32":
        return []
    q = (query or "").strip()
    if not q or not shutil.which("winget"):
        return []
    q_safe = q.replace('"', "").replace("'", "")
    res = run_powershell_capture(
        f'winget search "{q_safe}" --accept-source-agreements | Out-String -Width 240',
        timeout=20,
    )
    out = res.get("stdout") or ""
    rows: list[dict[str, str]] = []
    started = False
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("---"):
            started = True
            continue
        if not started:
            continue
        # winget separates columns by 2+ spaces
        cols = [c.strip() for c in re.split(r"\s{2,}", s) if c.strip()]
        if len(cols) >= 2:
            rows.append(
                {
                    "name": cols[0],
                    "id": cols[1],
                    "version": cols[2] if len(cols) >= 3 else "",
                }
            )
            if len(rows) >= limit:
                break
    return rows


async def install_winget_package(
    package_id_or_query: str,
    *,
    hub: EventHub | None = None,
    visible: bool = False,
) -> dict[str, Any]:
    """Resolves a package via POPULAR_WINGET_APPS or winget search, installs silently, with direct-download fallback."""
    if sys.platform != "win32":
        return {"ok": False, "text": "تثبيت البرامج عبر winget متاح على ويندوز فقط."}

    target = (package_id_or_query or "").strip()
    if not target:
        return {"ok": False, "text": "حددي اسم البرنامج أو معرّف winget المطلوب تنزيله."}

    curated = resolve_popular_winget_app(target)
    pkg_id = target
    pkg_name = target
    fallback_url = ""

    if curated is not None:
        pkg_id, pkg_name, fallback_url = curated
    elif not shutil.which("winget"):
        return {"ok": False, "text": "أداة winget غير موجودة على الجهاز."}
    elif "." not in target or " " in target:
        matches = await asyncio.to_thread(search_winget_packages, target, 5)
        if not matches:
            return {"ok": False, "text": f"ملقيتش حزمة جاهزة لـ «{target}» في winget."}
        pkg_id = matches[0]["id"]
        pkg_name = matches[0]["name"]

    if not shutil.which("winget"):
        if fallback_url:
            dl_res = await download_file_from_url(fallback_url, hub=hub)
            if dl_res.get("ok"):
                return {
                    "ok": True,
                    "package_id": pkg_id,
                    "path": dl_res.get("path", ""),
                    "fallback_download": True,
                    "text": f"winget غير متاح حالياً فنزّلتلك ملف تثبيت {pkg_name} مباشرة في Downloads: {dl_res.get('path')}",
                }
        return {"ok": False, "text": "أداة winget غير موجودة على الجهاز."}

    if hub:
        hub.log("ai", "download", f"بدء تنزيل وتثبيت {pkg_name} ({pkg_id}) عبر winget...")

    cmd_args = [
        "winget",
        "install",
        "--id",
        pkg_id,
        "--exact",
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
    ]
    if visible:
        vis_args = [
            "winget",
            "install",
            "--id",
            pkg_id,
            "--exact",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]
        subprocess.Popen(vis_args, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), shell=False)
        return {
            "ok": True,
            "package_id": pkg_id,
            "text": f"فتحت نافذة التثبيت وبدأت تنزيل {pkg_name} ({pkg_id}) قدامك.",
        }

    res = await asyncio.to_thread(
        run_powershell_capture,
        f'winget install --id "{pkg_id}" --exact --silent --accept-package-agreements --accept-source-agreements',
        None,
        240,
    )
    out_str = str(res.get("output") or "")
    already_installed = any(
        tok in out_str.lower()
        for tok in ("already installed", "no available upgrade found", "no newer package versions")
    )
    if res.get("ok") or already_installed:
        msg = (
            f"تطبيق {pkg_name} ({pkg_id}) متثبت بالفعل وبأحدث نسخة على جهازك!"
            if already_installed
            else f"تم تنزيل وتثبيت {pkg_name} ({pkg_id}) بنجاح!"
        )
        return {"ok": True, "package_id": pkg_id, "text": msg}

    # Direct installer URL fallback to Downloads when winget fails
    if fallback_url:
        if hub:
            hub.log("warn", "download", f"تعذر winget لـ {pkg_name}، جاري تنزيل المثبت المباشر إلى Downloads...")
        dl_res = await download_file_from_url(fallback_url, hub=hub)
        if dl_res.get("ok"):
            return {
                "ok": True,
                "package_id": pkg_id,
                "path": dl_res.get("path", ""),
                "fallback_download": True,
                "text": (
                    f"تعذر التثبيت الصامت عبر winget، فنزّلتلك ملف التثبيت الرسمي لـ {pkg_name} في Downloads: "
                    f"{dl_res.get('path')}"
                ),
            }

    return {
        "ok": False,
        "package_id": pkg_id,
        "text": f"تعذر إكمال تثبيت {pkg_name}: {out_str[:260]}",
    }
