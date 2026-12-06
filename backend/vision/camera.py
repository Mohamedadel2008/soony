"""Real Windows webcam discovery and capture module (DirectShow via FFmpeg / PyAV).

Respects caller privacy/incognito checks and keeps zero temp files unless `save_path` is passed.
"""

from __future__ import annotations

import base64
import io
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image


@dataclass
class WebcamSnapshot:
    jpeg_bytes: bytes
    base64_jpeg: str
    width: int
    height: int
    device_name: str


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    if sys.platform == "win32":
        winget_pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.exists():
            for match in winget_pkgs.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"):
                if match.exists():
                    return str(match)
            for match in winget_pkgs.glob("**/ffmpeg.exe"):
                if match.exists():
                    return str(match)
    return None


def _is_virtual_camera(name: str) -> bool:
    low = name.lower()
    return any(tok in low for tok in ("virtual", "obs ", "snap", "droidcam", "manycam"))


def list_cameras() -> list[dict[str, str]]:
    """Returns discovered camera devices with physical hardware sorted first."""
    if sys.platform != "win32":
        return []
    devices: list[dict[str, str]] = []
    seen: set[str] = set()
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            res = subprocess.run(
                [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            text = (res.stderr or "") + "\n" + (res.stdout or "")
            for line in text.splitlines():
                m = re.search(r'"([^"]+)"\s+\(video\)', line)
                if m:
                    name = m.group(1).strip()
                    if name and name not in seen:
                        seen.add(name)
                        devices.append({"name": name, "virtual": "true" if _is_virtual_camera(name) else "false"})
        except Exception:
            pass

    if not devices:
        try:
            ps = (
                "Get-CimInstance Win32_PnPEntity | "
                "Where-Object { ($_.PNPClass -eq 'Camera' -or $_.PNPClass -eq 'Image') -and $_.Status -eq 'OK' } | "
                "Select-Object -ExpandProperty Name"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for ln in (res.stdout or "").splitlines():
                name = ln.strip()
                if name and name not in seen:
                    seen.add(name)
                    devices.append({"name": name, "virtual": "true" if _is_virtual_camera(name) else "false"})
        except Exception:
            pass

    devices.sort(key=lambda d: (d.get("virtual") == "true", d["name"].lower()))
    return devices


def get_camera_status() -> dict[str, Any]:
    """Quickly checks whether at least one usable camera exists on this machine."""
    devs = list_cameras()
    return {"has_camera": bool(devs), "count": len(devs), "devices": devs}


def _encode_webcam_jpeg(
    img: Image.Image, device_name: str, save_path: Path | None = None, max_width: int = 960, quality: int = 80
) -> WebcamSnapshot:
    rgb = img.convert("RGB")
    if max_width > 0 and rgb.width > max_width:
        ratio = max_width / float(rgb.width)
        rgb = rgb.resize((max_width, max(1, int(rgb.height * ratio))), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=False)
    jpeg_bytes = buf.getvalue()
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(jpeg_bytes)
    return WebcamSnapshot(
        jpeg_bytes=jpeg_bytes,
        base64_jpeg=base64.b64encode(jpeg_bytes).decode("ascii"),
        width=rgb.width,
        height=rgb.height,
        device_name=device_name,
    )


def capture_webcam_frame(
    device_name: str | None = None,
    save_path: Path | None = None,
    max_width: int = 960,
    quality: int = 80,
) -> WebcamSnapshot | None:
    """Captures a single JPEG snapshot from the active physical Windows webcam."""
    if sys.platform != "win32":
        return None
    target = (device_name or "").strip()
    if not target:
        cams = list_cameras()
        if not cams:
            return None
        target = cams[0]["name"]

    # 1. Fast DirectShow pipe capture via FFmpeg (zero temp files)
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            res = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "dshow",
                    "-i",
                    f"video={target}",
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "pipe:1",
                ],
                capture_output=True,
                timeout=7,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.stdout and len(res.stdout) > 512:
                img = Image.open(io.BytesIO(res.stdout))
                img.load()
                return _encode_webcam_jpeg(img, target, save_path=save_path, max_width=max_width, quality=quality)
        except Exception:
            pass

    # 2. Built-in PyAV fallback (bundled inside soony-backend.exe)
    try:
        import av

        container = av.open(f"video={target}", format="dshow", options={"video_size": "640x480"})
        try:
            for frame in container.decode(video=0):
                img = frame.to_image()
                return _encode_webcam_jpeg(img, target, save_path=save_path, max_width=max_width, quality=quality)
        finally:
            container.close()
    except Exception:
        return None
    return None
