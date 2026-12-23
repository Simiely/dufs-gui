"""固定深色主题：色值、栅格、字体与基础控件工厂。

只使用经典 tk 控件与平面 1px 边框，不引入 ttk、圆角图片或第三方库。
"""

from __future__ import annotations

import os
import sys
import tkinter as tk

#: macOS 深色风格 token（沿用旧版布局的配色）
DARK = {
    "bg": "#1e1e1e",
    "panel": "#232325",
    "card": "#2c2c2e",
    "field": "#2c2c2e",
    "well": "#1a1a1c",
    "fg": "#f2f2f7",
    "muted": "#8e8e93",
    "border": "#3a3a3c",
    "sel": "#3a3a3c",
    "accent": "#0a84ff",
    "accent_hover": "#0077ed",
    "accent_press": "#0060df",
    "accent_fg": "#ffffff",
    "check_on": "#0a84ff",
    "check_border": "#8e8e93",
    "ok": "#30d158",
    "warn": "#ffd60a",
    "danger": "#ff453a",
    "danger_hover": "#ff6961",
}

#: 8pt 栅格
SPACE = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}

_FAMILY = "Microsoft YaHei UI" if os.name == "nt" else (
    "PingFang SC" if sys.platform == "darwin" else "Noto Sans CJK SC")


def fonts() -> dict[str, tuple]:
    return {
        "title": (_FAMILY, 20, "bold"),
        "section": (_FAMILY, 11, "bold"),
        "body": (_FAMILY, 10),
        "caption": (_FAMILY, 9),
        "mono": ("Consolas", 10),
    }


def ui_font(size: int = 10, weight: str = "normal") -> tuple:
    return (_FAMILY, size, weight)


def font_object(master: tk.Misc, font_spec):
    """创建可复用的 Tk 字体对象（用于按真实像素测量文本）。"""
    import tkinter.font as tkfont

    return tkfont.Font(root=master, font=font_spec)


def text_width(text: str, font_spec, master: tk.Misc | None = None) -> int:
    return font_object(master, font_spec).measure(text or "")


def ellipsize_with(font, text: str, max_width: int) -> str:
    """按字体真实像素宽度做中间省略，保证不超出 max_width。"""
    s = text or ""
    if max_width <= 0:
        return "…"
    if font.measure(s) <= max_width:
        return s
    best = "…"
    lo, hi = 0, len(s)
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = s[:mid].rstrip() + "…"
        if font.measure(cand) <= max_width:
            best, lo = cand, mid + 1
        else:
            hi = mid - 1
    return best


def ellipsize(text: str, font_spec, max_width: int,
              master: tk.Misc | None = None) -> str:
    return ellipsize_with(font_object(master, font_spec), text, max_width)


def enable_windows_dark_titlebar(hwnd: int) -> None:
    """Windows 10/11：让标题栏跟随深色（失败静默忽略）。"""
    try:
        import ctypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        root = user32.GetAncestor(hwnd, 2) or hwnd
        value = ctypes.c_int(1)
        for attr in (20, 19):
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(  # type: ignore[attr-defined]
                    root, attr, ctypes.byref(value), ctypes.sizeof(value))
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass


def apply_dark(root: tk.Misc) -> dict[str, str]:
    """把固定深色应用到顶层窗口与弹出菜单默认项，返回配色表。"""
    c = DARK
    try:
        root.configure(bg=c["bg"])
    except tk.TclError:
        pass
    for opt, val in (
        ("background", c["field"]),
        ("foreground", c["fg"]),
        ("activeBackground", c["sel"]),
        ("activeForeground", c["fg"]),
        ("selectBackground", c["accent"]),
        ("selectForeground", c["accent_fg"]),
        ("borderWidth", "0"),
        ("relief", "flat"),
    ):
        try:
            root.option_add(f"*Menu.{opt}", val)
        except tk.TclError:
            pass
    return c


def frame(parent: tk.Misc, *, bg: str = "bg", **kw) -> tk.Frame:
    return tk.Frame(parent, bg=DARK[bg], bd=0, highlightthickness=0, **kw)


def card_frame(parent: tk.Misc) -> tk.Frame:
    """平面卡片：1px 低对比边框，无圆角。"""
    return tk.Frame(parent, bg=DARK["panel"], bd=0,
                    highlightthickness=1, highlightbackground=DARK["border"],
                    highlightcolor=DARK["border"])


def label(parent: tk.Misc, text: str = "", *, bg: str = "panel",
          fg: str = "fg", font_spec=None, **kw) -> tk.Label:
    return tk.Label(parent, text=text, bg=DARK[bg], fg=DARK[fg],
                    bd=0, highlightthickness=0,
                    font=font_spec or fonts()["body"], **kw)


def entry(parent: tk.Misc, textvariable=None, *, width: int = 1,
          show: str | None = None, state: str = "normal", **kw) -> tk.Entry:
    ent = tk.Entry(
        parent, textvariable=textvariable, width=width, show=show or "",
        bg=DARK["field"], fg=DARK["fg"], insertbackground=DARK["fg"],
        disabledbackground=DARK["field"], disabledforeground=DARK["muted"],
        readonlybackground=DARK["field"],
        selectbackground=DARK["accent"], selectforeground=DARK["accent_fg"],
        relief="flat", bd=0, highlightthickness=1,
        highlightbackground=DARK["border"], highlightcolor=DARK["accent"],
        font=fonts()["body"], **kw,
    )
    if state != "normal":
        ent.configure(state=state)
    return ent


def option_menu(parent: tk.Misc, var: tk.StringVar, values,
                command=None, *, bg: str = "panel", width: int = 16,
                state: str = "normal") -> tk.OptionMenu:
    """深色下拉菜单：菜单弹层与按钮本体都显式配色。"""
    vals = list(values) or [""]
    om = tk.OptionMenu(parent, var, *vals, command=command) if command else \
        tk.OptionMenu(parent, var, *vals)
    om.configure(
        bg=DARK[bg], fg=DARK["fg"], activebackground=DARK["sel"],
        activeforeground=DARK["fg"], disabledforeground=DARK["muted"],
        relief="flat", bd=0, highlightthickness=1,
        highlightbackground=DARK["border"], highlightcolor=DARK["accent"],
        font=fonts()["body"], width=width, anchor="w", padx=8,
        direction="below",
    )
    menu = om["menu"]
    menu.configure(
        tearoff=0, bg=DARK["field"], fg=DARK["fg"],
        activebackground=DARK["accent"], activeforeground=DARK["accent_fg"],
        disabledforeground=DARK["muted"], selectcolor=DARK["fg"],
        bd=1, relief="flat", font=fonts()["body"],
    )
    if state != "normal":
        om.configure(state=state)
    return om
