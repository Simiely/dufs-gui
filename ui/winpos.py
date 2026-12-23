"""窗口定位：弹窗居中于父窗口并钳制在屏幕工作区内。"""

from __future__ import annotations

import tkinter as tk


def center_on_parent(win: tk.Misc, parent: tk.Misc,
                     width: int, height: int) -> None:
    try:
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    except Exception:  # noqa: BLE001
        x = y = None
    if x is None or y is None or parent.winfo_width() <= 1:
        try:
            x = (win.winfo_screenwidth() - width) // 2
            y = (win.winfo_screenheight() - height) // 2
        except Exception:  # noqa: BLE001
            x = y = 0
    x, y = clamp_to_screen(win, x, y, width, height)
    try:
        win.geometry(f"{width}x{height}+{x}+{y}")
    except tk.TclError:
        pass


def work_area_height(win: tk.Misc) -> int:
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(  # type: ignore[attr-defined]
                0x0030, 0, ctypes.byref(rect), 0):
            return rect.bottom - rect.top
    except Exception:  # noqa: BLE001
        pass
    try:
        return max(200, win.winfo_screenheight() - 80)
    except Exception:  # noqa: BLE001
        return 720


def _screens(win: tk.Misc) -> list[tuple[int, int, int, int]]:
    screens: list[tuple[int, int, int, int]] = []
    try:
        import ctypes
        from ctypes import wintypes

        monitors: list[tuple[int, int, int, int]] = []

        def _cb(_hmon, _hdc, lprc, _data):
            r = lprc.contents
            monitors.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
            return 1

        proc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.POINTER(wintypes.RECT), ctypes.c_double)(_cb)
        ctypes.windll.user32.EnumDisplayMonitors(  # type: ignore[attr-defined]
            None, None, proc, 0)
        screens = monitors
    except Exception:  # noqa: BLE001
        screens = []
    if not screens:
        try:
            screens = [(0, 0, win.winfo_screenwidth(), win.winfo_screenheight())]
        except Exception:  # noqa: BLE001
            screens = []
    return screens


def clamp_to_screen(win: tk.Misc, x: int, y: int,
                    width: int, height: int) -> tuple[int, int]:
    screens = _screens(win)
    if not screens:
        return max(x, 0), max(y, 0)
    best = screens[0]
    best_area = -1
    for sx, sy, sw, sh in screens:
        ox = max(0, min(x + width, sx + sw) - max(x, sx))
        oy = max(0, min(y + height, sy + sh) - max(y, sy))
        area = ox * oy
        if area > best_area:
            best, best_area = (sx, sy, sw, sh), area
    sx, sy, sw, sh = best
    if width <= sw:
        x = min(max(x, sx), sx + sw - width)
    else:
        x = max(x, sx)
    if height <= sh:
        y = min(max(y, sy), sy + sh - height)
    else:
        y = max(y, sy)
    return int(x), int(y)
