"""Dufs GUI 主界面（最原始的经典 tkinter 控件，仅作功能外壳）。

界面只负责收集表单、展示 Service 快照与日志、转发按钮动作；
启停编排、健康检查、事件队列都在 core/service.py。
"""

from __future__ import annotations

import os
import subprocess
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

from core import APP_VERSION, dufsbin, timing
from core.config import RENDER_MODES, AppConfig, ServerConfig, load_config, save_config
from core.dufsbin import app_data_dir
from core.events import (ErrorOccurred, Log, StartFinished, StateChanged,
                         Stopped)
from core.netif import apply_saved, default_binds, list_interfaces
from core.netutil import clear_local_ips_cache, find_free_port, port_in_use
from core.service import (SERVICE_STATUS_TEXT, Hooks, Service, ServiceStatus)

#: 日志区保留的最大行数；超出后按 TRIM_CHUNK 批量裁剪，避免每行都删一次
MAX_LOG_LINES = 2000
TRIM_CHUNK = 400


def normalize_share_path(raw: str) -> Path:
    """把配置里的共享路径转成绝对路径：展开 ~，保留 UNC，相对路径按 cwd。"""
    path = Path(raw.strip()).expanduser()
    return path if path.is_absolute() else (Path.cwd() / path).resolve()


def share_dir_action(raw: str) -> tuple[str, Path | None, str]:
    """「打开目录」的前置判断：返回 (动作, 目标, 提示)。

    动作为 ``dir`` / ``file``（打开父目录并选中）/ ``missing`` / ``empty``。
    """
    text = (raw or "").strip()
    if not text:
        return "empty", None, "尚未配置共享目录，请先选择或填写目录。"
    try:
        path = normalize_share_path(text)
        if not path.exists():
            return "missing", path, f"共享目录不存在：{path}"
        if path.is_file():
            return "file", path, ""
    except (OSError, ValueError, RuntimeError):
        return "missing", None, f"路径无效：{text}"
    return "dir", path, ""


class PlainGui(tk.Tk):
    def __init__(self) -> None:
        timing.mark("app_init")
        super().__init__()
        timing.mark("tk_root")
        self.app_cfg: AppConfig = load_config()
        timing.mark("config_loaded")
        self.title("Dufs GUI")
        self.geometry("1000x720")
        self.minsize(840, 600)
        try:
            self.iconbitmap(default=str(dufsbin.resource_dir() / "assets" / "app.ico"))
        except Exception:  # noqa: BLE001 - 图标缺失不应阻断启动
            pass

        self.service = Service()
        timing.mark("runtime_located")
        self._bind_items: list = []
        self._url_rows: list[tuple[str, str, str]] = []
        self._closing = False
        self._drain_after_id = None
        self._pending_start = False
        self._pending_stop = False
        self._runtime_shown: tuple[str, str] | None = None
        self._log_lines = 0
        self._log_scroll_pending = False
        self._preview_suspended = False
        self.config_widgets: list[tk.Widget] = []

        self._build_vars()
        timing.mark("vars_ready")
        self._build_ui()
        timing.mark("ui_built")
        self._log(f"Dufs GUI v{APP_VERSION}")
        timing.mark("restore_start")
        self._restore()
        timing.mark("state_restored")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._schedule_drain()
        timing.mark("ui_ready")

    # ---------------- 变量与配置映射 ----------------
    def _build_vars(self) -> None:
        self.v_path = tk.StringVar(value="")
        self.v_port = tk.StringVar(value="5000")
        self._port_fallback = ServerConfig().port
        self.v_prefix = tk.StringVar(value="")
        self.v_upload = tk.BooleanVar(value=True)
        self.v_delete = tk.BooleanVar(value=False)
        self.v_search = tk.BooleanVar(value=True)
        self.v_archive = tk.BooleanVar(value=True)
        self.v_symlink = tk.BooleanVar(value=False)
        self.v_cors = tk.BooleanVar(value=False)
        self.v_custom_ui = tk.BooleanVar(value=True)
        self.v_assets_dir = tk.StringVar(value="")
        self.v_web_title = tk.StringVar(value="")
        self.v_favicon_path = tk.StringVar(value="")
        self.v_hidden = tk.StringVar(value="")
        self.v_render = tk.StringVar(value="自动列表（默认）")
        self.v_savelog = tk.BooleanVar(value=False)
        self.v_logpath = tk.StringVar(value="")
        self.v_cert = tk.StringVar(value="")
        self.v_key = tk.StringVar(value="")
        self.v_auth_user = tk.StringVar(value="")
        self.v_auth_pass = tk.StringVar(value="")
        self.v_dufs = tk.StringVar(value="")
        self.v_status = tk.StringVar(value="未启动")
        for v in (self.v_path, self.v_port, self.v_prefix):
            v.trace_add("write", lambda *_: self._refresh_preview())

    def port_from_form(self) -> tuple[int | None, str]:
        raw = str(self.v_port.get() or "").strip()
        if not raw:
            return None, "端口不能为空"
        try:
            port = int(raw)
        except ValueError:
            return None, "端口必须是 1-65535 的整数"
        if not 1 <= port <= 65535:
            return None, "端口需在 1-65535 之间"
        self._port_fallback = port
        return port, ""

    def selected_binds(self) -> list[str]:
        try:
            picked = self.lb_binds.curselection()
        except tk.TclError:
            return []
        out = []
        for i in picked:
            item = self._bind_items[i]
            if item.bindable and item.address:
                out.append(item.address)
        return out

    def _current_labels(self) -> dict[str, str]:
        return {item.address: item.display_name for item in self._bind_items if item.address}

    def current_config(self) -> ServerConfig:
        port, _ = self.port_from_form()
        binds = self.selected_binds()
        return ServerConfig(
            share_path=self.v_path.get().strip(),
            bind=binds[0] if binds else "",
            binds=list(binds),
            port=port if port is not None else self._port_fallback,
            path_prefix=self.v_prefix.get().strip(),
            allow_upload=self.v_upload.get(),
            allow_delete=self.v_delete.get(),
            allow_search=self.v_search.get(),
            allow_archive=self.v_archive.get(),
            allow_symlink=self.v_symlink.get(),
            enable_cors=self.v_cors.get(),
            custom_ui=self.v_custom_ui.get(),
            assets_dir=self.v_assets_dir.get(),
            web_title=self.v_web_title.get(),
            favicon_path=self.v_favicon_path.get().strip(),
            hidden=self.v_hidden.get().strip(),
            render_mode=self.v_render.get(),
            save_log=self.v_savelog.get(),
            log_path=self.v_logpath.get().strip(),
            tls_cert=self.v_cert.get().strip(),
            tls_key=self.v_key.get().strip(),
            auth_user=self.v_auth_user.get().strip(),
            auth_pass=self.v_auth_pass.get(),
        )

    def load_to_form(self, cfg: ServerConfig) -> None:
        self._preview_suspended = True
        try:
            self.v_path.set(cfg.share_path)
            self.v_port.set(str(cfg.port))
            if 1 <= cfg.port <= 65535:
                self._port_fallback = cfg.port
            self.v_prefix.set(cfg.path_prefix)
            self.v_upload.set(cfg.allow_upload)
            self.v_delete.set(cfg.allow_delete)
            self.v_search.set(cfg.allow_search)
            self.v_archive.set(cfg.allow_archive)
            self.v_symlink.set(cfg.allow_symlink)
            self.v_cors.set(cfg.enable_cors)
            self.v_custom_ui.set(cfg.custom_ui)
            self.v_assets_dir.set(cfg.assets_dir)
            self.v_web_title.set(cfg.web_title)
            self.v_favicon_path.set(cfg.favicon_path)
            self.v_hidden.set(cfg.hidden)
            self.v_render.set(cfg.render_mode)
            self.v_savelog.set(cfg.save_log)
            self.v_logpath.set(cfg.log_path)
            self.v_cert.set(cfg.tls_cert)
            self.v_key.set(cfg.tls_key)
            self.v_auth_user.set(cfg.auth_user)
            self.v_auth_pass.set(cfg.auth_pass)
        finally:
            self._preview_suspended = False
            self._refresh_preview()

    def _save(self) -> None:
        self.app_cfg.current_config = self.current_config().to_dict()
        try:
            save_config(self.app_cfg)
        except OSError as e:
            self._log(f"配置保存失败：{e}")

    # ---------------- 界面 ----------------
    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        header = tk.Frame(self, padx=8, pady=8)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.btn_start = tk.Button(header, text="开启共享", command=self._start)
        self.btn_start.pack(side="left")
        self.btn_stop = tk.Button(header, text="停止", command=self._stop, state="disabled")
        self.btn_stop.pack(side="left", padx=(6, 0))
        tk.Label(header, textvariable=self.v_status).pack(side="left", padx=(12, 0))

        left = tk.Frame(self)
        left.grid(row=1, column=0, sticky="nsew", padx=(8, 4), pady=(0, 4))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        tabs = tk.Frame(left)
        tabs.grid(row=0, column=0, sticky="w")
        self._btn_tab_basic = tk.Button(
            tabs, text="基础", relief="sunken",
            command=lambda: self._show_tab("basic"))
        self._btn_tab_basic.pack(side="left")
        self._btn_tab_adv = tk.Button(
            tabs, text="高级", relief="raised",
            command=lambda: self._show_tab("adv"))
        self._btn_tab_adv.pack(side="left")
        self._tab_basic = tk.Frame(left, padx=8, pady=8)
        self._tab_adv = tk.Frame(left, padx=8, pady=8)
        self._tab_basic.grid(row=1, column=0, sticky="nsew")
        self._tab_adv.grid(row=1, column=0, sticky="nsew")
        self._build_basic_tab(self._tab_basic)
        self._build_adv_tab(self._tab_adv)
        self._show_tab("basic")
        self._build_right_panel()
        self._build_log_panel()

    def _show_tab(self, name: str) -> None:
        """经典 tk 没有 Notebook，手动用按钮切换两层 Frame（零主题开销）。"""
        if name == "adv":
            self._tab_adv.tkraise()
            self._btn_tab_adv.configure(relief="sunken")
            self._btn_tab_basic.configure(relief="raised")
        else:
            self._tab_basic.tkraise()
            self._btn_tab_basic.configure(relief="sunken")
            self._btn_tab_adv.configure(relief="raised")

    def _build_basic_tab(self, parent: tk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        tk.Label(parent, text="共享目录").grid(row=0, column=0, sticky="w")
        ent_path = tk.Entry(parent, textvariable=self.v_path)
        ent_path.grid(row=0, column=1, sticky="ew", padx=4)
        btn_browse = tk.Button(parent, text="选择", command=self._browse_dir)
        btn_browse.grid(row=0, column=2)
        btn_open = tk.Button(parent, text="打开目录", command=self._open_share_dir)
        btn_open.grid(row=0, column=3, padx=(4, 0))

        tk.Label(parent, text="共享网卡").grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        lb = tk.Listbox(parent, height=8, selectmode="extended", exportselection=False)
        lb.grid(row=2, column=0, columnspan=4, sticky="nsew")
        lb.bind("<<ListboxSelect>>", lambda _e: self._refresh_preview())
        self.lb_binds = lb
        parent.rowconfigure(2, weight=1)
        btn_refresh = tk.Button(parent, text="刷新网卡", command=self._refresh_binds)
        btn_refresh.grid(row=3, column=0, sticky="w", pady=(4, 0))

        port_row = tk.Frame(parent)
        port_row.grid(row=4, column=0, columnspan=4, sticky="w", pady=(8, 0))
        tk.Label(port_row, text="端口").pack(side="left")
        ent_port = tk.Entry(port_row, textvariable=self.v_port, width=8)
        ent_port.pack(side="left", padx=(4, 0))
        btn_port = tk.Button(port_row, text="检测", command=self._check_port)
        btn_port.pack(side="left", padx=(4, 0))

        opts = tk.Frame(parent)
        opts.grid(row=5, column=0, columnspan=4, sticky="w", pady=(8, 0))
        boxes = []
        for text, var in (("允许上传", self.v_upload), ("允许删除", self.v_delete),
                          ("允许搜索", self.v_search), ("允许归档下载", self.v_archive),
                          ("允许符号链接", self.v_symlink), ("启用 CORS", self.v_cors),
                          ("网页美化界面", self.v_custom_ui)):
            cb = tk.Checkbutton(opts, text=text, variable=var)
            cb.pack(side="left", padx=(0, 10))
            boxes.append(cb)
        cb_log = tk.Checkbutton(opts, text="保存访问日志", variable=self.v_savelog,
                                command=self._on_savelog_change)
        cb_log.pack(side="left")
        boxes.append(cb_log)

        self.config_widgets += [ent_path, btn_browse, lb, btn_refresh, ent_port,
                                btn_port, *boxes]

    def _adv_row(self, parent: tk.Frame, row: int, label: str, var: tk.StringVar,
                 button_text: str = "", command=None, show: str = "") -> tk.Entry:
        tk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2)
        ent = tk.Entry(parent, textvariable=var, show=show)
        ent.grid(row=row, column=1, sticky="ew", padx=4, pady=2)
        if button_text:
            btn = tk.Button(parent, text=button_text, command=command)
            btn.grid(row=row, column=2, pady=2)
            self.config_widgets.append(btn)
        self.config_widgets.append(ent)
        return ent

    def _build_adv_tab(self, parent: tk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        self._adv_row(parent, 0, "路径前缀", self.v_prefix)
        self._adv_row(parent, 1, "认证用户", self.v_auth_user)
        self._adv_row(parent, 2, "认证密码", self.v_auth_pass, show="*")
        tk.Label(parent, text="渲染模式").grid(row=3, column=0, sticky="w", pady=2)
        opt = tk.OptionMenu(parent, self.v_render, *RENDER_MODES)
        opt.grid(row=3, column=1, sticky="ew", padx=4, pady=2)
        self.config_widgets.append(opt)
        self._adv_row(parent, 4, "隐藏路径", self.v_hidden)
        self._adv_row(parent, 5, "网页标题", self.v_web_title)
        self._adv_row(parent, 6, "站点图标", self.v_favicon_path, "选择", self._pick_favicon)
        self._adv_row(parent, 7, "皮肤目录", self.v_assets_dir, "选择", self._pick_assets)
        self._adv_row(parent, 8, "访问日志路径", self.v_logpath, "选择", self._pick_log)
        self._adv_row(parent, 9, "TLS 证书", self.v_cert, "选择", self._pick_cert)
        self._adv_row(parent, 10, "TLS 私钥", self.v_key, "选择", self._pick_key)
        self._adv_row(parent, 11, "dufs 程序", self.v_dufs, "选择", self._pick_dufs)

    def _build_right_panel(self) -> None:
        right = tk.Frame(self, padx=4, pady=4)
        right.grid(row=1, column=1, sticky="nsew", padx=(0, 8), pady=(0, 4))
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        right.rowconfigure(4, weight=1)

        tk.Label(right, text="访问地址").grid(row=0, column=0, sticky="w")
        self.lb_urls = tk.Listbox(right, height=6, exportselection=False)
        self.lb_urls.grid(row=1, column=0, sticky="nsew")
        url_btns = tk.Frame(right)
        url_btns.grid(row=2, column=0, sticky="w", pady=(4, 0))
        tk.Button(url_btns, text="复制", command=self._copy_url).pack(side="left")
        tk.Button(url_btns, text="打开", command=self._open_url).pack(side="left", padx=(4, 0))
        self.lbl_url_hint = tk.Label(right, text="")
        self.lbl_url_hint.grid(row=3, column=0, sticky="w", pady=(2, 4))

        tk.Label(right, text="失败详情").grid(row=4, column=0, sticky="nw")
        self.detail_text = tk.Text(right, height=6, wrap="word", state="disabled")
        self.detail_text.grid(row=5, column=0, sticky="nsew")

    def _build_log_panel(self) -> None:
        box = tk.Frame(self, padx=8, pady=8)
        box.grid(row=2, column=0, columnspan=2, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        head = tk.Frame(box)
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        tk.Label(head, text="运行日志").pack(side="left")
        tk.Button(head, text="导出…", command=self._export_log).pack(side="right")
        tk.Button(head, text="清空", command=self._clear_log).pack(side="right", padx=(0, 4))
        self.log_text = tk.Text(box, height=10, wrap="none", font="TkFixedFont",
                                state="disabled")
        self.log_text.grid(row=1, column=0, sticky="nsew")
        vsb = tk.Scrollbar(box, orient="vertical", command=self.log_text.yview)
        vsb.grid(row=1, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=vsb.set)

    # ---------------- 恢复配置 ----------------
    def _apply_saved_binds(self, binds: list[str]) -> None:
        selected, invalid = apply_saved(binds, self._bind_items)
        self._set_bind_selection(selected)
        if invalid:
            self._log("以下监听地址已失效，已自动回退：" + "、".join(invalid))

    def _set_bind_selection(self, selected: list[str]) -> None:
        chosen = set(selected)
        self.lb_binds.selection_clear(0, "end")
        for i, item in enumerate(self._bind_items):
            if item.bindable and item.address in chosen:
                self.lb_binds.selection_set(i)

    def _fill_binds(self, items: list, selected: list[str]) -> None:
        self._bind_items = list(items)
        self.lb_binds.delete(0, "end")
        for item in self._bind_items:
            name = f"  {item.display_name}" if item.display_name else ""
            self.lb_binds.insert("end", f"{item.address}{name}")
        self._set_bind_selection(selected)

    def _restore(self) -> None:
        if self.app_cfg.notice:
            self._log(f"配置：{self.app_cfg.notice}")
        items = list_interfaces()
        timing.mark("netif_listed")
        self._fill_binds(items, [])
        timing.mark("bindlist_items")
        raw = dict(self.app_cfg.current_config or {})
        cfg = ServerConfig.from_dict(raw)
        self.load_to_form(cfg)
        timing.mark("form_loaded")
        if raw.get("bind") or raw.get("binds"):
            self._apply_saved_binds(cfg.effective_binds())
        else:
            self._set_bind_selection(default_binds(self._bind_items))
        self._render()

    def _refresh_binds(self) -> None:
        if self.service.active:
            return
        before = [item.address for item in self._bind_items]
        selected = self.selected_binds()
        clear_local_ips_cache()
        items = list_interfaces()
        self._fill_binds(items, selected)
        if [item.address for item in items] != before:
            self._log(f"网卡列表已刷新：{len(items)} 个地址")
        self._refresh_preview()

    # ---------------- 预览与状态渲染 ----------------
    def _active_states(self) -> list:
        snap = self.service.snapshot()
        return [st for st in snap.states if (st.bind or "").strip() and st.live]

    def _address_rows(self) -> list[tuple[str, str, str]]:
        states = self._active_states()
        if states:
            return [(st.url, st.display, st.status_text) for st in states if st.url]
        cfg = self.current_config()
        if not cfg.share_path:
            return []
        if self.port_from_form()[1]:
            return []
        labels = self._current_labels()
        return [(cfg.url(bind=bind), labels.get(bind, bind), "预览")
                for bind in cfg.effective_binds()]

    def _addr_empty_hint(self) -> str:
        cfg = self.current_config()
        if not cfg.share_path:
            return "尚未选择共享地址"
        _, err = self.port_from_form()
        if err:
            return f"{err}，改好后显示访问地址"
        if not cfg.effective_binds():
            return "尚未选择共享网卡"
        return "尚未选择共享地址"

    def _refresh_preview(self) -> None:
        if self._preview_suspended:
            return
        self._render_urls()

    def _render_urls(self) -> None:
        rows = self._address_rows()
        self._url_rows = rows
        self.lb_urls.delete(0, "end")
        if rows:
            for url, label, status in rows:
                self.lb_urls.insert("end", f"{url}    [{status}] {label}")
            self.lbl_url_hint.configure(text="")
        else:
            self.lbl_url_hint.configure(text=self._addr_empty_hint())

    def _set_config_enabled(self, enabled: bool) -> None:
        for w in self.config_widgets:
            try:
                w.configure(state="normal" if enabled else "disabled")
            except tk.TclError:
                pass

    def _sync_runtime(self, snap) -> None:
        """工作线程定位/更换 dufs 后，把路径与版本同步到界面并记一次日志。"""
        if not snap.runtime_checked:
            return
        key = (snap.runtime_path, snap.runtime_version)
        if key == self._runtime_shown:
            return
        first = self._runtime_shown is None
        self._runtime_shown = key
        if snap.runtime_path:
            self.v_dufs.set(snap.runtime_path)
            if first:
                ver = f"（{snap.runtime_version}）" if snap.runtime_version else ""
                self._log(f"dufs 就绪：{snap.runtime_path}{ver}")
        elif first:
            self._log("未找到 dufs 可执行文件，请手动选择，"
                      "或运行 tools/fetch_dufs.py 下载")

    def _render(self) -> None:
        snap = self.service.snapshot()
        if snap.starting:
            self._pending_start = False
        if snap.stopping:
            self._pending_stop = False
        busy = bool(snap.busy or snap.fatal or self._pending_start
                    or self._pending_stop)
        if self._pending_stop:
            text = SERVICE_STATUS_TEXT[ServiceStatus.STOPPING]
        elif self._pending_start:
            text = SERVICE_STATUS_TEXT[ServiceStatus.STARTING]
        else:
            text = snap.status_text
        self.v_status.set(text)
        self.btn_start.configure(state="disabled" if busy else "normal")
        can_stop = (not snap.fatal and not snap.stopping and not self._pending_stop
                    and (self._pending_start or snap.starting
                         or (snap.running and not self._pending_start)))
        self.btn_stop.configure(state="normal" if can_stop else "disabled")
        self._set_config_enabled(not busy)
        self._render_urls()
        self._sync_runtime(snap)
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        if snap.failures_text:
            self.detail_text.insert("1.0", snap.failures_text)
        self.detail_text.configure(state="disabled")

    # ---------------- 按钮动作 ----------------
    def _confirm(self, title: str, message: str, ok_text: str, destructive: bool) -> bool:
        return bool(messagebox.askyesno(title, message, parent=self))

    def _error(self, title: str, message: str) -> None:
        messagebox.showerror(title, message, parent=self)

    def _hooks(self) -> Hooks:
        return Hooks(confirm=self._confirm, error=self._error,
                     pick_dufs=self._choose_dufs_path)

    def _start(self) -> None:
        cfg = self.current_config()
        _, port_err = self.port_from_form()
        if self.service.request_start(cfg, self._current_labels(),
                                      port_error=port_err, hooks=self._hooks()):
            self._pending_start = True
        self._render()

    def _stop(self) -> None:
        if self.service.request_stop():
            self._pending_stop = True
        self._render()

    def _browse_dir(self) -> None:
        initial = self.v_path.get() or str(Path.home())
        d = filedialog.askdirectory(initialdir=initial, title="选择要共享的目录")
        if d:
            self.v_path.set(d)

    def _check_port(self) -> None:
        port, err = self.port_from_form()
        if err:
            messagebox.showwarning("端口无效", err, parent=self)
            return
        cfg = self.current_config()
        binds = cfg.effective_binds()
        if not binds:
            messagebox.showwarning("未选择网卡", "请先勾选至少一个共享网卡。", parent=self)
            return
        occupied = [b for b in binds if port_in_use(port, cfg.check_host(b))]
        if not occupied:
            messagebox.showinfo("端口可用", f"端口 {port} 在所有已选地址上均可用", parent=self)
            return
        free = find_free_port(port, cfg.check_host(occupied[0]))
        if messagebox.askyesno(
                "端口已被占用",
                f"端口 {port} 在以下地址上已被占用：\n" + "\n".join(occupied)
                + f"\n\n是否改用 {free}？", parent=self):
            self.v_port.set(str(free))
            self._log(f"端口 {port} 被占用，已切换到 {free}")

    def _on_savelog_change(self) -> None:
        if self.v_savelog.get() and not self.v_logpath.get().strip():
            self.v_logpath.set(str(app_data_dir() / "dufs-access.log"))

    def _pick_file(self, title: str, var: tk.StringVar, types) -> None:
        p = filedialog.askopenfilename(title=title, filetypes=types, parent=self)
        if p:
            var.set(p)

    def _pick_favicon(self) -> None:
        self._pick_file("选择站点图标（favicon）", self.v_favicon_path,
                        [("图标", "*.ico"), ("所有文件", "*.*")])

    def _pick_cert(self) -> None:
        self._pick_file("选择证书文件", self.v_cert,
                        [("证书", "*.crt *.pem"), ("所有文件", "*.*")])

    def _pick_key(self) -> None:
        self._pick_file("选择私钥文件", self.v_key,
                        [("私钥", "*.key *.pem"), ("所有文件", "*.*")])

    def _pick_log(self) -> None:
        p = filedialog.asksaveasfilename(defaultextension=".log",
                                         initialfile="dufs-access.log", parent=self)
        if p:
            self.v_logpath.set(p)

    def _pick_assets(self) -> None:
        d = filedialog.askdirectory(title="选择网页皮肤目录（须含 index.html）", parent=self)
        if not d:
            return
        ok, msg = dufsbin.validate_assets_dir(d)
        if not ok:
            messagebox.showerror("皮肤目录无效", msg, parent=self)
            return
        self.v_assets_dir.set(d)

    def _choose_dufs_path(self) -> str:
        return filedialog.askopenfilename(
            title="选择 dufs 可执行文件",
            filetypes=[("可执行文件", "*.exe;dufs"), ("所有文件", "*.*")],
            parent=self) or ""

    def _pick_dufs(self) -> None:
        p = self._choose_dufs_path()
        if p:
            self.service.request_adopt(p)

    def _selected_url(self) -> str:
        picked = self.lb_urls.curselection()
        if not picked:
            return ""
        index = picked[0]
        return self._url_rows[index][0] if index < len(self._url_rows) else ""

    def _copy_url(self) -> None:
        url = self._selected_url()
        if not url:
            return
        self.clipboard_clear()
        self.clipboard_append(url)
        self._log(f"已复制：{url}")

    def _open_url(self) -> None:
        url = self._selected_url()
        if not url:
            return
        if url not in self.service.snapshot().running_urls:
            self._log("服务未运行，请先开启共享")
            messagebox.showinfo("服务未运行", "请先开启共享，再打开网页。", parent=self)
            return
        webbrowser.open(url)

    def _open_share_dir(self) -> None:
        action, path, note = share_dir_action(self.current_config().share_path)
        if action == "empty":
            messagebox.showinfo("尚未配置共享目录", note, parent=self)
            return
        if action == "missing":
            self._log(note)
            messagebox.showwarning("共享目录不存在", note, parent=self)
            return
        try:
            if action == "file":
                subprocess.Popen(f'explorer /select,"{path}"')
            else:
                os.startfile(str(path))
        except Exception as exc:  # noqa: BLE001
            self._log(f"打开目录失败：{exc}")
            messagebox.showerror("打开目录失败", f"{path}\n\n{exc}", parent=self)
            return
        self._log(f"已在资源管理器打开：{path}")

    # ---------------- 日志 ----------------
    def _log_at_bottom(self) -> bool:
        try:
            return self.log_text.yview()[1] >= 0.999
        except Exception:  # noqa: BLE001
            return True

    def _append_logs(self, lines: list[str]) -> None:
        if not lines:
            return
        ts = time.strftime("%H:%M:%S")
        text = "".join(f"[{ts}] {line}\n" for line in lines)
        follow = self._log_at_bottom()
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text)
        self._log_lines += sum(line.count("\n") + 1 for line in lines)
        if self._log_lines > MAX_LOG_LINES:
            drop = self._log_lines - MAX_LOG_LINES + TRIM_CHUNK
            self.log_text.delete("1.0", f"{drop + 1}.0")
            self._log_lines -= drop
        if follow:
            self._scroll_log_soon()
        self.log_text.configure(state="disabled")

    def _log(self, line: str) -> None:
        self._append_logs([line])

    def _scroll_log_soon(self) -> None:
        if self._log_scroll_pending:
            return
        self._log_scroll_pending = True
        try:
            self.after_idle(self._scroll_log_end)
        except Exception:  # noqa: BLE001
            self._log_scroll_pending = False

    def _scroll_log_end(self) -> None:
        self._log_scroll_pending = False
        try:
            self.log_text.see("end")
        except Exception:  # noqa: BLE001
            pass

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self._log_lines = 0
        self.log_text.configure(state="disabled")

    def _export_log(self) -> None:
        p = filedialog.asksaveasfilename(defaultextension=".log",
                                         initialfile="dufs-gui.log", parent=self)
        if not p:
            return
        content = self.log_text.get("1.0", "end")
        try:
            Path(p).write_text(content, encoding="utf-8")
        except OSError as e:
            messagebox.showerror("导出失败", f"{e}\n\n路径：{p}", parent=self)
            self._log(f"日志导出失败：{e}")
            return
        self._log(f"日志已导出：{p}")

    # ---------------- 事件泵与关闭 ----------------
    def _cancel_drain(self) -> None:
        if self._drain_after_id is not None:
            try:
                self.after_cancel(self._drain_after_id)
            except tk.TclError:
                pass
            self._drain_after_id = None

    def _schedule_drain(self) -> None:
        self._cancel_drain()
        try:
            self._drain_after_id = self.after(150, self._drain_queues)
        except tk.TclError:
            self._drain_after_id = None

    def destroy(self) -> None:
        self._cancel_drain()
        super().destroy()

    def _drain_queues(self) -> None:
        self._cancel_drain()
        if self._closing:
            return
        events = self.service.drain(400)
        lines = [e.text for e in events if isinstance(e, Log)]
        if lines:
            self._append_logs(lines)
        changed = False
        for e in events:
            if isinstance(e, Log):
                continue
            changed = True
            if isinstance(e, StateChanged):
                if e.reason == "starting":
                    self._pending_start = False
                elif e.reason == "stopping":
                    self._pending_stop = False
            elif isinstance(e, StartFinished):
                self._pending_start = False
            elif isinstance(e, Stopped):
                self._pending_stop = False
            elif isinstance(e, ErrorOccurred):
                self._error(e.title, e.message)
        if changed:
            if (any(isinstance(e, StartFinished) for e in events)
                    and not self._pending_stop
                    and self.service.snapshot().running):
                self._save()
            self._render()
        if not self._closing:
            self._schedule_drain()

    def report_callback_exception(self, exc, val, tb) -> None:
        import traceback

        try:
            from core import crashlog

            text = "".join(traceback.format_exception(exc, val, tb))
            path = crashlog.write_report("界面回调异常", text)
            self._log(f"界面出错：{val}（详情见 {path}）")
            try:
                messagebox.showerror("出错了", f"{val}\n\n完整日志：\n{path}", parent=self)
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass

    def on_close(self) -> None:
        snap = self.service.snapshot()
        if snap.busy or self._pending_start or self._pending_stop:
            if not messagebox.askyesno(
                    "退出", "服务正在运行或启动中，退出将停止共享，确定吗？",
                    parent=self):
                return
        self._closing = True
        try:
            self.service.request_shutdown()
            self._save()
        finally:
            self.destroy()


def main() -> None:
    timing.mark("main_enter")
    app = PlainGui()
    app.update_idletasks()
    timing.mark("first_idle")
    app.update()
    timing.mark("first_frame")
    timing.mark("mainloop")
    app.mainloop()
    # 窗口销毁后再有界等待工作线程收尾，避免进程退出时 daemon 线程被急停
    try:
        app.service.wait_closed(2.0)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
