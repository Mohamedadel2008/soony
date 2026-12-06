"""Human-like Fitts's Law Bezier cursor trajectories, overshoot micro-correction, smooth dragging, eased scrolling, and natural typing."""

from __future__ import annotations

import math
import os
import random
import re
import sys
import time
from typing import Iterable

if sys.platform == "win32":
    try:
        import ctypes

        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _is_headless_test_env() -> bool:
    return bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SOONY_HEADLESS_TEST"))


def _virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Returns (left, top, width, height) covering all monitors on the Windows virtual desktop."""
    try:
        if sys.platform == "win32":
            import ctypes

            user32 = ctypes.windll.user32
            vx = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
            vy = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
            vw = int(user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
            vh = int(user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
            if vw >= 640 and vh >= 480:
                return vx, vy, vw, vh
        sw, sh = _screen_bounds()
        return 0, 0, sw, sh
    except Exception:
        return 0, 0, 1920, 1080


def _screen_bounds() -> tuple[int, int]:
    try:
        if sys.platform == "win32":
            import ctypes

            user32 = ctypes.windll.user32
            w = int(user32.GetSystemMetrics(0) or 1920)
            h = int(user32.GetSystemMetrics(1) or 1080)
            return max(640, w), max(480, h)
        import pyautogui

        sw, sh = pyautogui.size()
        return int(sw), int(sh)
    except Exception:
        return 1920, 1080


def _get_cursor_pos() -> tuple[int, int]:
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            pt = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        import pyautogui

        p = pyautogui.position()
        return int(p.x), int(p.y)
    except Exception:
        return 640, 360


def _set_cursor_pos(x: int, y: int) -> None:
    if sys.platform == "win32":
        import ctypes

        # Use SendInput absolute virtual-desktop move first (compatible with games/Paint/UI), fallback SetCursorPos
        try:
            vx, vy, vw, vh = _virtual_screen_bounds()
            nx = max(0, min(65535, int(round(((x - vx) * 65535.0) / max(1, vw - 1)))))
            ny = max(0, min(65535, int(round(((y - vy) * 65535.0) / max(1, vh - 1)))))

            class _MOUSEINPUT(ctypes.Structure):
                _fields_ = [
                    ("dx", ctypes.c_long),
                    ("dy", ctypes.c_long),
                    ("mouseData", ctypes.c_ulong),
                    ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
                ]

            class _INPUT_UNION(ctypes.Union):
                _fields_ = [("mi", _MOUSEINPUT), ("pad", ctypes.c_byte * 28)]

            class _INPUT(ctypes.Structure):
                _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

            extra = ctypes.c_ulong(0)
            # MOUSEEVENTF_MOVE (0x0001) | MOUSEEVENTF_ABSOLUTE (0x8000) | MOUSEEVENTF_VIRTUALDESK (0x4000)
            inp = _INPUT(0, _INPUT_UNION(mi=_MOUSEINPUT(nx, ny, 0, 0x0001 | 0x8000 | 0x4000, 0, ctypes.pointer(extra))))
            ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        except Exception:
            pass
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
    else:
        import pyautogui

        pyautogui.moveTo(int(x), int(y), _pause=False)


def _clamp_point(x: float, y: float) -> tuple[int, int]:
    vx, vy, vw, vh = _virtual_screen_bounds()
    # Keep a small margin from outer screen corners so OS corner hotkeys/failsafes never misfire
    min_x, max_x = vx + 4, vx + vw - 5
    min_y, max_y = vy + 4, vy + vh - 5
    return max(min_x, min(max_x, int(round(x)))), max(min_y, min(max_y, int(round(y))))


def _mouse_button_action(x: int, y: int, *, button: str = "left", down: bool = True) -> None:
    btn = "right" if button == "right" else ("middle" if button == "middle" else "left")
    if sys.platform == "win32":
        import ctypes

        class _MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class _INPUT_UNION(ctypes.Union):
            _fields_ = [("mi", _MOUSEINPUT), ("pad", ctypes.c_byte * 28)]

        class _INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

        down_map = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}
        up_map = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
        flag = down_map[btn] if down else up_map[btn]
        try:
            _set_cursor_pos(x, y)
            extra = ctypes.c_ulong(0)
            inp = _INPUT(0, _INPUT_UNION(mi=_MOUSEINPUT(0, 0, 0, flag, 0, ctypes.pointer(extra))))
            if ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)) > 0:
                return
        except Exception:
            pass
    try:
        import pyautogui

        pyautogui.FAILSAFE = False
        if down:
            pyautogui.mouseDown(x=x, y=y, button=btn, _pause=False)
        else:
            pyautogui.mouseUp(x=x, y=y, button=btn, _pause=False)
    except Exception:
        pass


def _fitts_duration_seconds(dist_px: float, target_width: float = 36.0) -> float:
    """Computes realistic Fitts's Law movement duration (ID = log2(D/W + 1))."""
    if dist_px < 4.0:
        return 0.12
    idx_difficulty = math.log2(max(1.0, dist_px) / max(12.0, target_width) + 1.0)
    return max(0.14, min(1.05, 0.11 + 0.115 * idx_difficulty))


def bezier_mouse_path(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    steps: int = 28,
    seed: int | None = None,
) -> list[tuple[int, int]]:
    """Generates natural human-curved cubic Bezier waypoints with Fitts-style deceleration & subtle hand tremor."""
    rng = random.Random(seed) if seed is not None else random
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 2.0 or steps <= 1:
        return [(int(round(x1)), int(round(y1)))]

    # Orthogonal gentle arc bow proportional to distance
    nx = -dy / dist
    ny = dx / dist
    bow = min(68.0, max(6.0, dist * rng.uniform(0.08, 0.22))) * (1.0 if rng.random() > 0.5 else -1.0)

    c1x = x0 + dx * rng.uniform(0.24, 0.38) + nx * bow * rng.uniform(0.6, 1.1)
    c1y = y0 + dy * rng.uniform(0.24, 0.38) + ny * bow * rng.uniform(0.6, 1.1)
    c2x = x0 + dx * rng.uniform(0.66, 0.82) + nx * bow * rng.uniform(0.2, 0.6)
    c2y = y0 + dy * rng.uniform(0.66, 0.82) + ny * bow * rng.uniform(0.2, 0.6)

    pts: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        u = i / float(steps)
        # Smooth ease-in-out S-curve with subtle early impulse and gentle terminal deceleration
        t = u * u * (3.0 - 2.0 * u)
        omt = 1.0 - t
        px = (omt**3) * x0 + 3 * (omt**2) * t * c1x + 3 * omt * (t**2) * c2x + (t**3) * x1
        py = (omt**3) * y0 + 3 * (omt**2) * t * c1y + 3 * omt * (t**2) * c2y + (t**3) * y1
        if 2 < i < steps - 2 and dist > 40:
            tremor = 0.85 * math.sin(u * math.pi)
            px += rng.uniform(-tremor, tremor)
            py += rng.uniform(-tremor, tremor)
        pts.append((int(round(px)), int(round(py))))
    pts[-1] = (int(round(x1)), int(round(y1)))
    return pts


def human_bezier_trajectory(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    steps: int = 28,
    overshoot: bool = True,
    seed: int | None = None,
) -> list[tuple[int, int]]:
    """Builds a Fitts's Law Bezier trajectory with optional slight natural overshoot and micro-correction."""
    rng = random.Random(seed) if seed is not None else random
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if not overshoot or dist < 90.0 or steps < 10:
        return bezier_mouse_path(x0, y0, x1, y1, steps=steps, seed=seed)

    ux = dx / dist
    uy = dy / dist
    nx = -uy
    ny = ux
    over_len = min(13.0, max(3.5, dist * rng.uniform(0.015, 0.032)))
    lat_drift = rng.uniform(-3.0, 3.0)
    ox = x1 + ux * over_len + nx * lat_drift
    oy = y1 + uy * over_len + ny * lat_drift

    corr_steps = max(4, min(7, steps // 5))
    main_steps = max(8, steps - corr_steps)
    primary = bezier_mouse_path(x0, y0, ox, oy, steps=main_steps, seed=seed)
    correction = bezier_mouse_path(ox, oy, x1, y1, steps=corr_steps, seed=None if seed is None else seed + 1)
    combined = primary + correction
    combined[-1] = (int(round(x1)), int(round(y1)))
    return combined


def human_move_mouse_sync(
    x: int,
    y: int,
    *,
    duration: float | None = None,
    overshoot: bool = True,
    target_width: float = 36.0,
) -> tuple[int, int]:
    """Moves Windows cursor visibly along a Fitts's Law Bezier arc with natural overshoot and micro-correction."""
    tx, ty = _clamp_point(x, y)
    x0, y0 = _get_cursor_pos()
    dist = math.hypot(tx - x0, ty - y0)
    if dist < 2.5:
        _set_cursor_pos(tx, ty)
        return tx, ty

    dur = (
        max(0.12, min(1.3, float(duration)))
        if duration is not None and duration > 0
        else _fitts_duration_seconds(dist, target_width=target_width)
    )
    steps = max(14, min(52, int(dur * 65)))
    path = human_bezier_trajectory(x0, y0, tx, ty, steps=steps, overshoot=overshoot)

    n = len(path)
    weights = [1.0 + 0.65 * (i / float(max(1, n - 1))) ** 2 for i in range(n)]
    w_sum = sum(weights) or float(n)
    for idx, (px, py) in enumerate(path):
        cx, cy = _clamp_point(px, py)
        _set_cursor_pos(cx, cy)
        time.sleep(dur * (weights[idx] / w_sum))
    return tx, ty


def human_hover_sync(x: int, y: int, *, pause_sec: float = 0.25, duration: float | None = 0.40) -> tuple[int, int]:
    """Moves smoothly onto target UI control and hovers briefly like a human reading/aiming."""
    tx, ty = human_move_mouse_sync(x, y, duration=duration)
    if pause_sec > 0:
        time.sleep(max(0.05, min(2.0, float(pause_sec))))
    return tx, ty


def human_hover_and_click_sync(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    duration: float | None = 0.42,
    settle_range: tuple[float, float] = (0.06, 0.14),
) -> tuple[int, int]:
    """Glides along a Fitts Bezier curve, performs a natural pre-click hover settle (60-140ms), and clicks."""
    tx, ty = human_move_mouse_sync(x, y, duration=duration, overshoot=True)
    if clicks <= 0:
        return tx, ty
    s_lo, s_hi = min(settle_range), max(settle_range)
    time.sleep(random.uniform(max(0.02, s_lo), max(0.04, s_hi)))
    for c in range(max(1, int(clicks))):
        _mouse_button_action(tx, ty, button=button, down=True)
        time.sleep(random.uniform(0.032, 0.062))
        _mouse_button_action(tx, ty, button=button, down=False)
        if c < clicks - 1:
            time.sleep(random.uniform(0.065, 0.115))
    return tx, ty


def human_click_sync(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    duration: float = 0.42,
) -> tuple[int, int]:
    """Glides cursor organically to target, settles briefly, and performs a human-paced click or double-click."""
    return human_hover_and_click_sync(x, y, button=button, clicks=clicks, duration=duration)


def human_drag_sync(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    button: str = "left",
    duration: float = 0.55,
) -> None:
    """Moves smoothly to start point, hovers briefly, presses down, drags via SendInput Bezier interpolation, and releases cleanly."""
    sx, sy = human_move_mouse_sync(x1, y1, duration=0.32, overshoot=False)
    ex, ey = _clamp_point(x2, y2)
    time.sleep(random.uniform(0.06, 0.11))
    _mouse_button_action(sx, sy, button=button, down=True)
    try:
        steps = max(18, min(56, int(max(0.2, duration) * 64)))
        path = bezier_mouse_path(sx, sy, ex, ey, steps=steps)
        total_dur = max(0.18, min(2.0, float(duration)))
        n = len(path)
        weights = [1.0 + 0.5 * abs(0.5 - i / float(max(1, n - 1))) for i in range(n)]
        w_sum = sum(weights) or float(n)
        for idx, (px, py) in enumerate(path):
            cx, cy = _clamp_point(px, py)
            _set_cursor_pos(cx, cy)
            time.sleep(total_dur * (weights[idx] / w_sum))
        time.sleep(0.05)
    finally:
        _mouse_button_action(ex, ey, button=button, down=False)


def _resample_polyline(
    points: Iterable[tuple[float, float]],
    *,
    min_step_px: float = 5.0,
    jitter: float = 0.35,
    close: bool = False,
) -> list[tuple[int, int]]:
    """Densifies a polyline into smooth micro-waypoints so canvas strokes never jump or look robotic."""
    raw = [(float(px), float(py)) for px, py in points]
    if not raw:
        return []
    if close and len(raw) >= 2 and math.hypot(raw[0][0] - raw[-1][0], raw[0][1] - raw[-1][1]) > 1.0:
        raw.append(raw[0])
    if len(raw) == 1:
        return [_clamp_point(raw[0][0], raw[0][1])]

    dense: list[tuple[int, int]] = [_clamp_point(raw[0][0], raw[0][1])]
    for i in range(len(raw) - 1):
        x0, y0 = raw[i]
        x1, y1 = raw[i + 1]
        seg_len = math.hypot(x1 - x0, y1 - y0)
        sub_steps = max(1, int(math.ceil(seg_len / max(2.5, min_step_px))))
        for s in range(1, sub_steps + 1):
            t = s / float(sub_steps)
            px = x0 + (x1 - x0) * t
            py = y0 + (y1 - y0) * t
            if jitter > 0 and 1 < s < sub_steps and seg_len > 14:
                px += random.uniform(-jitter, jitter)
                py += random.uniform(-jitter, jitter)
            pt = _clamp_point(px, py)
            if pt != dense[-1]:
                dense.append(pt)
    return dense


def human_stroke_path_sync(
    points: list[tuple[float, float]],
    *,
    button: str = "left",
    duration: float = 0.85,
    jitter: float = 0.3,
    close: bool = False,
) -> bool:
    """Draws a continuous smooth brushstroke through a sequence of screen coordinates."""
    dense = _resample_polyline(points, min_step_px=4.5, jitter=jitter, close=close)
    if len(dense) < 2:
        return False

    sx, sy = human_move_mouse_sync(dense[0][0], dense[0][1], duration=0.28, overshoot=False)
    time.sleep(0.06)
    _mouse_button_action(sx, sy, button=button, down=True)
    try:
        total_dur = max(0.22, min(4.5, float(duration)))
        dt = total_dur / float(max(1, len(dense) - 1))
        for px, py in dense[1:]:
            _set_cursor_pos(px, py)
            time.sleep(dt)
        time.sleep(0.055)
    finally:
        ex, ey = dense[-1]
        _mouse_button_action(ex, ey, button=button, down=False)
    return True


def human_draw_curve_sync(
    p0: tuple[int, int],
    c1: tuple[int, int],
    c2: tuple[int, int],
    p1: tuple[int, int],
    *,
    steps: int = 36,
    duration: float = 0.85,
    button: str = "left",
) -> bool:
    """Draws a smooth cubic Bezier curve between p0 and p1 using control points c1, c2."""
    n = max(12, min(90, int(steps)))
    pts: list[tuple[float, float]] = []
    for i in range(n + 1):
        t = i / float(n)
        omt = 1.0 - t
        px = (omt**3) * p0[0] + 3 * (omt**2) * t * c1[0] + 3 * omt * (t**2) * c2[0] + (t**3) * p1[0]
        py = (omt**3) * p0[1] + 3 * (omt**2) * t * c1[1] + 3 * omt * (t**2) * c2[1] + (t**3) * p1[1]
        pts.append((px, py))
    return human_stroke_path_sync(pts, button=button, duration=duration, jitter=0.2)


def human_draw_ellipse_sync(
    cx: int,
    cy: int,
    rx: int,
    ry: int,
    *,
    steps: int = 44,
    duration: float = 1.0,
    button: str = "left",
    start_angle: float = 0.0,
) -> bool:
    """Draws a smooth hand-guided circle or ellipse on any canvas app."""
    n = max(18, min(96, int(steps)))
    pts: list[tuple[float, float]] = []
    for i in range(n + 1):
        ang = start_angle + (2.0 * math.pi * i) / float(n)
        pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
    return human_stroke_path_sync(pts, button=button, duration=duration, jitter=0.25, close=True)


def human_draw_circle_sync(
    cx: int,
    cy: int,
    radius: int,
    *,
    steps: int = 44,
    duration: float = 1.0,
    button: str = "left",
    start_angle: float = 0.0,
) -> bool:
    """Draws a smooth hand-guided circle centered at (cx, cy)."""
    r = max(4, int(radius))
    return human_draw_ellipse_sync(cx, cy, r, r, steps=steps, duration=duration, button=button, start_angle=start_angle)


def human_draw_rect_sync(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    duration: float = 0.85,
    button: str = "left",
) -> bool:
    """Draws a rectangle smoothly around (x1, y1) -> (x2, y2)."""
    verts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    return human_draw_polygon_sync(verts, closed=True, duration=duration, button=button)


def human_draw_polygon_sync(
    vertices: list[tuple[int, int]],
    *,
    closed: bool = True,
    duration: float = 0.95,
    button: str = "left",
) -> bool:
    """Draws a crisp human-paced polygon or multi-segment shape on screen."""
    if len(vertices) < 2:
        return False
    pts = [(float(vx), float(vy)) for vx, vy in vertices]
    return human_stroke_path_sync(pts, button=button, duration=duration, jitter=0.2, close=closed)


def _send_wheel_step_win32(notches: int) -> bool:
    if sys.platform != "win32" or notches == 0:
        return False
    try:
        import ctypes

        class _MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class _INPUT_UNION(ctypes.Union):
            _fields_ = [("mi", _MOUSEINPUT), ("pad", ctypes.c_byte * 28)]

        class _INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

        wheel_delta = ctypes.c_ulong(int(notches * 120) & 0xFFFFFFFF)
        extra = ctypes.c_ulong(0)
        # MOUSEEVENTF_WHEEL = 0x0800
        inp = _INPUT(0, _INPUT_UNION(mi=_MOUSEINPUT(0, 0, wheel_delta, 0x0800, 0, ctypes.pointer(extra))))
        return ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)) > 0
    except Exception:
        return False


def human_scroll_sync(clicks: int = -4, x: int | None = None, y: int | None = None) -> None:
    """Optionally glides cursor into target area with hover settle, then scrolls with eased notched wheel steps."""
    if x is not None and y is not None:
        human_move_mouse_sync(int(x), int(y), duration=0.28)
        time.sleep(random.uniform(0.05, 0.09))

    total = int(clicks)
    if total == 0:
        return
    step_sign = 1 if total > 0 else -1
    ticks = abs(total)

    # Split scroll into eased 1-2 notch bursts (faster mid-scroll, slower start/stop like a physical wheel flick)
    bursts: list[int] = []
    remaining = ticks
    while remaining > 0:
        step = 2 if remaining >= 5 else 1
        bursts.append(step * step_sign)
        remaining -= step

    n = len(bursts)
    for idx, delta in enumerate(bursts):
        sent = _send_wheel_step_win32(delta)
        if not sent:
            try:
                import pyautogui

                pyautogui.FAILSAFE = False
                pyautogui.scroll(delta)
            except Exception:
                break
        u = idx / float(max(1, n - 1))
        ease_pause = 0.024 + 0.042 * (abs(u - 0.5) * 2.0)
        time.sleep(random.uniform(ease_pause * 0.85, ease_pause * 1.25))


def _send_unicode_char_win32(ch: str) -> None:
    import ctypes

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 28)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

    extra = ctypes.c_ulong(0)
    code = ord(ch)
    if ch == "\n":
        vk_enter = 0x0D
        arr = (_INPUT * 2)(
            _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(vk_enter, 0, 0, 0, ctypes.pointer(extra)))),
            _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(vk_enter, 0, 0x0002, 0, ctypes.pointer(extra)))),
        )
        ctypes.windll.user32.SendInput(2, arr, ctypes.sizeof(_INPUT))
        return
    if ch == "\t":
        vk_tab = 0x09
        arr = (_INPUT * 2)(
            _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(vk_tab, 0, 0, 0, ctypes.pointer(extra)))),
            _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(vk_tab, 0, 0x0002, 0, ctypes.pointer(extra)))),
        )
        ctypes.windll.user32.SendInput(2, arr, ctypes.sizeof(_INPUT))
        return

    arr = (_INPUT * 2)(
        _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(0, code, 0x0004, 0, ctypes.pointer(extra)))),
        _INPUT(1, _INPUT_UNION(ki=_KEYBDINPUT(0, code, 0x0004 | 0x0002, 0, ctypes.pointer(extra)))),
    )
    ctypes.windll.user32.SendInput(2, arr, ctypes.sizeof(_INPUT))


def human_type_text_sync(
    text: str,
    *,
    press_enter: bool = False,
    char_delay_range: tuple[float, float] = (0.015, 0.040),
    visible_typing: bool = True,
) -> None:
    """Types Arabic & English text with natural human rhythm and safe no-GUI test behavior."""
    clean = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not clean:
        return

    d_lo, d_hi = min(char_delay_range), max(char_delay_range)
    if _is_headless_test_env() and not visible_typing:
        return

    if sys.platform == "win32" and len(clean) <= 220 and all(ord(c) <= 0xFFFF for c in clean):
        next_think = random.randint(18, 28)
        for idx, ch in enumerate(clean, start=1):
            try:
                _send_unicode_char_win32(ch)
            except Exception:
                break
            if _is_headless_test_env() and not visible_typing:
                continue
            if ch in {"\n", ".", "!", "?", "؟"}:
                time.sleep(random.uniform(max(0.04, d_hi * 1.4), max(0.085, d_hi * 2.1)))
            elif ch in {" ", ",", "،", "؛"}:
                time.sleep(random.uniform(max(0.025, d_hi), max(0.058, d_hi * 1.6)))
            elif idx == next_think:
                time.sleep(random.uniform(0.055, 0.115))
                next_think = idx + random.randint(18, 28)
            else:
                time.sleep(random.uniform(d_lo, d_hi))
        if press_enter:
            time.sleep(random.uniform(0.04, 0.075))
            try:
                _send_unicode_char_win32("\n")
            except Exception:
                pass
        return

    try:
        import pyautogui
        import pyperclip

        pyautogui.FAILSAFE = False
        old_clip = ""
        try:
            old_clip = pyperclip.paste()
        except Exception:
            pass
        try:
            pyperclip.copy(clean)
            time.sleep(0.06)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.08)
            if press_enter:
                pyautogui.press("enter")
        finally:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass
    except Exception:
        # Never crash under headless/no-GUI environments
        pass


def human_type_sync(
    text: str,
    *,
    press_enter: bool = False,
    char_delay_range: tuple[float, float] = (0.015, 0.040),
    visible_typing: bool = True,
) -> None:
    """Backward-compatible alias for human_type_text_sync."""
    human_type_text_sync(
        text,
        press_enter=press_enter,
        char_delay_range=char_delay_range,
        visible_typing=visible_typing,
    )


_VK_ALIASES: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "win": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


def human_press_keys_sync(keys: list[str] | str, *, hold_sec: float = 0.045) -> bool:
    """Presses a single key or modifier chord (e.g. ['ctrl', 's']) with realistic human stagger."""
    if isinstance(keys, str):
        parsed = [k.strip().lower() for k in re.split(r"[+\s]+", keys) if k.strip()]
    else:
        parsed = [str(k).strip().lower() for k in keys if str(k).strip()]
    if not parsed:
        return False

    try:
        import pyautogui

        pyautogui.FAILSAFE = False
        if len(parsed) == 1:
            pyautogui.keyDown(parsed[0], _pause=False)
            time.sleep(max(0.02, min(0.25, float(hold_sec))))
            pyautogui.keyUp(parsed[0], _pause=False)
            return True

        for mod in parsed[:-1]:
            pyautogui.keyDown(mod, _pause=False)
            time.sleep(random.uniform(0.018, 0.036))
        pyautogui.keyDown(parsed[-1], _pause=False)
        time.sleep(max(0.025, min(0.25, float(hold_sec))))
        pyautogui.keyUp(parsed[-1], _pause=False)
        for mod in reversed(parsed[:-1]):
            time.sleep(random.uniform(0.014, 0.028))
            pyautogui.keyUp(mod, _pause=False)
        return True
    except Exception:
        if sys.platform != "win32":
            return False

    # Direct Win32 VK fallback
    import ctypes

    vks: list[int] = []
    for k in parsed:
        if k in _VK_ALIASES:
            vks.append(_VK_ALIASES[k])
        elif len(k) == 1 and k.isalnum():
            vks.append(ord(k.upper()))
        else:
            return False
    for vk in vks:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
    time.sleep(max(0.025, float(hold_sec)))
    for vk in reversed(vks):
        ctypes.windll.user32.keybd_event(vk, 0, 0x0002, 0)
        time.sleep(0.018)
    return True


def human_select_and_type_sync(text: str, *, press_enter: bool = False, visible_typing: bool = True) -> None:
    """Selects existing field contents cleanly (Ctrl+A -> Backspace) and types new text naturally."""
    human_press_keys_sync(["ctrl", "a"])
    time.sleep(random.uniform(0.04, 0.08))
    human_press_keys_sync(["backspace"])
    time.sleep(random.uniform(0.04, 0.08))
    human_type_text_sync(text, press_enter=press_enter, visible_typing=visible_typing)
