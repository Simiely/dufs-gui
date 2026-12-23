"""自绘深色对话框与网卡勾选弹窗。

系统原生消息框 / 输入框会弹出浅色窗口，破坏固定深色界面；这里统一用
平面 Toplevel + DARK token 自绘。文件选择保留系统原生 filedialog。
"""

from __future__ import annotations

import tkinter as tk

from core.netif import list_interfaces

from .bindlist import COMPACT_ROW_HEIGHT, BindCheckList
from .theme import (DARK, SPACE, apply_dark, enable_windows_dark_titlebar,
                    font_object, fonts, frame, label, ui_font)
from .winpos import center_on_parent, work_area_height
from .widgets import FlatButton

BIND_CHROME_H = 196
BIND_ROW_H = 32
BIND_MAX_ROWS = 20
BIND_MIN_W = 400
BIND_MAX_W = 720
HINT_NORMAL = "可多选；勾选后点「确定」生效"
HINT_EMPTY = "未检测到可用网络地址"


def _new_window(parent: tk.Misc, title: str) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.withdraw()
    win.title(title)
    try:
        win.transient(parent)
    except tk.TclError:
        pass
    apply_dark(win)
    return win


def _card(win: tk.Toplevel) -> tk.Frame:
    panel = tk.Frame(win, bg=DARK["panel"], bd=0,
                     highlightthickness=1, highlightbackground=DARK["border"])
    panel.pack(fill="x", padx=SPACE["lg"], pady=(SPACE["lg"], 0))
    body = tk.Frame(panel, bg=DARK["panel"], padx=SPACE["lg"], pady=SPACE["md"])
    body.pack(fill="both", expand=True)
    return body


def _foot(win: tk.Toplevel) -> tk.Frame:
    foot = tk.Frame(win, bg=DARK["bg"], padx=SPACE["lg"], pady=SPACE["md"])
    foot.pack(fill="x", side="bottom")
    return foot


def _finish(win: tk.Toplevel, result) -> None:
    win._result = result
    try:
        win.grab_release()
    except Exception:  # noqa: BLE001
        pass
    win.destroy()


def _modal(win: tk.Toplevel, width: int, height: int | None = None) -> None:
    parent = win.master
    try:
        win.geometry(f"{width}x{height or 320}+-10000+-10000")
        win.deiconify()
        win.update()
        win.update_idletasks()
        if height is None:
            height = max(win.winfo_reqheight(), 120)
        center_on_parent(win, parent, width, height)
    except Exception:  # noqa: BLE001
        try:
            win.geometry(f"{width}x{height or 200}")
        except tk.TclError:
            pass
    try:
        win.update_idletasks()
        enable_windows_dark_titlebar(win.winfo_id())
    except Exception:  # noqa: BLE001
        pass
    try:
        win.grab_set()
        win.focus_force()
    except Exception:  # noqa: BLE001
        pass
    wait = getattr(win, "wait_window", None)
    if callable(wait):
        wait()


def _message_label(body: tk.Frame, text: str) -> tk.Message:
    msg = tk.Message(body, text=text, width=420, justify="left", anchor="w",
                     bg=DARK["panel"], fg=DARK["fg"],
                     font=fonts()["body"], padx=0, pady=0, bd=0,
                     highlightthickness=0)
    msg.pack(fill="x", anchor="w")
    return msg


def ask_string(parent: tk.Misc, title: str, prompt: str,
               initial: str = "", max_len: int = 80) -> str | None:
    """深色文本输入框；取消返回 None。"""
    win = _new_window(parent, title)
    body = _card(win)
    label(body, prompt, bg="panel", fg="fg",
          font_spec=fonts()["body"]).pack(anchor="w")
    var = tk.StringVar(master=win, value=initial or "")
    from .theme import entry

    ent = entry(body, textvariable=var, width=1)
    ent.pack(fill="x", pady=(SPACE["sm"], SPACE["xs"]), ipady=3)
    hint = label(body, "", bg="panel", fg="muted",
                 font_spec=fonts()["caption"])
    hint.pack(anchor="w")

    def submit(_event=None):
        value = var.get().strip()
        if not value:
            hint.configure(text="名称不能为空", fg=DARK["danger"])
            return "break"
        if len(value) > max_len:
            hint.configure(text=f"名称最长 {max_len} 个字符", fg=DARK["danger"])
            return "break"
        _finish(win, value)
        return "break"

    foot = _foot(win)
    FlatButton(foot, "取消", command=lambda: _finish(win, None), width=5,
               kind="outline", bg="bg", font_spec=fonts()["caption"]).pack(
        side="right")
    FlatButton(foot, "确定", command=submit, width=5, kind="accent",
               bg="bg", font_spec=ui_font(9, "bold")).pack(
        side="right", padx=(0, SPACE["sm"]))
    ent.bind("<Return>", submit)
    win.bind("<Return>", submit)
    win.bind("<Escape>", lambda _e: _finish(win, None))
    try:
        ent.focus_set()
        ent.selection_range(0, "end")
        ent.icursor("end")
    except Exception:  # noqa: BLE001
        pass
    _modal(win, 420)
    return getattr(win, "_result", None)


def ask_yes_no(parent: tk.Misc, title: str, message: str,
               ok_text: str = "确定", destructive: bool = False,
               default_ok: bool = True) -> bool:
    win = _new_window(parent, title)
    body = _card(win)
    _message_label(body, message)
    win._result = False
    foot = _foot(win)
    FlatButton(foot, "取消", command=lambda: _finish(win, False), width=5,
               kind="outline", bg="bg", font_spec=fonts()["caption"]).pack(
        side="right")
    FlatButton(foot, ok_text, command=lambda: _finish(win, True), width=5,
               kind="danger" if destructive else "accent", bg="bg",
               font_spec=ui_font(9, "bold")).pack(
        side="right", padx=(0, SPACE["sm"]))
    win.bind("<Escape>", lambda _e: _finish(win, False))
    win.bind("<Return>", lambda _e: _finish(win, bool(default_ok)))
    _modal(win, 460)
    return bool(getattr(win, "_result", False))


def show_message(parent: tk.Misc, title: str, message: str,
                 kind: str = "info") -> None:
    win = _new_window(parent, title)
    body = _card(win)
    color = {"info": DARK["accent"], "warning": DARK["warn"],
             "error": DARK["danger"]}.get(kind, DARK["accent"])
    head = frame(body, bg="panel")
    head.pack(fill="x", pady=(0, SPACE["sm"]))
    tk.Label(head, text="●", bg=DARK["panel"], fg=color,
             font=fonts()["section"]).pack(side="left", padx=(0, SPACE["sm"]))
    label(head, {"info": "提示", "warning": "注意", "error": "出错了"}.get(
        kind, "提示"), bg="panel", fg="fg",
        font_spec=fonts()["section"]).pack(side="left")
    _message_label(body, message)
    foot = _foot(win)
    FlatButton(foot, "确定", command=lambda: _finish(win, True), width=5,
               kind="accent", bg="bg", font_spec=ui_font(9, "bold")).pack(
        side="right")
    win.bind("<Escape>", lambda _e: _finish(win, True))
    win.bind("<Return>", lambda _e: _finish(win, True))
    _modal(win, 480)


def show_info(parent: tk.Misc, title: str, message: str) -> None:
    show_message(parent, title, message, "info")


def show_warning(parent: tk.Misc, title: str, message: str) -> None:
    show_message(parent, title, message, "warning")


def show_error(parent: tk.Misc, title: str, message: str) -> None:
    show_message(parent, title, message, "error")


# ---------------- 网卡勾选 ----------------
class _RowTip:
    """行文本被省略时悬停显示完整 IP + 网卡名。"""

    def __init__(self, master: tk.Misc):
        self._master = master
        self._win = None

    def show(self, text: str, x: int, y: int) -> None:
        self.hide()
        try:
            win = tk.Toplevel(self._master)
            win.overrideredirect(True)
            win.configure(bg=DARK["border"])
            tk.Label(win, text=text, bg=DARK["card"], fg=DARK["fg"],
                     font=fonts()["caption"], padx=8, pady=4).pack(
                padx=1, pady=1)
            win.geometry(f"+{x}+{y}")
            win.lift()
            self._win = win
        except Exception:  # noqa: BLE001
            self._win = None

    def hide(self) -> None:
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:  # noqa: BLE001
                pass
            self._win = None


def _head_needed_width(hint_text: str, status_text: str,
                       master: tk.Misc) -> int:
    font = font_object(master, fonts()["caption"])
    return (font.measure(hint_text) + font.measure(status_text)
            + 3 * SPACE["lg"] + SPACE["sm"] + SPACE["xs"])


def _bind_rows_visible(count: int, screen_h: int) -> int:
    max_rows_fit = max(1, (screen_h - 80 - BIND_CHROME_H) // BIND_ROW_H)
    return max(1, min(count, BIND_MAX_ROWS, max_rows_fit))


def _bind_width_for(items: list, scroll: bool,
                    master: tk.Misc | None = None) -> tuple[int, int]:
    addr_font = font_object(master, fonts()["mono"])
    name_font = font_object(master, fonts()["caption"])
    content_w = 0
    for item in items:
        w = addr_font.measure(item.address or "")
        if item.name:
            w += SPACE["sm"] + name_font.measure(item.name)
        content_w = max(content_w, w)
    cols = 132 + (14 if scroll else 0)
    return min(BIND_MAX_W, max(BIND_MIN_W, content_w + cols + SPACE["sm"])), cols


def build_bind_window(parent: tk.Misc, items: list, selected=(),
                      title: str = "选择共享网卡",
                      lister=None, refresh_on_open: bool = False) -> tk.Toplevel:
    lister = lister or list_interfaces
    items = [it for it in items if (it.address or "").strip()]
    empty = not items
    win = _new_window(parent, title)
    win._binds_done = False
    tip = _RowTip(win)
    body = _card(win)
    label(body, "选择要共享的网卡", bg="panel", fg="fg",
          font_spec=fonts()["section"]).pack(anchor="w")
    head = frame(body, bg="panel")
    head.pack(fill="x", pady=(SPACE["xs"], SPACE["sm"]))
    head.columnconfigure(0, weight=1)
    hint = label(head, HINT_NORMAL, bg="panel", fg="muted",
                 font_spec=fonts()["caption"])
    hint.grid(row=0, column=0, sticky="w")
    status = label(head, "", bg="panel", fg="muted",
                   font_spec=fonts()["caption"])
    status.grid(row=0, column=1, sticky="e")

    screen_h = work_area_height(win)
    rows_visible = _bind_rows_visible(len(items), screen_h)
    scroll = len(items) > rows_visible
    width, cols = _bind_width_for(items, scroll, win)
    if empty:
        rows_visible = 0
        scroll = False
        hint.configure(text=HINT_EMPTY)
    status.configure(text=HINT_EMPTY if empty else f"共 {len(items)} 个地址")
    width = min(BIND_MAX_W, max(
        width, _head_needed_width(hint.cget("text"), status.cget("text"), win)))

    listing = BindCheckList(body, compact=True, visible_rows=rows_visible,
                            text_budget=width - cols)
    packed = not empty
    if packed:
        listing.pack(fill="both", expand=True)
        listing.canvas.configure(height=COMPACT_ROW_HEIGHT * rows_visible)
    reason = label(body, "", bg="panel", fg="muted",
                   font_spec=fonts()["caption"])
    reason.pack(anchor="w", pady=(SPACE["xs"], 0))

    def bind_tips() -> None:
        for row in listing._rows:
            if not row.get("truncated"):
                continue
            full = row.get("full_text") or ""
            for widget in (row["row"], row["addr_label"], row["name_label"]):
                widget.bind(
                    "<Enter>",
                    lambda e, t=full: tip.show(t, e.x_root + 12,
                                               e.y_root + 14), add="+")
                widget.bind("<Leave>", lambda _e: tip.hide(), add="+")

    def confirm(_event=None):
        chosen = listing.selected()
        if not chosen or win._binds_done:
            return "break"
        win._binds_done = True
        tip.hide()
        _finish(win, chosen)
        return "break"

    def cancel(_event=None):
        if win._binds_done:
            return "break"
        win._binds_done = True
        tip.hide()
        _finish(win, None)
        return "break"

    foot = _foot(win)
    FlatButton(foot, "取消", command=cancel, width=5, kind="outline",
               bg="bg", font_spec=ui_font(9)).pack(side="right")
    ok_btn = FlatButton(foot, "确定", command=confirm, width=5, kind="accent",
                        bg="bg", font_spec=ui_font(9, "bold"),
                        state="disabled")
    ok_btn.pack(side="right", padx=(0, SPACE["sm"]))

    def sync_ok(_count=0) -> None:
        chosen = listing.selected()
        ok_btn.configure(state="normal" if chosen else "disabled")
        if empty:
            reason.configure(text="", fg=DARK["muted"])
        else:
            reason.configure(text="" if chosen else "至少选择一个",
                             fg=DARK["danger"] if not chosen else DARK["muted"])

    def refresh() -> None:
        nonlocal items, empty, rows_visible, scroll, width, cols, packed
        tip.hide()
        before = {it.address for it in items if it.address}
        chosen = listing.selected()
        try:
            fresh = [it for it in (lister() or [])
                     if (it.address or "").strip()]
        except Exception as e:  # noqa: BLE001
            status.configure(text=f"刷新失败：{type(e).__name__}",
                             fg=DARK["danger"])
            return
        after = {it.address for it in fresh if it.address}
        added = [a for a in after if a not in before]
        gone = [a for a in before if a not in after]
        keep = [a for a in chosen if a in after]
        items = fresh
        empty = not items
        rows_visible = 0 if empty else _bind_rows_visible(len(items), screen_h)
        scroll = len(items) > rows_visible
        hint.configure(text=HINT_EMPTY if empty else HINT_NORMAL)
        parts = [f"共 {len(items)} 个地址"]
        if added:
            parts.append(f"新增 {len(added)}")
        if gone:
            parts.append(f"移除 {len(gone)}")
        status.configure(text=HINT_EMPTY if empty else " · ".join(parts),
                         fg=DARK["ok"] if added else DARK["muted"])
        width, cols = _bind_width_for(items, scroll, win)
        width = min(BIND_MAX_W, max(
            width, _head_needed_width(hint.cget("text"),
                                      status.cget("text"), win)))
        if empty:
            if packed:
                try:
                    listing.pack_forget()
                except Exception:  # noqa: BLE001
                    pass
                packed = False
            listing.set_items([], ())
        else:
            if not packed:
                listing.pack(fill="both", expand=True, before=reason)
                packed = True
            listing.relayout(items, keep, visible_rows=rows_visible,
                             text_budget=width - cols)
            bind_tips()
        win.binds_items = list(items)
        win._binds_size = (width, rows_visible * BIND_ROW_H + BIND_CHROME_H)
        win._binds_rows = rows_visible
        win._binds_scroll = scroll
        win._binds_empty = empty
        try:
            win.geometry(f"{width}x{win._binds_size[1]}")
        except tk.TclError:
            pass
        sync_ok()

    FlatButton(foot, "刷新", command=refresh, width=4, kind="outline",
               bg="bg", font_spec=ui_font(9)).pack(side="left")
    listing._on_change = sync_ok
    listing.set_items(items, selected)
    bind_tips()
    sync_ok()
    win.bind("<Escape>", cancel)
    win.protocol("WM_DELETE_WINDOW", cancel)
    win.binds_list = listing
    win.binds_ok_button = ok_btn
    win.binds_reason = reason
    win.binds_status = status
    win.binds_items = list(items)
    win.binds_refresh = refresh
    win.binds_confirm = confirm
    win.binds_cancel = cancel
    win.binds_esc = cancel
    win.binds_tip = tip
    win._binds_size = (width, rows_visible * BIND_ROW_H + BIND_CHROME_H)
    win._binds_rows = rows_visible
    win._binds_scroll = scroll
    win._binds_empty = empty
    if refresh_on_open:
        refresh()
    return win


def select_binds(parent: tk.Misc, items: list, selected=(), lister=None,
                 refresh_on_open: bool = False):
    win = build_bind_window(parent, items, selected, lister=lister,
                            refresh_on_open=refresh_on_open)
    width, height = win._binds_size
    _modal(win, width, height)
    chosen = getattr(win, "_result", None)
    if not chosen:
        return None
    return list(chosen), list(win.binds_items)
