"""Dufs GUI 主界面控制器：固定深色、旧版两栏卡片布局（平面经典 tk）。

界面骨架在 ui/layout.py，高级设置弹窗在 ui/advanced.py，深色基础控件在
ui/widgets.py，自绘弹窗在 ui/dialogs.py；这里只保留窗口生命周期、表单状态、
按钮动作、日志与事件泵。启停编排、健康检查、事件队列都在 core/service.py。
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog

from core import APP_VERSION, dufsbin, timing, updater, webtweak
from core.config import AppConfig, ServerConfig, load_config, save_config
from core.events import (ErrorOccurred, Log, StartFinished, StateChanged,
                         Stopped)
from core.instances import InstanceStatus
from core.netif import apply_saved, list_interfaces, sort_loopback_last
from core.netutil import clear_local_ips_cache, find_free_port, port_in_use
from core.service import (SERVICE_STATUS_TEXT, Hooks, Level, Service,
                          ServiceStatus)
from ui import dialogs
from ui.advanced import AdvancedDialogMixin
from ui.layout import MainLayoutMixin
from ui.theme import (DARK, apply_dark, enable_windows_dark_titlebar, fonts)

#: 日志区保留的最大行数；超出后按 TRIM_CHUNK 批量裁剪，避免每行都删一次
MAX_LOG_LINES = 2000
TRIM_CHUNK = 400

#: 「服务状态」最多列几行异常：地址一多会把运行日志挤没
MAX_STATUS_ROWS = 6

#: 失败详情文本框的高度范围（行）
DETAIL_MIN_LINES = 3
DETAIL_MAX_LINES = 6

#: 状态 → 颜色：状态行与底部 IP 摘要共用
STATUS_COLORS = {
    "运行中": DARK["ok"],
    "启动中": DARK["warn"],
    "无响应": DARK["warn"],
    "失败": DARK["danger"],
    "已退出": DARK["danger"],
}
AUX_STATUS_COLORS = {**STATUS_COLORS, "运行中": DARK["fg"]}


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


def _log_line_tag(line: str) -> str:
    """下载/上传完成行用独立颜色，其余日志保持默认前景。"""
    if line.startswith(("下载完成：", "打包下载完成：")):
        return "download"
    if line.startswith("上传完成："):
        return "upload"
    return ""


def _fit_canvas_text(canvas, item: int, text: str,
                     max_width: int) -> tuple[str, bool]:
    """单行文本超宽时末尾省略；返回 (显示文本, 是否截断)。"""
    try:
        canvas.itemconfigure(item, text=text)
        x0, _, x1, _ = canvas.bbox(item)
    except Exception:  # noqa: BLE001
        return text, False
    if x1 - x0 <= max_width:
        return text, False
    best = "…"
    lo, hi = 0, len(text)
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = text[:mid].rstrip() + "…"
        canvas.itemconfigure(item, text=cand)
        x0, _, x1, _ = canvas.bbox(item)
        if x1 - x0 <= max_width:
            best, lo = cand, mid + 1
        else:
            hi = mid - 1
    canvas.itemconfigure(item, text=best)
    return best, True


class PlainGui(MainLayoutMixin, AdvancedDialogMixin, tk.Tk):
    def __init__(self) -> None:
        timing.mark("app_init")
        super().__init__()
        timing.mark("tk_root")
        self.app_cfg: AppConfig = load_config()
        timing.mark("config_loaded")
        self.title(f"Dufs GUI v{APP_VERSION}")
        self.minsize(960, 720)
        self.geometry("960x720")
        try:
            self.iconbitmap(default=str(
                dufsbin.resource_dir() / "assets" / "app.ico"))
        except Exception:  # noqa: BLE001 - 图标缺失不应阻断启动
            pass
        apply_dark(self)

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
        self._log_scroll_after_id = None
        self._preview_suspended = False
        self._path_compact: bool | None = None
        self._aux_tip = None
        self._aux_full = ""
        self._aux_truncated = False
        self.config_widgets: list[tk.Widget] = []
        self.adv_win = None
        self.btn_adv_close = None
        self._adv_canvas = None
        self._adv_outer = None
        self._adv_content = None
        self._adv_widgets: list[tk.Widget] = []

        self._update_busy = False
        self._update_results: queue.SimpleQueue = queue.SimpleQueue()
        self._update_cancel = threading.Event()
        self._update_info: dict | None = None
        self._update_progress = {"done": 0, "total": 0}
        self._update_pct_shown = -1
        self._update_ui_text = ""
        self._update_after_id = None
        self._build_vars()
        timing.mark("vars_ready")
        self._build_ui()
        timing.mark("ui_built")
        self._log(f"Dufs GUI v{APP_VERSION}")
        timing.mark("restore_start")
        self._restore()
        timing.mark("state_restored")
        self._chrome_after_id = self.after(250, self._apply_window_chrome)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._schedule_drain()
        timing.mark("ui_ready")

    def _apply_window_chrome(self) -> None:
        self._chrome_after_id = None
        try:
            if self.winfo_exists():
                enable_windows_dark_titlebar(self.winfo_id())
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 变量与配置映射 ----------------
    def _build_vars(self) -> None:
        self._preview_suspended = False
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
        self.v_cert = tk.StringVar(value="")
        self.v_key = tk.StringVar(value="")
        self.v_auth_user = tk.StringVar(value="")
        self.v_auth_pass = tk.StringVar(value="")
        self.v_dufs = tk.StringVar(value="")
        self.v_status = tk.StringVar(value="未启动")
        for v in (self.v_path, self.v_port, self.v_prefix, self.v_cert,
                  self.v_key, self.v_custom_ui, self.v_assets_dir,
                  self.v_auth_user, self.v_auth_pass):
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
        bindlist = getattr(self, "bindlist", None)
        if bindlist is not None:
            return bindlist.selected()
        return []

    def _current_labels(self) -> dict[str, str]:
        return {item.address: item.display_name for item in self._bind_items
                if item.address}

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
            tls_cert=self.v_cert.get().strip(),
            tls_key=self.v_key.get().strip(),
            auth_user=self.v_auth_user.get().strip(),
            auth_pass=self.v_auth_pass.get(),
        )

    def load_to_form(self, cfg: ServerConfig) -> None:
        self._preview_suspended = True
        try:
            self._load_fields(cfg)
        finally:
            self._preview_suspended = False
            self._refresh_preview()

    def _load_fields(self, cfg: ServerConfig) -> None:
        self.v_path.set(cfg.share_path)
        bindlist = getattr(self, "bindlist", None)
        if bindlist is not None and bindlist.items:
            bindlist.set_selection(cfg.effective_binds())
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
        self.v_cert.set(cfg.tls_cert)
        self.v_key.set(cfg.tls_key)
        self.v_auth_user.set(cfg.auth_user)
        self.v_auth_pass.set(cfg.auth_pass)

    def _save(self) -> None:
        self.app_cfg.current_config = self.current_config().to_dict()
        try:
            save_config(self.app_cfg)
        except OSError as e:
            self._log(f"配置保存失败：{e}")

    # ---------------- 网卡与恢复 ----------------
    def _fill_binds(self, items: list, selected: list[str]) -> None:
        self._bind_items = list(items)
        self.bindlist.set_items(self._bind_items, selected)

    def _set_bind_selection(self, selected: list[str]) -> None:
        self.bindlist.set_selection(selected)

    def _apply_saved_binds(self, binds: list[str]) -> None:
        selected, invalid = apply_saved(binds, self.bindlist.items)
        self.bindlist.set_selection(selected)
        if invalid:
            self._log("以下监听地址已失效，已自动回退：" + "、".join(invalid))

    def _list_interfaces_fresh(self):
        clear_local_ips_cache()
        return list_interfaces()

    def _refresh_binds(self) -> None:
        if self.service.active:
            return
        before = [item.address for item in self._bind_items]
        selected = self.selected_binds()
        items = self._list_interfaces_fresh()
        self._fill_binds(items, selected)
        if [item.address for item in items] != before:
            self._log(f"网卡列表已刷新：{len(items)} 个地址")
        self._refresh_preview()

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
            self.bindlist.select_defaults()
        self._render()

    # ---------------- 预览与状态渲染 ----------------
    def _active_states(self) -> list:
        snap = self.service.snapshot()
        return [st for st in snap.states
                if (st.bind or "").strip() and st.live]

    def _address_rows(self) -> list[tuple[str, str, str]]:
        states = self._active_states()
        if states:
            return [(st.url, st.display, st.status_text)
                    for st in states if st.url]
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
        self._refresh_addr_list()

    def _refresh_addr_list(self) -> None:
        if not hasattr(self, "addr_list"):
            return
        rows = self._address_rows()
        self._url_rows = rows
        self.addr_list.set_rows(rows, empty_text=self._addr_empty_hint())
        self._render_aux_status()

    def _on_binds_change(self, _count: int = 0) -> None:
        self._refresh_preview()

    def _aux_ip_parts(self) -> list[tuple[str, str]]:
        states = self._active_states()
        if states:
            raw = [(st.bind, AUX_STATUS_COLORS.get(st.status_text,
                                                   DARK["muted"]))
                   for st in states]
        else:
            cfg = self.current_config()
            raw = [(bind, DARK["muted"]) for bind in cfg.effective_binds()]
        order = sort_loopback_last([ip for ip, _ in raw])
        color_of: dict[str, str] = {}
        for ip, color in raw:
            color_of.setdefault(ip, color)
        return [(ip, color_of[ip]) for ip in order]

    def _render_aux_status(self) -> None:
        canvas = getattr(self, "aux_canvas", None)
        if canvas is None:
            return
        self._hide_aux_tooltip()
        try:
            canvas.delete("all")
        except Exception:  # noqa: BLE001
            return
        parts = self._aux_ip_parts()
        self._aux_full = " · ".join(ip for ip, _ in parts)
        self._aux_truncated = False
        if not parts:
            self._aux_full = ""
            try:
                canvas.create_text(2, 11, anchor="w", text="未选择地址",
                                   fill=DARK["muted"],
                                   font=fonts()["caption"])
            except Exception:  # noqa: BLE001
                pass
            return
        colors = {color for _, color in parts}
        if DARK["danger"] in colors:
            fill = DARK["danger"]
        elif DARK["warn"] in colors:
            fill = DARK["warn"]
        elif DARK["fg"] in colors:
            fill = DARK["fg"]
        else:
            fill = DARK["muted"]
        try:
            item = canvas.create_text(2, 11, anchor="w", text=self._aux_full,
                                      fill=fill, font=fonts()["mono"])
            width = canvas.winfo_width()
            if width > 40:
                _shown, truncated = _fit_canvas_text(
                    canvas, item, self._aux_full, width - 6)
                self._aux_truncated = truncated
        except Exception:  # noqa: BLE001
            pass

    def _show_aux_tooltip(self, event=None) -> None:
        if not getattr(self, "_aux_truncated", False):
            return
        self._hide_aux_tooltip()
        try:
            tip = tk.Toplevel(self)
            tip.overrideredirect(True)
            tip.configure(bg=DARK["border"])
            tk.Label(tip, text=self._aux_full, bg=DARK["card"],
                     fg=DARK["fg"], font=fonts()["caption"],
                     padx=8, pady=4).pack(padx=1, pady=1)
            x = (event.x_root + 12) if event is not None else self.winfo_rootx()
            y = (event.y_root + 16) if event is not None else self.winfo_rooty()
            tip.geometry(f"+{x}+{y}")
            self._aux_tip = tip
        except Exception:  # noqa: BLE001
            self._aux_tip = None

    def _hide_aux_tooltip(self, _event=None) -> None:
        tip = getattr(self, "_aux_tip", None)
        if tip is not None:
            try:
                tip.destroy()
            except Exception:  # noqa: BLE001
                pass
        self._aux_tip = None

    def _on_addr_overflow(self, hidden: int) -> None:
        if not hasattr(self, "lbl_addr_count"):
            return
        try:
            self.lbl_addr_count.configure(
                text=f"还有 {hidden} 个未显示" if hidden else "")
        except Exception:  # noqa: BLE001
            pass

    def _set_config_enabled(self, enabled: bool) -> None:
        for w in list(self.config_widgets):
            try:
                if hasattr(w, "set_enabled"):
                    w.set_enabled(enabled)
                else:
                    w.configure(state="normal" if enabled else "disabled")
            except tk.TclError:
                pass

    def _sync_runtime(self, snap) -> None:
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

    def _set_status_color(self, kind: str = "idle") -> None:
        color = {"run": DARK["ok"], "err": DARK["danger"],
                 "warn": DARK["warn"]}.get(kind, DARK["muted"])
        self.dot.configure(fg=color, bg=DARK["panel"])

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
            kind = "warn"
        elif self._pending_start:
            text = SERVICE_STATUS_TEXT[ServiceStatus.STARTING]
            kind = "warn"
        else:
            text = snap.status_text
            kind = {Level.RUN: "run", Level.ERR: "err",
                    Level.WARN: "warn"}.get(snap.level, "idle")
        self.v_status.set(text)
        self._set_status_color(kind)
        self.btn_start.configure(state="disabled" if busy else "normal")
        can_stop = (not snap.fatal and not snap.stopping and not self._pending_stop
                    and (self._pending_start or snap.starting
                         or (snap.running and not self._pending_start)))
        self.btn_stop.configure(state="normal" if can_stop else "disabled")
        self._set_config_enabled(not busy)
        # 运行中允许打开「查看网卡」增量增删共享网卡；启动/停止/异常时才锁定
        can_edit_binds = not (snap.fatal or snap.starting or snap.stopping
                              or self._pending_start or self._pending_stop
                              or (snap.busy and not snap.running))
        try:
            self.btn_binds.configure(
                state="normal" if can_edit_binds else "disabled")
        except tk.TclError:
            pass
        self._render_status_rows()
        self._sync_runtime(snap)
        self._update_detail_area()
        if self.adv_win is not None and self.adv_win.winfo_exists():
            try:
                self._refresh_adv_hint()
            except Exception:  # noqa: BLE001
                pass

    def _render_status_rows(self) -> None:
        host = getattr(self, "status_rows_host", None)
        if host is None:
            return
        for child in host.winfo_children():
            child.destroy()
        states = self._active_states()
        shown: list = []
        if states:
            problems = [st for st in states
                        if not st.running
                        and st.status is not InstanceStatus.STARTING]
            shown = problems[:MAX_STATUS_ROWS]
            for i, st in enumerate(shown):
                row = tk.Frame(host, bg=DARK["panel"])
                row.grid(row=i, column=0, sticky="ew", pady=(0, 2))
                row.columnconfigure(1, weight=1)
                color = STATUS_COLORS.get(st.status_text, DARK["muted"])
                tk.Label(row, text="●", bg=DARK["panel"], fg=color,
                         font=("Microsoft YaHei UI", 8)).grid(
                    row=0, column=0, padx=(0, 6))
                tk.Label(row, text=st.bind, bg=DARK["panel"], fg=DARK["fg"],
                         font=fonts()["mono"], anchor="w").grid(
                    row=0, column=1, sticky="w")
                tk.Label(row, text=st.status_text, bg=DARK["panel"], fg=color,
                         font=("Microsoft YaHei UI", 9), anchor="e").grid(
                    row=0, column=2, sticky="e", padx=(8, 0))
            rest = len(problems) - len(shown)
            if rest > 0:
                tk.Label(host, text=f"另有 {rest} 个地址异常，详见下方失败详情",
                         bg=DARK["panel"], fg=DARK["muted"],
                         font=fonts()["caption"], anchor="w").grid(
                    row=len(shown), column=0, sticky="w", pady=(2, 0))
        if shown:
            try:
                host.configure(height=0)
            except Exception:  # noqa: BLE001
                pass
        else:
            try:
                host.configure(height=1)
            except Exception:  # noqa: BLE001
                pass
        self._refresh_addr_list()

    # ---------------- 失败详情 ----------------
    def _toggle_detail(self) -> None:
        self.detail_expanded = not self.detail_expanded
        self._render_detail_body()

    def _render_detail_body(self) -> None:
        try:
            if self.detail_expanded:
                self.detail_body.grid()
                self.btn_detail_toggle.configure(text="收起")
            else:
                self.detail_body.grid_remove()
                self.btn_detail_toggle.configure(text="展开")
        except Exception:  # noqa: BLE001
            pass

    def _update_detail_area(self, force_expand: bool = False) -> None:
        snap = self.service.snapshot()
        failed = [st for st in snap.states
                  if not st.running and st.status not in (
                      InstanceStatus.IDLE, InstanceStatus.STARTING,
                      InstanceStatus.STOPPED)]
        if not snap.failures_text:
            try:
                self.detail_holder.grid_remove()
                self.detail_text.configure(state="normal")
                self.detail_text.delete("1.0", "end")
                self.detail_text.configure(state="disabled")
            except Exception:  # noqa: BLE001
                pass
            return
        text = snap.failures_text
        try:
            self.lbl_detail_title.configure(
                text=f"启动失败详情（{len(failed)} 项）" if failed
                else "启动失败详情")
            self.detail_text.configure(state="normal")
            self.detail_text.delete("1.0", "end")
            self.detail_text.insert("1.0", text)
            self.detail_text.configure(state="disabled")
            lines = max(1, text.count("\n") + 1)
            shown = max(DETAIL_MIN_LINES, min(DETAIL_MAX_LINES, lines))
            self.detail_text.configure(height=shown)
            if lines > shown:
                self.detail_vsb.grid()
            else:
                self.detail_vsb.grid_remove()
        except Exception:  # noqa: BLE001
            pass
        if force_expand:
            self.detail_expanded = True
        try:
            self.detail_holder.grid()
            self._render_detail_body()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.detail_text.yview_moveto(0)
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 按钮动作 ----------------
    def _confirm(self, title: str, message: str, ok_text: str,
                 destructive: bool) -> bool:
        return bool(dialogs.ask_yes_no(self, title, message, ok_text=ok_text,
                                       destructive=destructive))

    def _error(self, title: str, message: str) -> None:
        dialogs.show_error(self, title, message)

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

    def _open_binds(self) -> None:
        snap = self.service.snapshot()
        if (snap.fatal or snap.starting or snap.stopping
                or (snap.busy and not snap.running)
                or self._pending_start or self._pending_stop):
            return
        was_running = snap.running
        before = [item.address for item in self.bindlist.items]
        result = dialogs.select_binds(
            self, list(self.bindlist.items), self.bindlist.selected(),
            lister=self._list_interfaces_fresh, refresh_on_open=True)
        if result is None:
            return
        chosen, items = result
        self._fill_binds(items, chosen)
        effective = self.selected_binds()
        if [item.address for item in items] != before:
            self._log(f"网卡列表已刷新：{len(items)} 个地址")
        self._save()
        if was_running:
            if self.service.request_rebind(self.current_config(),
                                          self._current_labels()):
                self._log("正在应用新的共享网卡配置…")
            else:
                self._log("无法立即更新共享网卡，修改将在下次开启共享生效")
        else:
            self._log("共享网卡已更新：" + ("、".join(effective) or "无"))

    def _copy_one_url(self, url: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(url)
        self._log(f"已复制：{url}")

    def _open_url(self, url: str) -> None:
        if not url:
            return
        snap = self.service.snapshot()
        if url not in snap.running_urls:
            if snap.running:
                self._log("该共享地址当前未运行，请查看服务状态或失败详情")
                dialogs.show_info(
                    self, "该地址未运行",
                    "这个共享地址当前未运行，请查看服务状态或失败详情。")
            else:
                self._log("服务未运行，请先开启共享")
                dialogs.show_info(self, "服务未运行",
                                  "请先开启共享，再打开网页。")
            return
        webbrowser.open(url)

    def _open_share_dir(self) -> None:
        action, path, note = share_dir_action(self.current_config().share_path)
        if action == "empty":
            dialogs.show_info(self, "尚未配置共享目录", note)
            return
        if action == "missing":
            self._log(note)
            dialogs.show_warning(self, "共享目录不存在",
                                 note + "\n\n请检查路径，或重新选择目录。")
            return
        try:
            if action == "file":
                subprocess.Popen(f'explorer /select,"{path}"')
            else:
                os.startfile(str(path))
        except Exception as exc:  # noqa: BLE001
            self._log(f"打开目录失败：{exc}")
            dialogs.show_error(self, "打开目录失败", f"{path}\n\n{exc}")
            return
        self._log(f"已在资源管理器打开：{path}")

    def _check_port(self) -> None:
        port, err = self.port_from_form()
        if err:
            dialogs.show_warning(self, "端口无效", err)
            return
        cfg = self.current_config()
        binds = cfg.effective_binds()
        if not binds:
            dialogs.show_warning(self, "未选择网卡", "请先勾选至少一个共享网卡。")
            return
        occupied = [b for b in binds if port_in_use(port, cfg.check_host(b))]
        if not occupied:
            dialogs.show_info(self, "端口可用",
                              f"端口 {port} 在所有已选地址上均可用")
            return
        free = find_free_port(port, cfg.check_host(occupied[0]))
        if dialogs.ask_yes_no(
                self, "端口已被占用",
                f"端口 {port} 在以下地址上已被占用：\n" + "\n".join(occupied)
                + f"\n\n是否改用 {free}？", ok_text="改用"):
            self.v_port.set(str(free))
            self._log(f"端口 {port} 被占用，已切换到 {free}")

    def _on_perm_change(self, var: tk.BooleanVar, _text: str) -> None:
        self._refresh_preview()

    # ---------------- 网页外观 ----------------
    def _apply_web_meta(self) -> None:
        ok, title = webtweak.check_title(self.v_web_title.get())
        if not ok:
            dialogs.show_warning(self.adv_win or self, "网页标题无效", title)
            return
        self.v_web_title.set(title)
        self._save()
        text = (f"网页标题已保存：{title}" if title
                else "网页标题已恢复为 dufs 官方标题")
        self._log(f"{text}（下次开启共享生效）")
        try:
            self.lbl_web_hint.configure(text=f"{text}；下次开启共享生效",
                                        fg=DARK["ok"])
        except Exception:  # noqa: BLE001
            pass

    def _pick_favicon(self) -> None:
        p = filedialog.askopenfilename(
            title="选择站点图标（favicon）",
            filetypes=[("图标", "*.ico"), ("所有文件", "*.*")])
        if not p:
            return
        data, msg = webtweak.favicon_bytes(p)
        if data is None:
            dialogs.show_error(self, "图标不可用", msg)
            return
        self.v_favicon_path.set(p)
        self._save()
        self._log(f"站点图标已保存：{p}（下次开启共享生效）")
        try:
            self.lbl_web_hint.configure(text="站点图标已保存；下次开启共享生效",
                                        fg=DARK["ok"])
        except Exception:  # noqa: BLE001
            pass

    def _reset_favicon(self) -> None:
        self.v_favicon_path.set("")
        self._save()
        self._log("站点图标已恢复为 dufs 官方图标（下次开启共享生效）")
        try:
            self.lbl_web_hint.configure(text="已恢复官方图标；下次开启共享生效",
                                        fg=DARK["muted"])
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 文件选择 ----------------
    def _pick_cert(self) -> None:
        p = filedialog.askopenfilename(
            title="选择证书文件",
            filetypes=[("证书", "*.crt *.pem"), ("所有文件", "*.*")])
        if p:
            self.v_cert.set(p)

    def _pick_key(self) -> None:
        p = filedialog.askopenfilename(
            title="选择私钥文件",
            filetypes=[("私钥", "*.key *.pem"), ("所有文件", "*.*")])
        if p:
            self.v_key.set(p)

    def _pick_assets(self) -> None:
        d = filedialog.askdirectory(
            title="选择网页皮肤目录（须含 index.html）")
        if not d:
            return
        ok, msg = dufsbin.validate_assets_dir(d)
        if not ok:
            dialogs.show_error(self, "皮肤目录无效", msg)
            return
        self.v_assets_dir.set(d)

    def _choose_dufs_path(self) -> str:
        return filedialog.askopenfilename(
            title="选择 dufs 可执行文件",
            filetypes=[("可执行文件", "*.exe;dufs"), ("所有文件", "*.*")]) or ""

    def _pick_dufs(self) -> None:
        p = self._choose_dufs_path()
        if p:
            self.service.request_adopt(p)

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
        follow = self._log_at_bottom()
        self.log_text.configure(state="normal")
        for line in lines:
            tag = _log_line_tag(line)
            text = f"[{ts}] {line}\n"
            if tag:
                self.log_text.insert("end", text, (tag,))
            else:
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
            self._log_scroll_after_id = self.after_idle(self._scroll_log_end)
        except Exception:  # noqa: BLE001
            self._log_scroll_pending = False
            self._log_scroll_after_id = None

    def _scroll_log_end(self) -> None:
        after_id = self._log_scroll_after_id
        self._log_scroll_after_id = None
        if after_id is not None:
            try:
                self.after_cancel(after_id)
            except tk.TclError:
                pass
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
                                         initialfile="dufs-gui.log")
        if not p:
            return
        content = self.log_text.get("1.0", "end")
        try:
            Path(p).write_text(content, encoding="utf-8")
        except OSError as e:
            dialogs.show_error(self, "导出失败", f"{e}\n\n路径：{p}")
            self._log(f"日志导出失败：{e}")
            return
        self._log(f"日志已导出：{p}")

    # ---------------- 在线更新 ----------------
    def _set_update_button(self, text: str) -> None:
        if text == self._update_ui_text:
            return
        self._update_ui_text = text
        try:
            self.btn_update.configure(text=text)
        except Exception:  # noqa: BLE001
            pass

    def _set_update_busy(self, busy: bool) -> None:
        self._update_busy = busy
        self._update_pct_shown = -1
        try:
            self.btn_update.configure(state="disabled" if busy else "normal")
        except Exception:  # noqa: BLE001
            pass
        if not busy:
            self._set_update_button("检查更新")

    def _check_update(self) -> None:
        if self._update_busy:
            return
        if not updater.running_from_install():
            dialogs.show_info(
                self, "在线更新",
                "源码运行不支持在线更新。\n打包版请到 Releases 下载：\n"
                + updater.RELEASES_URL)
            return
        self._update_cancel.clear()
        self._set_update_busy(True)
        self._set_update_button("检查中…")
        self._log("正在检查更新…")
        threading.Thread(target=self._update_check_worker,
                         daemon=True).start()

    def _update_check_worker(self) -> None:
        try:
            info = updater.fetch_manifest()
        except Exception as exc:  # noqa: BLE001
            self._update_results.put_nowait(("check_failed", None, exc))
        else:
            self._update_results.put_nowait(("checked", info, None))

    def _update_download_worker(self, info: dict) -> None:
        app_dir = updater.install_dir()
        dest = ""
        try:
            workdir = updater.ensure_update_dir(app_dir)
            dest = os.path.join(workdir, "update.zip")
            updater.download(info, dest, progress=self._on_update_progress,
                             cancelled=self._update_cancel.is_set)
            if self._closing or self._update_cancel.is_set():
                raise updater.UpdateCancelled("已取消下载")
            staging = updater.prepare_staging(dest, workdir)
            if self._closing or self._update_cancel.is_set():
                raise updater.UpdateCancelled("已取消下载")
            updater.apply(app_dir, staging, os.getpid(), info["version"])
        except Exception as exc:  # noqa: BLE001
            try:
                if dest and os.path.exists(dest):
                    os.remove(dest)
            except OSError:
                pass
            self._update_results.put_nowait(("update_failed", None, exc))
        else:
            self._update_results.put_nowait(("update_ready", info, None))

    def _on_update_progress(self, done: int, total: int) -> None:
        """后台线程回调：只写共享变量，Tk 由主线程轮询更新。"""
        self._update_progress["done"] = done
        if total:
            self._update_progress["total"] = total

    def _start_update_download(self, info: dict) -> None:
        self._update_info = info
        self._update_progress = {
            "done": 0, "total": int(info.get("size") or 0)}
        self._update_pct_shown = -1
        self._update_cancel.clear()
        self._set_update_button("下载 0%")
        self._log(
            f"开始下载更新 v{info['version']}"
            f"（{updater.human_size(info['size'])}）…")
        threading.Thread(target=self._update_download_worker,
                         args=(info,), daemon=True).start()

    def _poll_update_results(self) -> None:
        if self._closing:
            return
        while True:
            try:
                kind, payload, error = self._update_results.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle_update_result(kind, payload, error)
            except Exception as exc:  # noqa: BLE001
                self._report_ui_error("更新流程异常", exc)
        if not self._update_busy:
            return
        total = int(self._update_progress.get("total") or 0)
        if total > 0:
            done = int(self._update_progress.get("done") or 0)
            pct = max(0, min(100, done * 100 // total))
            if pct != self._update_pct_shown:
                self._update_pct_shown = pct
                self._set_update_button(f"下载 {pct}%")

    def _handle_update_result(self, kind: str, payload, error) -> None:
        if kind == "check_failed":
            self._set_update_busy(False)
            msg = str(error) or "未知错误"
            self._log(f"检查更新失败：{msg}")
            dialogs.show_error(
                self, "检查更新失败",
                f"{msg}\n\n可手动下载：\n{updater.RELEASES_URL}")
            return
        if kind == "checked":
            info = payload
            if not updater.is_newer(info["version"], APP_VERSION):
                self._set_update_busy(False)
                self._log(f"已是最新版本 v{APP_VERSION}")
                dialogs.show_info(
                    self, "检查更新", f"已是最新版本 v{APP_VERSION}。")
                return
            self._log(f"发现新版本 v{info['version']}")
            notes = " ".join(str(info.get("notes") or "").split())
            text = (f"当前 v{APP_VERSION} → 最新 v{info['version']}"
                    f"（更新包 {updater.human_size(info['size'])}）")
            if notes:
                text += "\n\n" + notes[:300]
            text += ("\n\n下载完成后程序会自动关闭、替换文件并重新启动，"
                     "当前共享会中断。")
            if dialogs.ask_yes_no(self, "发现新版本", text,
                                  ok_text="下载并更新"):
                self._start_update_download(info)
            else:
                self._set_update_busy(False)
                self._log("已取消更新")
            return
        if kind == "update_failed":
            self._update_progress["total"] = 0
            self._set_update_busy(False)
            if isinstance(error, updater.UpdateCancelled):
                self._log("已取消更新")
            else:
                msg = str(error) or "未知错误"
                self._log(f"更新失败：{msg}")
                dialogs.show_error(
                    self, "更新失败",
                    f"{msg}\n\n可手动下载：\n{updater.RELEASES_URL}")
            return
        if kind == "update_ready":
            self._update_progress["total"] = 0
            info = payload or self._update_info or {"version": ""}
            self._set_update_button("更新中…")
            self._log(
                f"正在更新到 v{info.get('version', '')}，程序将自动关闭并重启…")
            self._update_after_id = self.after(600, self._exit_for_update)

    def _exit_for_update(self) -> None:
        self._update_after_id = None
        if self._closing:
            return
        self._closing = True
        try:
            self.service.request_shutdown()
        finally:
            try:
                self._save()
            except Exception:  # noqa: BLE001
                pass
            self.destroy()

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
        self._update_cancel.set()
        for attr in ("_chrome_after_id", "_log_scroll_after_id",
                     "_update_after_id"):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        self._log_scroll_pending = False
        self._hide_aux_tooltip()
        super().destroy()

    def _handle_event(self, e) -> None:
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

    def _report_ui_error(self, title: str, exc: BaseException) -> None:
        """界面事件处理异常只记日志与 crashlog，不打断后续轮询。"""
        import traceback

        path = ""
        try:
            from core import crashlog

            text = "".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__))
            path = crashlog.write_report(title, text)
        except Exception:  # noqa: BLE001
            pass
        detail = f"{title}：{type(exc).__name__}: {exc}"
        if path:
            detail += f"（详情见 {path}）"
        try:
            self._log(detail)
        except Exception:  # noqa: BLE001
            pass

    def _drain_queues(self) -> None:
        self._cancel_drain()
        if self._closing:
            return
        try:
            self._poll_update_results()
        except Exception as exc:  # noqa: BLE001
            self._report_ui_error("更新事件处理失败", exc)
        try:
            events = self.service.drain(400)
            lines = [e.text for e in events if isinstance(e, Log)]
            if lines:
                try:
                    self._append_logs(lines)
                except Exception as exc:  # noqa: BLE001
                    self._report_ui_error("界面日志更新失败", exc)
            changed = False
            for e in events:
                if isinstance(e, Log):
                    continue
                changed = True
                try:
                    self._handle_event(e)
                except Exception as exc:  # noqa: BLE001
                    self._report_ui_error("界面事件处理失败", exc)
            if changed:
                try:
                    start_done = any(isinstance(e, StartFinished)
                                     for e in events)
                    snap = self.service.snapshot()
                    if start_done and not self._pending_stop and snap.running:
                        self._save()
                    if start_done and not snap.running:
                        self._update_detail_area(force_expand=True)
                    self._render()
                except Exception as exc:  # noqa: BLE001
                    self._report_ui_error("界面刷新失败", exc)
        except Exception as exc:  # noqa: BLE001
            self._report_ui_error("界面事件泵异常", exc)
        finally:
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
                dialogs.show_error(self, "出错了",
                                   f"{val}\n\n完整日志：\n{path}")
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass

    def on_close(self) -> None:
        snap = self.service.snapshot()
        if snap.busy or self._pending_start or self._pending_stop:
            if not dialogs.ask_yes_no(
                    self, "退出", "服务正在运行或启动中，退出将停止共享，确定吗？"):
                return
        self._closing = True
        self._update_cancel.set()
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
    try:
        app.service.wait_closed(2.0)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
