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
    """Resolves a package via winget (exact ID or search) and installs it cleanly."""
    if sys.platform != "win32":
        return {"ok": False, "text": "تثبيت البرامج عبر winget متاح على ويندوز فقط."}
    if not shutil.which("winget"):
        return {"ok": False, "text": "أداة winget غير موجودة على الجهاز."}

    target = (package_id_or_query or "").strip()
    if not target:
        return {"ok": False, "text": "حددي اسم البرنامج أو معرّف winget المطلوب تنزيله."}

    pkg_id = target
    pkg_name = target
    if "." not in target or " " in target:
        matches = await asyncio.to_thread(search_winget_packages, target, 5)
        if not matches:
            return {"ok": False, "text": f"ملقيتش حزمة جاهزة لـ «{target}» في winget."}
        pkg_id = matches[0]["id"]
        pkg_name = matches[0]["name"]

    if hub:
        hub.log("ai", "download", f"بدء تنزيل وتثبيت {pkg_name} ({pkg_id}) عبر winget...")

    cmd_args = [
        "winget",
        "install",
        "--id",
        pkg_id,
        "-e",
        "--accept-source-agreements",
        "--accept-package-agreements",
    ]
    if visible:
        subprocess.Popen(cmd_args, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), shell=False)
        return {
            "ok": True,
            "package_id": pkg_id,
            "text": f"فتحت نافذة التثبيت وبدأت تنزيل {pkg_name} ({pkg_id}) قدامك.",
        }

    res = await asyncio.to_thread(
        run_powershell_capture,
        f'winget install --id "{pkg_id}" -e --accept-source-agreements --accept-package-agreements',
        None,
        180,
    )
    if res.get("ok"):
        return {"ok": True, "package_id": pkg_id, "text": f"تم تنزيل وتثبيت {pkg_name} ({pkg_id}) بنجاح!"}
    return {
        "ok": False,
        "package_id": pkg_id,
        "text": f"تعذر إكمال تثبيت {pkg_name}: {res.get('output', '')[:260]}",
    }
