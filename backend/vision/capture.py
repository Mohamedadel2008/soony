from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import logging
import sys
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageChops, ImageStat

try:
    from PIL import ImageGrab  # type: ignore[attr-defined]
except (ImportError, OSError):
    ImageGrab = None  # type: ignore[assignment]

try:
    import mss  # type: ignore[import-untyped]
except (ImportError, OSError):
    mss = None  # type: ignore[assignment]

_log = logging.getLogger("soony.vision.capture")

if sys.platform == "win32":
    _windll = getattr(ctypes, "windll", None)
    if _windll is not None:
        try:
            # Per-Monitor v2 DPI awareness keeps multi-monitor coords & mss captures exact under 125%/150% scaling
            try:
                _windll.user32.SetProcessDpiAwarenessContext(-4)
            except Exception:
                try:
                    _windll.shcore.SetProcessDpiAwareness(2)
                except Exception:
                    _windll.user32.SetProcessDPIAware()
        except Exception as exc:
            _log.debug("Windows DPI awareness init skipped: %s", exc)


@dataclass
class ScreenSnapshot:
    jpeg_bytes: bytes
    base64_jpeg: str
    width: int
    height: int
    monitor_index: int
    active_process: str = ""
    window_title: str = ""
    origin_x: int = 0
    origin_y: int = 0
    source_width: int = 0
    source_height: int = 0


def _get_cursor_pos() -> tuple[int, int] | None:
    if sys.platform != "win32":
        return None
    try:
        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        pt = POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None


def get_cursor_coords() -> tuple[int, int] | None:
    return _get_cursor_pos()


def _pick_active_monitor(monitors: list[dict[str, int]]) -> int:
    """Pick the monitor index (1..N in mss) containing the cursor, falling back to primary (1)."""
    if len(monitors) <= 2:
        return 1
    pos = _get_cursor_pos()
    if pos:
        cx, cy = pos
        for idx in range(1, len(monitors)):
            m = monitors[idx]
            if (
                m["left"] <= cx < m["left"] + m["width"]
                and m["top"] <= cy < m["top"] + m["height"]
            ):
                return idx
    return 1


def _encode_image_snapshot(
    img: Image.Image,
    monitor_index: int,
    active_process: str = "",
    window_title: str = "",
    max_width: int = 960,
    quality: int = 68,
    origin_x: int = 0,
    origin_y: int = 0,
) -> ScreenSnapshot:
    src_w, src_h = img.width, img.height
    if max_width > 0 and img.width > max_width:
        ratio = max_width / float(img.width)
        new_h = max(1, int(img.height * ratio))
        img = img.resize((max_width, new_h), Image.Resampling.BILINEAR)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    jpeg_bytes = buf.getvalue()
    return ScreenSnapshot(
        jpeg_bytes=jpeg_bytes,
        base64_jpeg=base64.b64encode(jpeg_bytes).decode("ascii"),
        width=img.width,
        height=img.height,
        monitor_index=monitor_index,
        active_process=active_process,
        window_title=window_title,
        origin_x=origin_x,
        origin_y=origin_y,
        source_width=src_w,
        source_height=src_h,
    )


_DXCAM_DISABLED = False


def _grab_box_with_fallback(region: dict[str, int]) -> Image.Image | None:
    """Tries Windows DXGI dxcam (when primary), mss.MSS, then PIL ImageGrab fallback."""
    global _DXCAM_DISABLED
    if not _DXCAM_DISABLED and sys.platform == "win32" and region.get("left", 0) >= 0 and region.get("top", 0) >= 0:
        try:
            global _DXCAM_CAM
            if "_DXCAM_CAM" not in globals():
                import dxcam

                _DXCAM_CAM = dxcam.create(output_color="RGB")
            cam = globals().get("_DXCAM_CAM")
            if cam is not None:
                bbox = (
                    region["left"],
                    region["top"],
                    region["left"] + region["width"],
                    region["top"] + region["height"],
                )
                arr = cam.grab(region=bbox)
                if arr is not None and getattr(arr, "size", 0) > 0:
                    return Image.fromarray(arr)
        except Exception:
            _DXCAM_DISABLED = True
    if mss is not None:
        try:
            with mss.MSS() as sct:
                raw = sct.grab(region)
                return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        except Exception as exc:
            _log.debug("mss capture failed: %s", exc)
    if ImageGrab is not None:
        try:
            bbox = (
                region["left"],
                region["top"],
                region["left"] + region["width"],
                region["top"] + region["height"],
            )
            try:
                return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
            except Exception:
                return ImageGrab.grab(bbox=bbox).convert("RGB")
        except Exception as exc:
            _log.debug("ImageGrab capture failed: %s", exc)
    return None


def _grab_window_printwindow(hwnd: int, width: int, height: int) -> Image.Image | None:
    """Captures a specific HWND directly via Win32 PrintWindow (handles partially occluded/DWM windows)."""
    if sys.platform != "win32" or not hwnd or width < 10 or height < 10:
        return None
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        class _BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        hwnd_dc = user32.GetWindowDC(hwnd)
        if not hwnd_dc:
            return None
        mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
        old_obj = gdi32.SelectObject(mem_dc, bmp)
        try:
            # PW_RENDERFULLCONTENT = 2 captures DirectComposition/WinUI/Chrome/Electron hardware surfaces
            ok = user32.PrintWindow(hwnd, mem_dc, 2)
            if not ok:
                ok = user32.PrintWindow(hwnd, mem_dc, 0)
            if not ok:
                return None

            bmi = _BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = width
            bmi.biHeight = -height  # top-down DIB
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0  # BI_RGB

            buf = ctypes.create_string_buffer(width * height * 4)
            lines = gdi32.GetDIBits(mem_dc, bmp, 0, height, buf, ctypes.byref(bmi), 0)
            if lines <= 0:
                return None
            return Image.frombuffer("RGB", (width, height), buf.raw, "raw", "BGRX", 0, 1)
        finally:
            gdi32.SelectObject(mem_dc, old_obj)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(hwnd, hwnd_dc)
    except Exception:
        return None


def list_visible_windows_info(limit: int = 20) -> list[dict[str, Any]]:
    """Enumerates top visible Windows applications with HWND, title, process name, and screen rect."""
    if sys.platform != "win32":
        return []
    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    try:
        from ctypes import wintypes
        import psutil

        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lp: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            ln = user32.GetWindowTextLengthW(hwnd)
            if ln <= 0:
                return True
            buf = ctypes.create_unicode_buffer(ln + 1)
            user32.GetWindowTextW(hwnd, buf, ln + 1)
            title = (buf.value or "").strip()
            if not title:
                return True
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w = int(rect.right - rect.left)
            h = int(rect.bottom - rect.top)
            if w < 20 or h < 20:
                return True
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc = ""
            if pid.value:
                try:
                    proc = psutil.Process(pid.value).name()
                except Exception:
                    proc = ""
            dedup_key = f"{proc.lower()}|{title}"
            if dedup_key in seen_titles:
                return True
            seen_titles.add(dedup_key)
            items.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "process": proc,
                    "pid": int(pid.value),
                    "minimized": bool(user32.IsIconic(hwnd)),
                    "rect": (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                }
            )
            return len(items) < limit

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return items[:limit]


def list_visible_windows(limit: int = 12) -> list[str]:
    """Returns concise titles of top visible Windows apps for screen context awareness."""
    if sys.platform != "win32":
        return []
    titles: list[str] = []
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lp):
            if user32.IsWindowVisible(hwnd):
                ln = user32.GetWindowTextLengthW(hwnd)
                if ln > 0:
                    buf = ctypes.create_unicode_buffer(ln + 1)
                    user32.GetWindowTextW(hwnd, buf, ln + 1)
                    t = buf.value.strip()
                    if t and t not in titles:
                        titles.append(t)
            return len(titles) < limit

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return titles[:limit]


def capture_active_screen(
    active_process: str = "",
    window_title: str = "",
    max_width: int = 1280,
    quality: int = 74,
) -> ScreenSnapshot | None:
    """Captures the active monitor (supports multi-monitor & high-DPI Windows) as crisp JPEG."""
    monitor: dict[str, int] | None = None
    mon_idx = 1
    if mss is not None:
        try:
            with mss.MSS() as sct:
                mon_idx = _pick_active_monitor(sct.monitors)
                monitor = dict(sct.monitors[mon_idx])
        except Exception as exc:
            _log.debug("mss monitor lookup failed: %s", exc)
            monitor = None

    img = _grab_box_with_fallback(monitor) if monitor else None
    if img is None:
        if ImageGrab is None:
            return None
        try:
            img = ImageGrab.grab().convert("RGB")
        except Exception as exc:
            _log.debug("ImageGrab fallback failed: %s", exc)
            return None
    return _encode_image_snapshot(
        img=img,
        monitor_index=mon_idx,
        active_process=active_process,
        window_title=window_title,
        max_width=max_width,
        quality=quality,
        origin_x=int(monitor.get("left", 0)) if monitor else 0,
        origin_y=int(monitor.get("top", 0)) if monitor else 0,
    )


def capture_window(
    window_query: str = "",
    *,
    hwnd: int = 0,
    max_width: int = 1280,
    quality: int = 80,
) -> ScreenSnapshot | None:
    """Captures a specific application window (by query or HWND) or the current foreground window."""
    if sys.platform != "win32":
        return capture_active_screen(max_width=max_width, quality=quality)

    from ctypes import wintypes

    user32 = ctypes.windll.user32
    target_hwnd = int(hwnd or 0)
    target_title = ""
    target_proc = ""

    if not target_hwnd and window_query.strip():
        q = window_query.strip().lower()
        for w_info in list_visible_windows_info(limit=40):
            if q in w_info["title"].lower() or q in w_info["process"].lower():
                target_hwnd = int(w_info["hwnd"])
                target_title = str(w_info["title"])
                target_proc = str(w_info["process"])
                break

    if not target_hwnd:
        target_hwnd = int(user32.GetForegroundWindow() or 0)
    if not target_hwnd:
        return capture_active_screen(max_width=max_width, quality=quality)

    if not target_title:
        ln = user32.GetWindowTextLengthW(target_hwnd)
        if ln > 0:
            buf = ctypes.create_unicode_buffer(ln + 1)
            user32.GetWindowTextW(target_hwnd, buf, ln + 1)
            target_title = (buf.value or "").strip()

    rect = wintypes.RECT()
    if not user32.GetWindowRect(target_hwnd, ctypes.byref(rect)):
        return capture_active_screen(max_width=max_width, quality=quality)

    w = max(40, int(rect.right - rect.left))
    h = max(40, int(rect.bottom - rect.top))
    region = {"left": int(rect.left), "top": int(rect.top), "width": w, "height": h}

    img = _grab_box_with_fallback(region)
    if img is None:
        img = _grab_window_printwindow(target_hwnd, w, h)
    if img is None:
        return None
    return _encode_image_snapshot(
        img=img,
        monitor_index=0,
        active_process=target_proc,
        window_title=target_title,
        max_width=max_width,
        quality=quality,
        origin_x=int(rect.left),
        origin_y=int(rect.top),
    )


def capture_region(
    left: int,
    top: int,
    width: int,
    height: int,
    active_process: str = "",
    window_title: str = "",
    quality: int = 82,
    zoom: float = 1.0,
) -> ScreenSnapshot | None:
    """Captures an arbitrary screen region (for Crop & Hover Word lookup) with optional zoom."""
    region = {
        "left": int(left),
        "top": int(top),
        "width": max(40, int(width)),
        "height": max(40, int(height)),
    }
    img = _grab_box_with_fallback(region)
    if img is None:
        return None
    clamped_zoom = max(1.0, min(3.0, float(zoom)))
    if clamped_zoom > 1.05:
        img = img.resize(
            (int(round(img.width * clamped_zoom)), int(round(img.height * clamped_zoom))),
            Image.Resampling.LANCZOS,
        )
    return _encode_image_snapshot(
        img=img,
        monitor_index=0,
        active_process=active_process,
        window_title=window_title,
        max_width=0,
        quality=quality,
        origin_x=int(left),
        origin_y=int(top),
    )


def capture_cursor_focus(
    box_w: int = 560,
    box_h: int = 280,
    active_process: str = "",
    window_title: str = "",
    scale_factor: float = 1.0,
) -> ScreenSnapshot | None:
    """Captures a focused box centered on the current mouse cursor for 'this/here' & hover lookup."""
    pos = _get_cursor_pos()
    if not pos:
        return capture_active_screen(active_process=active_process, window_title=window_title)
    cx, cy = pos
    scale = max(0.65, min(2.2, float(scale_factor)))
    w = int(round(box_w * scale))
    h = int(round(box_h * scale))
    if mss is not None:
        try:
            with mss.MSS() as sct:
                mon_idx = _pick_active_monitor(sct.monitors)
                m = sct.monitors[mon_idx]
                left = max(m["left"], min(m["left"] + m["width"] - w, cx - w // 2))
                top = max(m["top"], min(m["top"] + m["height"] - h, cy - h // 2))
        except Exception as exc:
            _log.debug("mss cursor focus bounds lookup failed: %s", exc)
            left, top = max(0, cx - w // 2), max(0, cy - h // 2)
    else:
        left, top = max(0, cx - w // 2), max(0, cy - h // 2)
    return capture_region(
        left=left,
        top=top,
        width=w,
        height=h,
        active_process=active_process,
        window_title=window_title,
    )


def capture_swept_region(
    points: list[tuple[int, int]],
    active_process: str = "",
    window_title: str = "",
    pad: int = 56,
    scale_factor: float = 1.0,
) -> ScreenSnapshot | None:
    """Captures bounding rectangle around a cursor sweep trajectory with padding."""
    if not points:
        return capture_cursor_focus(
            active_process=active_process,
            window_title=window_title,
            scale_factor=scale_factor,
        )
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    scale = max(0.65, min(2.2, float(scale_factor)))
    eff_pad = int(round(pad * scale))
    left = min(xs) - eff_pad
    top = min(ys) - eff_pad
    right = max(xs) + eff_pad
    bottom = max(ys) + eff_pad
    w = max(180, right - left)
    h = max(120, bottom - top)
    if mss is not None:
        try:
            with mss.MSS() as sct:
                mon_idx = _pick_active_monitor(sct.monitors)
                m = sct.monitors[mon_idx]
                left = max(m["left"], min(m["left"] + m["width"] - w, left))
                top = max(m["top"], min(m["top"] + m["height"] - h, top))
                w = min(w, m["width"])
                h = min(h, m["height"])
        except Exception as exc:
            _log.debug("mss swept region bounds lookup failed: %s", exc)
            left = max(0, left)
            top = max(0, top)
    else:
        left = max(0, left)
        top = max(0, top)
    return capture_region(
        left=left,
        top=top,
        width=w,
        height=h,
        active_process=active_process,
        window_title=window_title,
    )


def _to_pil_image(source: ScreenSnapshot | bytes | Image.Image | None) -> Image.Image | None:
    if source is None:
        return None
    if isinstance(source, Image.Image):
        return source.convert("RGB")
    if isinstance(source, ScreenSnapshot):
        raw = source.jpeg_bytes
    elif isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
    else:
        return None
    if not raw:
        return None
    try:
        return Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        return None


def compute_snapshot_signature(source: ScreenSnapshot | bytes | Image.Image | None) -> str:
    """Computes a stable perceptual 64-byte thumbnail digest for fast UI-state verification."""
    img = _to_pil_image(source)
    if img is None:
        return ""
    small = img.convert("L").resize((32, 18), Image.Resampling.BILINEAR)
    # Quantize slightly so sub-pixel JPEG noise doesn't cause false positives
    quant = bytes(b // 8 for b in small.tobytes())
    return hashlib.sha1(quant).hexdigest()


def compare_snapshots(
    before: ScreenSnapshot | bytes | Image.Image | None,
    after: ScreenSnapshot | bytes | Image.Image | None,
    *,
    min_changed_pct: float = 0.25,
    min_mean_diff: float = 0.65,
) -> dict[str, Any]:
    """Compares before/after screenshots objectively to verify whether a UI action produced visual change."""
    img_a = _to_pil_image(before)
    img_b = _to_pil_image(after)
    if img_a is None or img_b is None:
        return {"changed": False, "mean_diff": 0.0, "changed_pct": 0.0, "diff_bbox": None, "reason": "missing_image"}

    if img_a.size != img_b.size:
        img_b = img_b.resize(img_a.size, Image.Resampling.BILINEAR)

    diff = ImageChops.difference(img_a, img_b)
    gray_diff = diff.convert("L")
    mean_diff = float(ImageStat.Stat(gray_diff).mean[0])

    # Downsample slightly for quick changed-pixel percentage calculation without numpy overhead
    probe = gray_diff.resize((min(320, gray_diff.width), min(180, gray_diff.height)), Image.Resampling.BILINEAR)
    raw_px = probe.tobytes()
    changed_count = sum(1 for v in raw_px if v > 12)
    changed_pct = (100.0 * changed_count) / float(max(1, len(raw_px)))

    # Mask subtle compression artifacts (< 14) before locating the visual change bounding box
    masked = gray_diff.point(lambda p: 255 if p > 14 else 0)
    bbox = masked.getbbox()

    changed = (changed_pct >= min_changed_pct) or (mean_diff >= min_mean_diff)
    return {
        "changed": bool(changed),
        "mean_diff": round(mean_diff, 3),
        "changed_pct": round(changed_pct, 3),
        "diff_bbox": bbox,
        "sig_before": compute_snapshot_signature(img_a),
        "sig_after": compute_snapshot_signature(img_b),
    }
