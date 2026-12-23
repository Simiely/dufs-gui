"""网卡勾选列表：主窗口的轻量选择模型 + 网卡弹窗里的可滚动列表。

主窗口用 ``headless=True`` 只保存条目与勾选；弹窗里用方形勾选框逐行显示
IP（主信息）与网卡名（弱化副文本），超出可视行数才出现深色滚动条。
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Iterable

from core.netif import NetIf

from .theme import DARK, SPACE, ellipsize_with, font_object, fonts
from .widgets import FlatCheckbutton, FlatScrollbar

ROW_HEIGHT = 30
COMPACT_ROW_HEIGHT = 32
VISIBLE_ROWS = 3


class BindCheckList(tk.Frame):
    def __init__(self, master, on_change: Callable[[int], None] | None = None,
                 *, compact: bool = False, visible_rows: int = VISIBLE_ROWS,
                 text_budget: int = 0, headless: bool = False):
        super().__init__(master, bg=DARK["panel"], bd=0, highlightthickness=0)
        self._on_change = on_change
        self._compact = compact
        self._row_height = COMPACT_ROW_HEIGHT if compact else ROW_HEIGHT
        self._visible_rows = max(1, int(visible_rows))
        self._text_budget = max(0, int(text_budget))
        self._headless = headless
        self._enabled = True
        self._state = "normal"
        self.items: list[NetIf] = []
        self._chosen: set[str] = set()
        self._vars: list[tk.BooleanVar] = []
        self._rows: list[dict] = []
        if headless:
            self.canvas = None
            self.vsb = None
            self.inner = None
            self._window = None
            return

        height = self._row_height * self._visible_rows
        self.canvas = tk.Canvas(self, bg=DARK["panel"], highlightthickness=0,
                                borderwidth=0, width=120, height=height,
                                yscrollincrement=self._row_height,
                                takefocus=True)
        self.vsb = FlatScrollbar(self, orient="vertical",
                                 command=self.canvas.yview,
                                 thickness=10, trough=DARK["panel"])
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns", padx=(SPACE["xs"], 0))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self._mono_font = font_object(self, fonts()["mono"])
        self._caption_font = font_object(self, fonts()["caption"])
        self.inner = tk.Frame(self.canvas, bg=DARK["panel"])
        self._window = self.canvas.create_window((0, 0), window=self.inner,
                                                 anchor="nw")
        self.inner.bind("<Configure>", self._sync_scrollregion)
        self.inner.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Configure>", self._sync_width)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Up>", self._key_up)
        self.canvas.bind("<Down>", self._key_down)

    # ---------- 状态接口 ----------
    def cget(self, key):
        if key == "state":
            return self._state
        return super().cget(key)

    def set_items(self, items: Iterable[NetIf],
                  selected: Iterable[str] = ()) -> None:
        self._destroy_rows()
        self.items = list(items)
        self._chosen = self._clean(selected)
        if not self._headless:
            for index, item in enumerate(self.items):
                self._rows.append(self._make_row(index, item))
            self._sync_scrollregion()
            self._sync_width(None)
            scrollable = len(self.items) > self._visible_rows
            try:
                if scrollable:
                    self.vsb.grid()
                else:
                    self.vsb.grid_remove()
            except Exception:  # noqa: BLE001
                pass
        self._notify()

    def relayout(self, items: Iterable[NetIf], selected: Iterable[str] = (),
                 *, visible_rows: int | None = None,
                 text_budget: int | None = None) -> None:
        if visible_rows is not None:
            self._visible_rows = max(1, int(visible_rows))
        if text_budget is not None:
            self._text_budget = max(0, int(text_budget))
        self.set_items(items, selected)
        if self._headless:
            return
        try:
            self.canvas.configure(height=self._row_height * self._visible_rows)
        except Exception:  # noqa: BLE001
            pass

    def selected(self) -> list[str]:
        out: list[str] = []
        for index, item in enumerate(self.items):
            if not item.bindable or not item.address:
                continue
            if self._headless:
                picked = item.address in self._chosen
            else:
                picked = bool(self._vars[index].get())
            if picked:
                out.append(item.address)
        return out

    def set_selection(self, addresses: Iterable[str]) -> None:
        self._chosen = self._clean(addresses)
        if not self._headless:
            for item, var in zip(self.items, self._vars):
                var.set(bool(item.bindable and item.address in self._chosen))
        self._notify()

    def select_defaults(self) -> None:
        from core.netif import default_binds

        self.set_selection(default_binds(self.items))

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._state = "normal" if enabled else "disabled"
        if self._headless:
            return
        try:
            self.canvas.configure(cursor="hand2" if enabled else "arrow")
        except Exception:  # noqa: BLE001
            pass
        for row in self._rows:
            try:
                row["cb"].configure(
                    state="normal" if enabled and row["item"].bindable
                    else "disabled")
            except Exception:  # noqa: BLE001
                pass

    # ---------- 内部 ----------
    def _clean(self, addresses: Iterable[str]) -> set[str]:
        chosen = {str(a).strip() for a in addresses if str(a).strip()}
        wildcard = [it.address for it in self.items
                    if it.is_wildcard and it.address in chosen]
        if wildcard:
            return {wildcard[0]}
        return chosen

    def _notify(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change(len(self.selected()))
            except Exception:  # noqa: BLE001
                pass

    def _destroy_rows(self) -> None:
        for row in self._rows:
            try:
                row["row"].destroy()
            except Exception:  # noqa: BLE001
                pass
        self._rows.clear()
        self._vars.clear()

    def _make_row(self, index: int, item: NetIf) -> dict:
        c = DARK
        f = fonts()
        row = tk.Frame(self.inner, bg=c["panel"], height=self._row_height)
        row.pack(fill="x")
        row.pack_propagate(False)
        var = tk.BooleanVar(master=self, value=bool(
            item.bindable and item.address in self._chosen))
        self._vars.append(var)
        cb = FlatCheckbutton(row, variable=var, bg="panel",
                             command=lambda i=index: self._on_check(i))
        cb.pack(side="left", padx=(SPACE["sm"], SPACE["xs"]))
        color = c["fg"] if item.bindable else c["muted"]
        full_addr = item.address or ""
        full_name = item.name or ""
        show_addr, show_name = full_addr, full_name
        if self._text_budget > 0:
            addr_w = self._mono_font.measure(full_addr)
            if full_name:
                avail_name = self._text_budget - addr_w - SPACE["sm"]
                if avail_name < self._caption_font.measure(full_name):
                    if avail_name >= 32:
                        show_name = ellipsize_with(self._caption_font,
                                                   full_name, avail_name)
                    else:
                        show_addr = ellipsize_with(
                            self._mono_font, full_addr,
                            max(24, self._text_budget - 40 - SPACE["sm"]))
                        avail2 = max(
                            0, self._text_budget
                            - self._mono_font.measure(show_addr) - SPACE["sm"])
                        show_name = ellipsize_with(self._caption_font,
                                                   full_name, avail2)
            elif addr_w > self._text_budget:
                show_addr = ellipsize_with(self._mono_font, full_addr,
                                           self._text_budget)
        addr = tk.Label(row, text=show_addr, bg=c["panel"], fg=color,
                        font=f["mono"], bd=0, anchor="w")
        addr.pack(side="left")
        name = tk.Label(row, text=show_name, bg=c["panel"], fg=c["muted"],
                        font=f["caption"], bd=0, anchor="w")
        name.pack(side="left", padx=(SPACE["sm"], 0))
        info = {"row": row, "cb": cb, "item": item,
                "addr_label": addr, "name_label": name,
                "full_text": full_addr + (f"  {full_name}" if full_name else ""),
                "truncated": show_addr != full_addr or show_name != full_name}
        for widget in (row, addr, name):
            widget.bind("<Button-1>", lambda _e, i=index: self._click_row(i))
        cb.bind("<Button-1>", lambda _e, i=index: self._focus_click(i),
                add="+")
        for widget in (row, addr, name, cb):
            widget.bind("<MouseWheel>", self._on_wheel)
        cb.bind("<Up>", lambda _e, i=index: self._move_focus(i, -1))
        cb.bind("<Down>", lambda _e, i=index: self._move_focus(i, 1))
        cb.bind("<FocusIn>", lambda _e, d=info: self._paint_row_focus(d, True))
        cb.bind("<FocusOut>", lambda _e, d=info: self._paint_row_focus(d, False))
        if not item.bindable or not self._enabled:
            cb.configure(state="disabled")
        return info

    def _paint_row_focus(self, row: dict, focused: bool) -> None:
        bg = DARK["sel"] if focused else DARK["panel"]
        for key in ("row", "addr_label", "name_label"):
            try:
                row[key].configure(bg=bg)
            except Exception:  # noqa: BLE001
                pass
        try:
            row["cb"].configure(bg=bg, activebackground=bg, selectcolor=bg)
        except Exception:  # noqa: BLE001
            pass

    def _move_focus(self, index: int, step: int) -> str:
        if self._headless:
            return "break"
        total = len(self._rows)
        i = index + step
        while 0 <= i < total:
            if self.items[i].bindable:
                try:
                    self._rows[i]["cb"].focus_set()
                except Exception:  # noqa: BLE001
                    pass
                self._scroll_to_row(i)
                return "break"
            i += step
        return "break"

    def _scroll_to_row(self, index: int) -> None:
        try:
            total = len(self._rows) * self._row_height
            if total <= 0:
                return
            top = index * self._row_height / total
            bottom = (index + 1) * self._row_height / total
            first, last = self.canvas.yview()
            span = max(1e-6, last - first)
            if top < first:
                self.canvas.yview_moveto(top)
            elif bottom > last:
                self.canvas.yview_moveto(max(0.0, min(1.0 - span,
                                                    bottom - span)))
        except Exception:  # noqa: BLE001
            pass

    def _sync_scrollregion(self, _event=None) -> None:
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except Exception:  # noqa: BLE001
            pass

    def _sync_width(self, event=None) -> None:
        try:
            width = event.width if event is not None else self.canvas.winfo_width()
            if width > 1:
                self.canvas.itemconfigure(self._window, width=width)
        except Exception:  # noqa: BLE001
            pass

    def _scroll_steps(self, steps: int) -> str:
        if steps:
            try:
                self.canvas.yview_scroll(steps, "units")
            except Exception:  # noqa: BLE001
                pass
        return "break"

    def _key_up(self, _event=None) -> str:
        return self._scroll_steps(-1)

    def _key_down(self, _event=None) -> str:
        return self._scroll_steps(1)

    def _on_wheel(self, event) -> str:
        delta = getattr(event, "delta", 0)
        steps = int(-delta / 120)
        if steps == 0 and delta:
            steps = -1 if delta > 0 else 1
        return self._scroll_steps(steps)

    def _focus_click(self, index: int) -> None:
        if self._headless or not (0 <= index < len(self._rows)):
            return
        try:
            self._rows[index]["cb"].focus_set()
        except Exception:  # noqa: BLE001
            pass

    def _click_row(self, index: int) -> None:
        if not self._enabled or not (0 <= index < len(self.items)):
            return
        item = self.items[index]
        if not item.bindable:
            return
        self._vars[index].set(not self._vars[index].get())
        self._after_toggle(index)
        self._focus_click(index)

    def _on_check(self, index: int) -> None:
        if not self._enabled or not (0 <= index < len(self.items)):
            return
        self._after_toggle(index)

    def _after_toggle(self, index: int) -> None:
        if self._vars[index].get():
            item = self.items[index]
            if item.address not in self._chosen:
                self._chosen.add(item.address)
            if item.is_wildcard:
                for i, other in enumerate(self.items):
                    if i != index:
                        self._vars[i].set(False)
                        self._chosen.discard(other.address)
            else:
                for i, other in enumerate(self.items):
                    if other.is_wildcard:
                        self._vars[i].set(False)
                        self._chosen.discard(other.address)
        else:
            self._chosen.discard(self.items[index].address)
        self._notify()
