"""平面深色基础控件：按钮、勾选框、滚动条。

全部基于经典 tk 控件/Canvas，不依赖 ttk、图片文件或第三方库。
"""

from __future__ import annotations

import tkinter as tk

from .theme import DARK, fonts

#: 16x16 方框内的对勾像素
_TICK = ((4, 7), (5, 8), (6, 9), (7, 10), (8, 9), (9, 8), (10, 7),
         (11, 6), (12, 5))


class FlatButton(tk.Button):
    """平面按钮：支持 accent / danger / outline，状态切换自动换配色。"""

    def __init__(self, master, text: str, command=None, *, kind: str = "outline",
                 bg: str = "panel", font_spec=None, width: int = 6, **kw):
        self._kind = kind if kind in ("accent", "danger", "outline") else "accent"
        self._bg_key = bg
        self._styled = False
        state = str(kw.pop("state", "normal"))
        padx = kw.pop("padx", 8)
        pady = kw.pop("pady", 5)
        super().__init__(
            master, text=text, command=command, width=width,
            relief="flat", bd=0, highlightthickness=1,
            highlightcolor=DARK["accent"], cursor="hand2", takefocus=1,
            padx=padx, pady=pady, font=font_spec or fonts()["body"], **kw,
        )
        self._styled = True
        self._apply_colors(state)
        if state != "normal":
            super().configure(state=state)

    def _apply_colors(self, state: str) -> None:
        if state == "disabled":
            if self._kind == "outline":
                fill, border = DARK["bg"], DARK["field"]
            else:
                fill, border = DARK["field"], DARK["field"]
            fg = DARK["muted"]
            super().configure(bg=fill, fg=fg, activebackground=fill,
                              activeforeground=fg, highlightbackground=border)
            return
        if self._kind == "accent":
            fill, hover, border = DARK["accent"], "#2f95ff", DARK["accent"]
            fg = DARK["accent_fg"]
        elif self._kind == "danger":
            fill, hover, border = DARK["danger"], "#ff5f55", DARK["danger"]
            fg = DARK["accent_fg"]
        else:
            fill = DARK[self._bg_key]
            hover = DARK["card"] if self._bg_key == "panel" else DARK["sel"]
            border = DARK["border"]
            fg = DARK["fg"]
        super().configure(bg=fill, fg=fg, activebackground=hover,
                          activeforeground=fg, highlightbackground=border)

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        if self._styled and "state" in kw:
            self._apply_colors(str(kw["state"]))
        if cnf is not None:
            return super().configure(cnf, **kw)
        return super().configure(**kw)

    config = configure


def _box_image(master: tk.Misc, fill: str, border: str,
               tick: str | None = None) -> tk.PhotoImage:
    """16x16 方形勾选框：纯色像素，无外部图片。"""
    img = tk.PhotoImage(master=master, width=16, height=16)
    img.put(border, to=(0, 0, 16, 1))
    img.put(border, to=(0, 15, 16, 16))
    img.put(border, to=(0, 1, 1, 15))
    img.put(border, to=(15, 1, 16, 15))
    img.put(fill, to=(1, 1, 15, 15))
    if tick:
        for x, y in _TICK:
            img.put(tick, to=(x, y, x + 1, y + 1))
            if y + 1 < 15:
                img.put(tick, to=(x, y + 1, x + 1, y + 2))
    return img


class FlatCheckbutton(tk.Checkbutton):
    """方形自绘勾选框：绕开系统浅色指示器。"""

    def __init__(self, master, *, text: str = "", variable=None,
                 bg: str = "panel", command=None, **kw):
        self._img_un = _box_image(master, DARK["field"], DARK["check_border"])
        self._img_on = _box_image(master, DARK["check_on"], DARK["check_on"],
                                  DARK["accent_fg"])
        conf = dict(
            text=text, indicatoron=False, borderwidth=0, highlightthickness=0,
            relief="flat", padx=2, pady=2, compound="left", anchor="w",
            image=self._img_un, selectimage=self._img_on,
            bg=DARK[bg], fg=DARK["fg"], activebackground=DARK[bg],
            activeforeground=DARK["fg"], selectcolor=DARK[bg],
            disabledforeground=DARK["muted"], font=fonts()["body"],
            cursor="hand2", takefocus=1, **kw,
        )
        if variable is not None:
            conf["variable"] = variable
        if command is not None:
            conf["command"] = command
        super().__init__(master, **conf)


class FlatScrollbar(tk.Canvas):
    """无箭头、平面矩形滑块；替代系统浅色 tk.Scrollbar。"""

    def __init__(self, master, *, orient: str = "vertical", command=None,
                 thickness: int = 10, trough: str | None = None,
                 thumb: str | None = None, **kw):
        self.orient = "horizontal" if str(orient).startswith("h") else "vertical"
        self._command = command
        self._trough = trough or DARK["well"]
        self._thumb = thumb or DARK["border"]
        self._first = 0.0
        self._last = 1.0
        self._drag_offset = 0.0
        self._dragging = False
        self._hover = False
        if self.orient == "vertical":
            super().__init__(master, width=thickness, height=1,
                             bg=self._trough, highlightthickness=0, bd=0, **kw)
        else:
            super().__init__(master, width=1, height=thickness,
                             bg=self._trough, highlightthickness=0, bd=0, **kw)
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def set(self, first, last) -> None:
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(self._first, min(1.0, float(last)))
        except (TypeError, ValueError):
            self._first, self._last = 0.0, 1.0
        self._redraw()

    def _span(self) -> float:
        try:
            return float(self.winfo_height() if self.orient == "vertical"
                         else self.winfo_width())
        except tk.TclError:
            return 0.0

    def _redraw(self) -> None:
        try:
            self.delete("thumb")
        except tk.TclError:
            return
        span = self._span()
        if span <= 2 or self._last - self._first >= 0.999:
            return
        length = max(24.0, span * (self._last - self._first))
        pos = min(max(0.0, self._first * span), span - length)
        color = "#5a5a60" if (self._hover or self._dragging) else self._thumb
        if self.orient == "vertical":
            self.create_rectangle(2, pos, span - 2, pos + length,
                                  fill=color, outline="", tags="thumb")
        else:
            self.create_rectangle(pos, 2, pos + length, span - 2,
                                  fill=color, outline="", tags="thumb")

    def _pos(self, event) -> float:
        return float(event.y if self.orient == "vertical" else event.x)

    def _on_press(self, event) -> None:
        span = self._span()
        if span <= 2:
            return
        pos = self._pos(event)
        start = self._first * span
        length = max(24.0, span * (self._last - self._first))
        if start <= pos <= start + length:
            self._drag_offset = pos - start
        else:
            self._drag_offset = length / 2
            self._scroll_to((pos - self._drag_offset) / span)
        self._dragging = True
        self._redraw()

    def _on_drag(self, event) -> None:
        if not self._dragging:
            return
        span = self._span()
        if span > 2:
            self._scroll_to((self._pos(event) - self._drag_offset) / span)

    def _on_release(self, _event=None) -> None:
        self._dragging = False
        self._redraw()

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._redraw()

    def _scroll_to(self, first: float) -> None:
        size = max(0.0, self._last - self._first)
        first = max(0.0, min(1.0 - size, first))
        if self._command is not None:
            try:
                self._command("moveto", first)
            except tk.TclError:
                pass
