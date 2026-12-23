"""主窗口布局：按旧版两栏卡片结构 1:1 搭骨架。

信息层级（固定深色、平面 1px 边框）：
  顶部：标题 + 右侧「开启共享 / 停止」
  左列：共享目录 → 共享地址（占满剩余高度）→ 配置方案 → 高级入口
  右列：服务状态（失败详情可折叠）→ 运行日志（占满剩余高度）

这里只搭控件，不处理启停、配置或进程；动作全部回调 Mixin 宿主方法。
"""

from __future__ import annotations

import tkinter as tk

from core import timing

from .addrlist import AddressList
from .bindlist import BindCheckList
from .theme import (DARK, SPACE, card_frame, entry, fonts, label, option_menu,
                    ui_font)
from .widgets import FlatButton, FlatScrollbar


class MainLayoutMixin:
    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        header = tk.Frame(self, bg=DARK["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=SPACE["xl"],
                    pady=(SPACE["lg"], SPACE["sm"]))
        header.columnconfigure(0, weight=1)
        label(header, "Dufs GUI", bg="bg", fg="fg",
              font_spec=fonts()["title"]).grid(row=0, column=0, sticky="w")
        actions = tk.Frame(header, bg=DARK["bg"])
        actions.grid(row=0, column=1, sticky="e", padx=(SPACE["md"], 0))
        self.btn_start = FlatButton(actions, "开启共享", command=self._start,
                                    width=7, kind="accent", bg="bg")
        self.btn_start.pack(side="left")
        self.btn_stop = FlatButton(actions, "停止", command=self._stop,
                                   width=5, kind="danger", bg="bg",
                                   state="disabled")
        self.btn_stop.pack(side="left", padx=(SPACE["sm"], 0))
        timing.mark("ui_header")

        self.body = tk.Frame(self, bg=DARK["bg"])
        self.body.grid(row=1, column=0, sticky="nsew", padx=SPACE["lg"],
                       pady=(0, SPACE["md"]))
        self.body.columnconfigure(0, weight=5, uniform="col")
        self.body.columnconfigure(1, weight=6, uniform="col")
        self.body.rowconfigure(0, weight=1)

        self.left_col = tk.Frame(self.body, bg=DARK["bg"])
        self.left_col.grid(row=0, column=0, sticky="nsew",
                           padx=(0, SPACE["sm"]))
        self.left_col.columnconfigure(0, weight=1)
        self.left_col.rowconfigure(1, weight=1)
        self.right_col = tk.Frame(self.body, bg=DARK["bg"])
        self.right_col.grid(row=0, column=1, sticky="nsew",
                            padx=(SPACE["sm"], 0))
        self.right_col.columnconfigure(0, weight=1)
        self.right_col.rowconfigure(1, weight=1)

        self._build_path_card(self.left_col, 0)
        self._build_net_card(self.left_col, 1)
        self._build_profile_card(self.left_col, 2)
        self._build_advanced_card(self.left_col, 3)
        timing.mark("ui_left")

        self._build_status_card(self.right_col, 0)
        self._build_log_card(self.right_col, 1)
        timing.mark("ui_right")

    def _card(self, parent: tk.Frame, row: int, title: str,
              fill: str = "ew", pady_bottom: int = SPACE["md"],
              expand: bool = False) -> tk.Frame:
        panel = card_frame(parent)
        panel.grid(row=row, column=0, sticky=fill, pady=(0, pady_bottom))
        content = tk.Frame(panel, bg=DARK["panel"], padx=SPACE["md"],
                           pady=SPACE["sm"])
        content.pack(fill="both", expand=True)
        if title:
            label(content, title, bg="panel", fg="fg",
                  font_spec=fonts()["section"]).grid(
                row=0, column=0, columnspan=6, sticky="w",
                pady=(0, SPACE["sm"]))
        return content

    def _build_path_card(self, parent: tk.Frame, row: int) -> None:
        box = self._card(parent, row, "共享目录")
        box.columnconfigure(1, weight=1)
        self.ent_path = entry(box, textvariable=self.v_path, width=1)
        self.ent_path.grid(row=1, column=0, columnspan=2, sticky="ew", ipady=3)
        self.btn_browse = FlatButton(
            box, "选择", command=self._browse_dir, width=4,
            kind="outline", bg="panel", font_spec=ui_font(9, "bold"),
            padx=6, pady=5)
        self.btn_browse.grid(row=1, column=2, padx=(SPACE["sm"], 0))
        self.btn_open_dir = FlatButton(
            box, "打开目录", command=self._open_share_dir, width=6,
            kind="outline", bg="panel", font_spec=ui_font(9, "bold"),
            padx=6, pady=5)
        self.btn_open_dir.grid(row=1, column=3, padx=(SPACE["sm"], 0))
        self.config_widgets += [self.ent_path, self.btn_browse]
        inner = box
        inner.bind("<Configure>", self._on_path_card_resize, add="+")

    def _on_path_card_resize(self, event) -> None:
        compact = event.width < 430
        if compact == getattr(self, "_path_compact", None):
            return
        self._path_compact = compact
        try:
            self.btn_open_dir.configure(text="目录" if compact else "打开目录",
                                        width=4 if compact else 6)
        except tk.TclError:
            pass

    def _build_net_card(self, parent: tk.Frame, row: int) -> None:
        box = self._card(parent, row, "", fill="nsew", expand=True,
                         pady_bottom=SPACE["md"])
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)

        head = tk.Frame(box, bg=DARK["panel"])
        head.grid(row=0, column=0, sticky="ew", pady=(0, SPACE["sm"]))
        head.columnconfigure(0, weight=1)
        label(head, "共享地址", bg="panel", fg="fg",
              font_spec=fonts()["section"]).grid(row=0, column=0, sticky="w")
        self.lbl_addr_count = label(head, "", bg="panel", fg="muted",
                                    font_spec=fonts()["caption"])
        self.lbl_addr_count.grid(row=0, column=1, sticky="e")

        self.addr_list = AddressList(
            box, bg=DARK["panel"], on_copy=self._copy_one_url,
            on_open=self._open_url, on_overflow=self._on_addr_overflow)
        self.addr_list.grid(row=1, column=0, sticky="nsew")

        bottom = tk.Frame(box, bg=DARK["panel"])
        bottom.grid(row=2, column=0, sticky="ew", pady=(SPACE["xs"], 0))
        bottom.columnconfigure(0, weight=1)
        self.aux_canvas = tk.Canvas(bottom, bg=DARK["panel"],
                                    highlightthickness=0, bd=0,
                                    width=120, height=24)
        self.aux_canvas.grid(row=0, column=0, sticky="ew")
        self.aux_canvas.bind("<Configure>",
                             lambda _e: self._render_aux_status())
        self.aux_canvas.bind("<Enter>", self._show_aux_tooltip)
        self.aux_canvas.bind("<Leave>", self._hide_aux_tooltip)
        self.btn_binds = FlatButton(
            bottom, "查看网卡", command=self._open_binds, width=7,
            kind="outline", bg="panel", font_spec=ui_font(8),
            padx=5, pady=2)
        self.btn_binds.grid(row=0, column=1, sticky="e",
                            padx=(SPACE["sm"], 0))

        self.bindlist = BindCheckList(box, on_change=self._on_binds_change,
                                      headless=True)

        port_row = tk.Frame(box, bg=DARK["panel"])
        port_row.grid(row=3, column=0, sticky="ew", pady=(SPACE["sm"], 0))
        label(port_row, "端口", bg="panel", fg="muted").pack(
            side="left", padx=(0, SPACE["sm"]))
        self.ent_port = entry(port_row, textvariable=self.v_port, width=6)
        self.ent_port.pack(side="left", ipady=3)
        self.btn_port = FlatButton(
            port_row, "检测", command=self._check_port, width=4,
            kind="outline", bg="panel", font_spec=ui_font(9),
            padx=6, pady=4)
        self.btn_port.pack(side="left", padx=(SPACE["sm"], 0))
        label(port_row, "多个网卡共用同一端口", bg="panel", fg="muted",
              font_spec=fonts()["caption"]).pack(
            side="left", padx=(SPACE["md"], 0))

        self.config_widgets += [self.bindlist, self.ent_port, self.btn_port,
                                self.btn_binds]

    def _build_profile_card(self, parent: tk.Frame, row: int) -> None:
        box = self._card(parent, row, "配置方案")
        label(box, "方案", bg="panel", fg="muted").grid(
            row=1, column=0, sticky="w")
        self.cmb_profile = option_menu(box, self.v_profile, [],
                                       command=lambda _v=None: self._switch_profile(),
                                       width=16, bg="panel")
        self.cmb_profile.grid(row=1, column=1, sticky="ew",
                              padx=(SPACE["sm"], SPACE["sm"]))
        btns = tk.Frame(box, bg=DARK["panel"])
        btns.grid(row=1, column=2, sticky="e")
        FlatButton(btns, "保存", command=self._save_profile, width=4,
                   kind="outline", bg="panel", font_spec=ui_font(9),
                   padx=6, pady=4).pack(side="left", padx=(0, SPACE["xs"]))
        FlatButton(btns, "删除", command=self._delete_profile, width=4,
                   kind="outline", bg="panel", font_spec=ui_font(9),
                   padx=6, pady=4).pack(side="left")
        self.config_widgets += [self.cmb_profile]

    def _build_advanced_card(self, parent: tk.Frame, row: int) -> None:
        box = self._card(parent, row, "", pady_bottom=0)
        box.columnconfigure(1, weight=1)
        self.btn_adv = FlatButton(
            box, "高级设置…", command=self._open_advanced, width=8,
            kind="outline", bg="panel", font_spec=ui_font(9),
            padx=6, pady=4)
        self.btn_adv.grid(row=0, column=0, sticky="w")
        label(box, "路径前缀、网页能力、口令、皮肤、dufs 程序",
              bg="panel", fg="muted", font_spec=fonts()["caption"]).grid(
            row=0, column=1, sticky="w", padx=(SPACE["md"], 0))

    def _build_status_card(self, parent: tk.Frame, row: int) -> None:
        box = self._card(parent, row, "服务状态", pady_bottom=SPACE["md"])
        box.columnconfigure(1, weight=1)
        self.dot = tk.Label(box, text="●", font=ui_font(12),
                            bg=DARK["panel"], fg=DARK["muted"], bd=0,
                            highlightthickness=0)
        self.dot.grid(row=1, column=0, sticky="nw", padx=(0, SPACE["sm"]))
        self.lbl_status = label(box, textvariable=self.v_status,
                                bg="panel", fg="fg",
                                font_spec=ui_font(11, "bold"))
        self.lbl_status.grid(row=1, column=1, columnspan=2, sticky="w")

        self.status_rows_host = tk.Frame(box, bg=DARK["panel"])
        self.status_rows_host.grid(row=2, column=0, columnspan=3, sticky="ew",
                                   pady=(SPACE["xs"], 0))
        self.status_rows_host.columnconfigure(0, weight=1)

        self.detail_holder = tk.Frame(box, bg=DARK["panel"])
        self.detail_holder.grid(row=3, column=0, columnspan=3, sticky="ew",
                                pady=(SPACE["sm"], 0))
        self.detail_holder.columnconfigure(0, weight=1)
        dhead = tk.Frame(self.detail_holder, bg=DARK["panel"])
        dhead.grid(row=0, column=0, sticky="ew")
        dhead.columnconfigure(0, weight=1)
        self.lbl_detail_title = label(
            dhead, "启动失败详情", bg="panel", fg="danger",
            font_spec=ui_font(9, "bold"), anchor="w")
        self.lbl_detail_title.grid(row=0, column=0, sticky="w")
        self.btn_detail_toggle = FlatButton(
            dhead, "展开", command=self._toggle_detail, width=4,
            kind="outline", bg="panel", font_spec=ui_font(8),
            padx=5, pady=2)
        self.btn_detail_toggle.grid(row=0, column=1, sticky="e")
        self.detail_body = tk.Frame(self.detail_holder, bg=DARK["panel"])
        self.detail_body.grid(row=1, column=0, sticky="ew",
                              pady=(SPACE["xs"], 0))
        self.detail_body.columnconfigure(0, weight=1)
        surface = tk.Frame(self.detail_body, bg=DARK["well"])
        surface.grid(row=0, column=0, sticky="ew")
        surface.columnconfigure(0, weight=1)
        surface.rowconfigure(0, weight=1)
        self.detail_text = tk.Text(
            surface, height=3, width=1, wrap="word", relief="flat",
            borderwidth=0, font=fonts()["caption"], bg=DARK["well"],
            fg="#e5e5e7", insertbackground=DARK["fg"],
            selectbackground=DARK["accent"],
            selectforeground=DARK["accent_fg"],
            padx=SPACE["sm"], pady=SPACE["xs"], highlightthickness=0)
        self.detail_text.grid(row=0, column=0, sticky="nsew")
        self.detail_text.configure(state="disabled")
        self.detail_vsb = FlatScrollbar(
            surface, orient="vertical", command=self.detail_text.yview,
            thickness=8, trough=DARK["well"])
        self.detail_vsb.grid(row=0, column=1, sticky="ns")
        self.detail_vsb.grid_remove()
        self.detail_text.configure(yscrollcommand=self.detail_vsb.set)
        self.detail_holder.grid_remove()
        self.detail_expanded = True

    def _build_log_card(self, parent: tk.Frame, row: int) -> None:
        box = self._card(parent, row, "", fill="nsew", pady_bottom=0,
                         expand=True)
        box.rowconfigure(1, weight=1)
        box.columnconfigure(0, weight=1)

        head = tk.Frame(box, bg=DARK["panel"])
        head.grid(row=0, column=0, sticky="ew", pady=(0, SPACE["sm"]))
        head.columnconfigure(0, weight=1)
        label(head, "运行日志", bg="panel", fg="fg",
              font_spec=fonts()["section"]).grid(row=0, column=0, sticky="w")
        FlatButton(head, "清空", command=self._clear_log, width=4,
                   kind="outline", bg="panel", font_spec=ui_font(8),
                   padx=5, pady=2).grid(row=0, column=1, padx=(0, SPACE["xs"]))
        FlatButton(head, "导出…", command=self._export_log, width=5,
                   kind="outline", bg="panel", font_spec=ui_font(8),
                   padx=5, pady=2).grid(row=0, column=2)

        well = tk.Frame(box, bg=DARK["well"])
        well.grid(row=1, column=0, sticky="nsew")
        well.columnconfigure(0, weight=1)
        well.rowconfigure(0, weight=1)
        self.log_text = tk.Text(
            well, height=10, width=1, wrap="none", relief="flat",
            font=fonts()["mono"], borderwidth=0, bg=DARK["well"],
            fg="#e5e5e7", insertbackground=DARK["fg"],
            selectbackground=DARK["accent"],
            selectforeground=DARK["accent_fg"],
            padx=SPACE["xs"], pady=SPACE["xs"], highlightthickness=0)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_vsb = FlatScrollbar(well, orient="vertical",
                                     command=self.log_text.yview,
                                     thickness=10, trough=DARK["well"])
        self.log_vsb.grid(row=0, column=1, sticky="ns")
        self.log_hsb = FlatScrollbar(well, orient="horizontal",
                                     command=self.log_text.xview,
                                     thickness=10, trough=DARK["well"])
        self.log_hsb.grid(row=1, column=0, sticky="ew")
        self.log_text.configure(yscrollcommand=self.log_vsb.set,
                                xscrollcommand=self.log_hsb.set)
        self.log_text.configure(state="disabled")
