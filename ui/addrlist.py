"""共享地址列表：一行一个地址，右侧跟该地址自己的三个操作。

多网卡时会同时出现多条链接，动作必须绑在对应链接上——「打开网页 / 复制地址 /
二维码」都按行提供，不再需要一个全局按钮区。

视觉：一行内从左到右依次是状态点、网址（10pt 加粗）、网卡名（8pt 弱化）、
右侧「打开 / 复制 / 二维码」。点行内空白处＝复制该地址，点右侧文字按钮＝对应动作；
运行前「打开」置灰（点了由上层给「服务未启动」提示），「复制 / 二维码」始终可用。
超出高度的地址仍用一行「还有 N 个」提示，不加滚动条。
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Iterable

from core.theme import DARK

from .common import ui_font
from .roundrect import _RoundItems

#: 单行高度：比纯文本行略高，给右侧文字按钮留点呼吸；密度优先于留白
ROW_HEIGHT = 30
GAP = 4

#: 行内动作：key / 文案 / 占宽。顺序即从右往左的排布顺序（二维码最靠右）
ACTIONS = (("open", "打开", 30), ("copy", "复制", 30), ("qr", "二维码", 42))

#: 只有这两种状态才真的打得开
OPENABLE = ("运行中", "无响应")

#: 默认空态文案；具体原因（未选网卡 / 端口填写中）由上层用 set_empty_text 覆盖
DEFAULT_EMPTY_TEXT = "尚未选择共享地址"


class AddressList(tk.Canvas):
    def __init__(self, master, *, bg: str = DARK["panel"],
                 on_copy: Callable[[str], None] | None = None,
                 on_open: Callable[[str], None] | None = None,
                 on_qr: Callable[[str], None] | None = None,
                 on_overflow: Callable[[int], None] | None = None, **kw):
        super().__init__(master, bg=bg, highlightthickness=0, bd=0, **kw)
        self._bg = bg
        self._on_copy = on_copy
        self._on_open = on_open
        self._on_qr = on_qr
        self._on_overflow = on_overflow
        self._rows: list[dict] = []
        self._pills: list[dict] = []
        self._empty_text = DEFAULT_EMPTY_TEXT
        self.hidden = 0
        self._hover = -1
        self._hover_chip: tuple[int, str] | None = None
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Leave>", self._on_leave)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Button-1>", self._on_click)

    def set_rows(self, rows: Iterable[tuple[str, str, str]],
                 empty_text: str | None = None) -> None:
        """内容没变就不重绘：地址行由一串 Canvas 图形拼成，重建不便宜。

        ``empty_text`` 是空态文案，由上层说明「为什么没有地址」——地址为空的
        原因不止「没选目录」一种：端口正在编辑时也不该拿占位端口拼一条假地址，
        否则用户会复制到一个根本不存在的端口。传 None 表示沿用上次的文案。

        两者一起收口，避免「先换文案再换行」造成闪一帧旧提示。
        """
        new = list(rows)
        text = self._empty_text if empty_text is None else (empty_text or DEFAULT_EMPTY_TEXT)
        if new == self._rows and text == self._empty_text:
            return
        self._rows = new
        self._empty_text = text
        self._redraw()

    # ---------------- 绘制 ----------------
    def _redraw(self) -> None:
        try:
            self.delete("all")
        except Exception:
            pass
        self._hover = -1
        self._hover_chip = None
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 20 or h <= 10:
            return
        self._pills = []
        if not self._rows:
            self.hidden = 0
            self.create_text(12, 10, anchor="nw", text=self._empty_text,
                             fill=DARK["muted"], font=ui_font(9))
            self._notify_overflow()
            return
        capacity = max(1, (h + GAP) // (ROW_HEIGHT + GAP))
        shown = self._rows[:capacity]
        y = 0
        for url, label, status in shown:
            self._draw_row(y, w, url, label, status)
            y += ROW_HEIGHT + GAP
        self.hidden = len(self._rows) - len(shown)
        self._notify_overflow()

    def _notify_overflow(self) -> None:
        if self._on_overflow:
            try:
                self._on_overflow(self.hidden)
            except Exception:
                pass

    def _draw_row(self, y: int, w: int, url: str, label: str, status: str) -> None:
        normal = _RoundItems(self, 6, DARK["field"], self._bg)
        hover = _RoundItems(self, 6, DARK["sel"], self._bg)
        normal.place(1, y, w - 1, y + ROW_HEIGHT)
        hover.place(1, y, w - 1, y + ROW_HEIGHT)
        hover.hide()
        mid = y + ROW_HEIGHT / 2
        color = {"运行中": DARK["ok"], "启动中": DARK["warn"],
                 "失败": DARK["danger"], "无响应": DARK["warn"],
                 "已停止": DARK["muted"]}.get(status, DARK["accent"])
        dot = self.create_text(12, mid, text="●", anchor="w",
                               fill=color, font=ui_font(8))

        chips, action_w = self._draw_actions(y, w, status)
        chips_left = min(c["x0"] for c in chips) if chips else w - 10
        # 网卡名贴着动作区右侧：太窄就直接不显示，把宽度让给网址
        label_item = None
        label_w = 0
        if label and chips_left - 26 >= 300:
            label_item = self.create_text(chips_left - 8, mid, text=label,
                                          anchor="e", fill=DARK["muted"],
                                          font=ui_font(8))
            self._fit_middle(label_item, label, min(96, int((chips_left - 26) * 0.35)))
            x0, _, x1, _ = self.bbox(label_item)
            label_w = x1 - x0 + 8

        url_item = self.create_text(26, mid, text=url, anchor="w",
                                    fill=DARK["fg"], font=ui_font(10, "bold"))
        avail = max(int(chips_left - 10 - 26 - label_w), 60)
        self._fit_middle(url_item, url, avail)
        self._pills.append({"y": y, "normal": normal, "hover": hover,
                            "items": (dot, url_item, label_item), "chips": chips})

    def _draw_actions(self, y: int, w: int, status: str) -> tuple[list[dict], int]:
        """右侧三个文字按钮：打开 / 复制 / 二维码，返回 (chips, 占用宽度)。"""
        running = status in OPENABLE
        chips: list[dict] = []
        right = w - 10
        x = right
        for key, text, cw in reversed(ACTIONS):
            x0 = x - cw
            enabled = running if key == "open" else True
            item = self.create_text(
                x0 + cw / 2, y + ROW_HEIGHT / 2, text=text, anchor="center",
                fill=DARK["muted"] if enabled else DARK["border"],
                font=ui_font(8))
            chips.append({"key": key, "x0": x0, "x1": x, "item": item,
                          "enabled": enabled, "text": text})
            x = x0 - 6
        return chips, right - x

    def _fit_middle(self, item: int, text: str, max_w: int) -> None:
        """超出可用宽度时在中间省略，保住协议头与端口。"""
        self.itemconfigure(item, text=text)
        x0, _, x1, _ = self.bbox(item)
        if x1 - x0 <= max_w:
            return
        best = "…"
        lo, hi = 0, len(text)
        while lo <= hi:
            keep = (lo + hi) // 2
            head = (keep + 1) // 2
            tail = keep // 2
            cand = text[:head] + "…" + text[-tail:] if tail else text[:head] + "…"
            self.itemconfigure(item, text=cand)
            x0, _, x1, _ = self.bbox(item)
            if x1 - x0 <= max_w:
                best = cand
                lo = keep + 1
            else:
                hi = keep - 1
        self.itemconfigure(item, text=best)

    # ---------------- 交互 ----------------
    def _row_at(self, y: int) -> int:
        for idx, row in enumerate(self._pills):
            if row["y"] <= y < row["y"] + ROW_HEIGHT:
                return idx
        return -1

    def _chip_at(self, x: int, y: int) -> tuple[int, dict | None]:
        idx = self._row_at(y)
        if idx < 0:
            return -1, None
        for chip in self._pills[idx]["chips"]:
            if chip["x0"] <= x <= chip["x1"]:
                return idx, chip
        return idx, None

    def _paint_chip_hover(self, target: tuple[int, str] | None) -> None:
        if self._hover_chip == target:
            return
        old = self._hover_chip
        if old is not None and old[0] < len(self._pills):
            for chip in self._pills[old[0]]["chips"]:
                if chip["key"] == old[1]:
                    base = DARK["muted"] if chip["enabled"] else DARK["border"]
                    self.itemconfigure(chip["item"], fill=base)
        self._hover_chip = target
        if target is not None and target[0] < len(self._pills):
            for chip in self._pills[target[0]]["chips"]:
                if chip["key"] == target[1] and chip["enabled"]:
                    self.itemconfigure(chip["item"], fill=DARK["accent"])

    def _on_motion(self, event) -> None:
        idx, chip = self._chip_at(event.x, event.y)
        if idx != self._hover:
            if 0 <= self._hover < len(self._pills):
                self._pills[self._hover]["hover"].hide()
                self._pills[self._hover]["normal"].show()
            self._hover = idx
            if idx >= 0:
                self._pills[idx]["normal"].hide()
                self._pills[idx]["hover"].show()
        self._paint_chip_hover(
            (idx, chip["key"]) if chip is not None else None)
        clickable = (chip is not None and chip["enabled"]) or (idx >= 0 and chip is None)
        try:
            self.configure(cursor="hand2" if clickable else "arrow")
        except Exception:
            pass

    def _on_leave(self, _event=None) -> None:
        if 0 <= self._hover < len(self._pills):
            self._pills[self._hover]["hover"].hide()
            self._pills[self._hover]["normal"].show()
        self._paint_chip_hover(None)
        self._hover = -1

    def _on_click(self, event) -> None:
        idx, chip = self._chip_at(event.x, event.y)
        if idx < 0:
            return
        url = self._rows[idx][0]
        if chip is not None:
            if chip["key"] == "open":
                if self._on_open:      # 置灰时也回传：上层给「服务未启动」提示
                    self._on_open(url)
            elif chip["key"] == "copy":
                if self._on_copy:
                    self._on_copy(url)
            elif chip["key"] == "qr" and self._on_qr:
                self._on_qr(url)
            return
        if self._on_copy:                  # 点空白处仍是复制
            self._on_copy(url)
