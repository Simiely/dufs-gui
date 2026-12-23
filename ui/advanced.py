"""高级设置弹窗：沿用旧版卡片分组与可滚动容器，控件改为平面深色经典 tk。"""

from __future__ import annotations

import tkinter as tk

from core.config import RENDER_MODES

from .theme import (DARK, SPACE, apply_dark, enable_windows_dark_titlebar,
                    entry, fonts, label, option_menu, ui_font)
from .widgets import FlatButton, FlatCheckbutton, FlatScrollbar
from .winpos import center_on_parent


class AdvancedDialogMixin:
    def _open_advanced(self) -> None:
        """打开高级设置弹窗；已打开则置顶。"""
        if self.adv_win is not None and self.adv_win.winfo_exists():
            self.adv_win.lift()
            self.adv_win.focus_force()
            return

        c = DARK
        f = fonts()
        win = tk.Toplevel(self)
        win.title("高级设置")
        win.transient(self)
        win.withdraw()
        self.adv_win = win
        apply_dark(win)
        win.configure(bg=c["bg"])
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)

        wrap = tk.Frame(win, bg=c["bg"])
        wrap.grid(row=0, column=0, sticky="nsew")
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(0, weight=1)

        canvas = tk.Canvas(wrap, highlightthickness=0, borderwidth=0, bg=c["bg"])
        canvas.grid(row=0, column=0, sticky="nsew")
        self._adv_canvas = canvas
        sb = FlatScrollbar(wrap, orient="vertical", command=canvas.yview,
                           thickness=10, trough=c["bg"])
        sb.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=sb.set)

        outer = tk.Frame(canvas, bg=c["bg"])
        outer.columnconfigure(0, weight=1)
        content = tk.Frame(outer, bg=c["bg"])
        content.grid(row=0, column=0, sticky="nsew",
                     padx=SPACE["lg"], pady=SPACE["lg"])
        content.columnconfigure(0, weight=1)
        self._adv_outer = outer
        self._adv_content = content
        win_id = canvas.create_window((0, 0), window=outer, anchor="nw")

        def _sync_scroll(_e=None) -> None:
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
            except Exception:  # noqa: BLE001
                pass

        def _fit_width(e) -> None:
            try:
                canvas.itemconfigure(win_id, width=e.width)
            except Exception:  # noqa: BLE001
                pass

        outer.bind("<Configure>", _sync_scroll)
        content.bind("<Configure>", _sync_scroll)
        canvas.bind("<Configure>", _fit_width)

        def _wheel(e) -> None:
            try:
                canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
            except Exception:  # noqa: BLE001
                pass

        cards: list[tk.Frame] = []
        adv_widgets: list[tk.Widget] = []
        self._adv_widgets = adv_widgets

        def on_close() -> None:
            for w in list(adv_widgets):
                try:
                    self.config_widgets.remove(w)
                except ValueError:
                    pass
            self._adv_widgets = []
            self.adv_win = None
            self._adv_canvas = None
            self._adv_outer = None
            self._adv_content = None
            self.btn_adv_close = None
            try:
                win.grab_release()
            except Exception:  # noqa: BLE001
                pass
            win.destroy()

        def card(title: str) -> tk.Frame:
            panel = tk.Frame(content, bg=c["panel"], bd=0,
                             highlightthickness=1,
                             highlightbackground=c["border"])
            panel.grid(row=len(cards), column=0, sticky="ew",
                       pady=(0, SPACE["md"]))
            inner = tk.Frame(panel, bg=c["panel"], padx=SPACE["md"],
                             pady=SPACE["sm"])
            inner.pack(fill="both", expand=True)
            inner.columnconfigure(1, weight=1)
            label(inner, title, bg="panel", fg="fg",
                  font_spec=f["section"]).grid(
                row=0, column=0, columnspan=3, sticky="w",
                pady=(0, SPACE["sm"]))
            cards.append(inner)
            return inner

        def field(box: tk.Frame, row: int, text: str, var, browse=None,
                  show: str | None = None) -> tk.Entry:
            label(box, text, bg="panel", fg="muted").grid(
                row=row, column=0, sticky="w", pady=(SPACE["xs"], 0))
            ent = entry(box, textvariable=var, show=show, width=1)
            ent.grid(row=row, column=1, sticky="ew", padx=(SPACE["sm"], 0),
                     pady=(SPACE["xs"], 0), ipady=3)
            if browse is not None:
                FlatButton(box, "选择…", command=browse, width=5,
                           kind="outline", bg="panel", font_spec=ui_font(9),
                           padx=5, pady=4).grid(
                    row=row, column=2, padx=(SPACE["sm"], 0),
                    pady=(SPACE["xs"], 0))
            return ent

        def hint(box: tk.Frame, row: int, text: str) -> None:
            label(box, text, bg="panel", fg="muted", font_spec=f["caption"],
                  justify="left").grid(
                row=row, column=1, columnspan=2, sticky="w",
                padx=(SPACE["sm"], 0), pady=(SPACE["xs"], 0))

        # ---- 网页外观（浏览器标签页标题 / 图标）----
        box = card("网页外观（浏览器标签页）")
        label(box, "网页标题", bg="panel", fg="muted").grid(
            row=1, column=0, sticky="w", pady=(SPACE["xs"], 0))
        self.ent_web_title = entry(box, textvariable=self.v_web_title, width=1)
        self.ent_web_title.grid(row=1, column=1, sticky="ew",
                                padx=(SPACE["sm"], 0), pady=(SPACE["xs"], 0),
                                ipady=3)
        FlatButton(box, "应用", command=self._apply_web_meta, width=4,
                   kind="accent", bg="panel", font_spec=ui_font(9, "bold"),
                   padx=6, pady=4).grid(
            row=1, column=2, padx=(SPACE["sm"], 0), pady=(SPACE["xs"], 0))
        hint(box, 2, "留空使用 dufs 官方标题；最长 48 字符。"
                     "只改浏览器标签，不改 GUI 窗口标题")

        label(box, "站点图标", bg="panel", fg="muted").grid(
            row=3, column=0, sticky="w", pady=(SPACE["sm"], 0))
        fav_entry = entry(box, textvariable=self.v_favicon_path, width=1)
        fav_entry.configure(state="readonly")
        fav_entry.grid(row=3, column=1, sticky="ew", padx=(SPACE["sm"], 0),
                       pady=(SPACE["sm"], 0), ipady=3)
        fav_btns = tk.Frame(box, bg=c["panel"])
        fav_btns.grid(row=3, column=2, sticky="e", padx=(SPACE["sm"], 0),
                      pady=(SPACE["sm"], 0))
        FlatButton(fav_btns, "选择…", command=self._pick_favicon, width=5,
                   kind="outline", bg="panel", font_spec=ui_font(9),
                   padx=5, pady=4).pack(side="left")
        FlatButton(fav_btns, "默认", command=self._reset_favicon, width=4,
                   kind="outline", bg="panel", font_spec=ui_font(9),
                   padx=5, pady=4).pack(side="left", padx=(SPACE["xs"], 0))
        hint(box, 4, "选择 .ico 文件；留空使用 dufs 官方图标。"
                     "需勾选「网页美化界面」并在下次开启共享后生效")
        self.lbl_web_hint = label(box, "", bg="panel", fg="muted",
                                  font_spec=f["caption"])
        self.lbl_web_hint.grid(row=5, column=1, columnspan=2, sticky="w",
                               padx=(SPACE["sm"], 0), pady=(SPACE["xs"], 0))
        self.ent_web_title.bind("<Return>", lambda _e: self._apply_web_meta())

        # ---- 路径前缀 ----
        box = card("路径前缀")
        field(box, 1, "URL 前缀", self.v_prefix)
        hint(box, 2, "留空用 /；填 files 会变成 http://ip:端口/files/")

        # ---- 网页端能力 ----
        box = card("网页端能力")
        items = [
            (self.v_upload, "允许上传", "网页端可拖拽上传；关闭后为纯只读分享"),
            (self.v_delete, "允许删除", "网页端显示删除按钮并可删除文件/文件夹"),
            (self.v_search, "允许搜索", "网页端显示搜索框"),
            (self.v_archive, "打包下载", "文件夹可下载为 zip"),
            (self.v_symlink, "允许符号链接", "可访问指向共享目录之外的链接（有越权风险）"),
            (self.v_cors, "启用 CORS", "允许跨域访问，前端直连时需要"),
            (self.v_custom_ui, "网页美化界面", "替换 dufs 默认页面样式（不影响功能）"),
        ]
        for i, (var, text, desc) in enumerate(items):
            r = i + 1
            cb = FlatCheckbutton(
                box, text=text, variable=var, bg="panel",
                command=lambda v=var: self._on_perm_change(v, ""))
            cb.grid(row=r, column=0, sticky="w", pady=(SPACE["xs"], 0))
            label(box, desc, bg="panel", fg="muted",
                  font_spec=f["caption"]).grid(
                row=r, column=1, columnspan=2, sticky="w",
                padx=(SPACE["sm"], 0), pady=(SPACE["xs"], 0))
            self.config_widgets.append(cb)
            adv_widgets.append(cb)

        # ---- 文件与渲染 ----
        box = card("文件与渲染")
        field(box, 1, "隐藏规则", self.v_hidden)
        hint(box, 2, "逗号分隔，支持通配，如 .git,*.log,tmp")
        label(box, "渲染模式", bg="panel", fg="muted").grid(
            row=3, column=0, sticky="w", pady=(SPACE["sm"], 0))
        option_menu(box, self.v_render, list(RENDER_MODES), bg="panel",
                    width=20).grid(row=3, column=1, sticky="w",
                                   padx=(SPACE["sm"], 0),
                                   pady=(SPACE["sm"], 0))

        # ---- 运行日志 ----
        box = card("运行日志")
        cblog = FlatCheckbutton(box, text="同时保存日志到文件", bg="panel",
                                variable=self.v_savelog,
                                command=self._on_savelog_change)
        cblog.grid(row=1, column=0, columnspan=3, sticky="w",
                   pady=(SPACE["xs"], 0))
        self.config_widgets.append(cblog)
        adv_widgets.append(cblog)
        label(box, "日志文件", bg="panel", fg="muted").grid(
            row=2, column=0, sticky="w", pady=(SPACE["sm"], 0))
        entry(box, textvariable=self.v_logpath, width=1).grid(
            row=2, column=1, sticky="ew", padx=(SPACE["sm"], 0),
            pady=(SPACE["sm"], 0), ipady=3)
        FlatButton(box, "选择…", command=self._pick_log, width=5,
                   kind="outline", bg="panel", font_spec=ui_font(9),
                   padx=5, pady=4).grid(
            row=2, column=2, padx=(SPACE["sm"], 0), pady=(SPACE["sm"], 0))

        # ---- HTTPS ----
        box = card("HTTPS")
        field(box, 1, "证书", self.v_cert, self._pick_cert)
        field(box, 2, "私钥", self.v_key, self._pick_key)
        hint(box, 3, "两项都填才会启用 HTTPS；证书与私钥需匹配")

        # ---- 访问口令（可选）----
        box = card("访问口令（可选）")
        field(box, 1, "用户名", self.v_auth_user)
        self.ent_auth_pass = field(box, 2, "密码", self.v_auth_pass, show="*")
        hint(box, 3, "留空即为匿名访问（不鉴权）；填了就生效。"
                     "口令明文保存在配置文件中，跨公网共享请自行启用 HTTPS")

        # ---- 网页皮肤 ----
        box = card("网页皮肤")
        field(box, 1, "皮肤目录", self.v_assets_dir, self._pick_assets)
        hint(box, 2, "留空用内置皮肤；也可指向第三方皮肤包（须含 index.html）")

        # ---- dufs 程序 ----
        box = card("dufs 程序")
        label(box, "程序路径", bg="panel", fg="muted").grid(
            row=1, column=0, sticky="w", pady=(SPACE["xs"], 0))
        dufs_entry = entry(box, textvariable=self.v_dufs, width=1)
        dufs_entry.configure(state="readonly")
        dufs_entry.grid(row=1, column=1, sticky="ew", padx=(SPACE["sm"], 0),
                        pady=(SPACE["xs"], 0), ipady=3)
        FlatButton(box, "更换…", command=self._pick_dufs, width=5,
                   kind="outline", bg="panel", font_spec=ui_font(9),
                   padx=5, pady=4).grid(
            row=1, column=2, padx=(SPACE["sm"], 0), pady=(SPACE["xs"], 0))

        # 底部固定条：关闭按钮始终可见
        tk.Frame(win, bg=c["border"], height=1).grid(row=1, column=0,
                                                    sticky="ew")
        foot = tk.Frame(win, bg=c["bg"])
        foot.grid(row=2, column=0, sticky="ew", padx=SPACE["lg"],
                  pady=(SPACE["sm"], SPACE["md"]))
        foot.columnconfigure(0, weight=1)
        self.lbl_adv_hint = label(foot, "", bg="bg", fg="muted",
                                  font_spec=ui_font(9))
        self.lbl_adv_hint.grid(row=0, column=0, sticky="w")
        btn_close = FlatButton(foot, "关闭", command=on_close, width=6,
                               kind="outline", bg="bg", font_spec=ui_font(9),
                               padx=6, pady=4)
        btn_close.grid(row=0, column=1)
        self.btn_adv_close = btn_close
        self._refresh_adv_hint()

        win.protocol("WM_DELETE_WINDOW", on_close)
        snap = self.service.snapshot()
        if snap.busy or snap.fatal or self._pending_start or self._pending_stop:
            for cb in adv_widgets:
                try:
                    cb.configure(state="disabled")
                except Exception:  # noqa: BLE001
                    pass

        def _bind_wheel(w) -> None:
            try:
                w.bind("<MouseWheel>", _wheel)
                for child in w.winfo_children():
                    _bind_wheel(child)
            except Exception:  # noqa: BLE001
                pass

        _bind_wheel(outer)
        canvas.bind("<MouseWheel>", _wheel)

        try:
            sh = win.winfo_screenheight()
            sw = win.winfo_screenwidth()
        except Exception:  # noqa: BLE001
            sh, sw = 1080, 1920
        h = max(560, min(780, sh - 120))
        w = max(700, min(780, sw - 80))
        win.minsize(min(700, w), min(520, h))
        win.geometry(f"{w}x{h}")
        center_on_parent(win, self, w, h)
        _sync_scroll()

        win.deiconify()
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

    def _refresh_adv_hint(self) -> None:
        if self.service.snapshot().running:
            self.lbl_adv_hint.configure(
                text="服务运行中，此处修改将在停止后重新开启才生效")
        else:
            self.lbl_adv_hint.configure(text="修改会在下次开启共享时生效")
