"""主界面 app.py 的离屏自动化测试：隐藏 Tk + 假 Service 验证界面逻辑。"""

from __future__ import annotations

import contextlib
import sys
import tempfile
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _tk_available() -> bool:
    try:
        root = tk.Tk()
        root.withdraw()
        root.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


TK_AVAILABLE = _tk_available()

from core import APP_VERSION  # noqa: E402
from core.config import AppConfig, ServerConfig  # noqa: E402
from core.events import (ErrorOccurred, Log, StartFinished,  # noqa: E402
                         StateChanged, Stopped)
from core.instances import InstanceStatus, InstanceView  # noqa: E402
from core.netif import NetIf  # noqa: E402
from core.service import (Hooks, Level, ServiceSnapshot,  # noqa: E402
                          ServiceStatus)


def make_snap(**kw) -> ServiceSnapshot:
    base = dict(
        status=ServiceStatus.IDLE, status_text="未启动", level=Level.IDLE,
        starting=False, stopping=False, running=False, busy=False,
        states=(), failures_text="", running_urls=(),
        runtime_path="C:/fake/dufs.exe", runtime_version="v0.47.0",
        runtime_checked=True)
    base.update(kw)
    return ServiceSnapshot(**base)


class FakeService:
    def __init__(self) -> None:
        self.snap = make_snap()
        self.events: list = []
        self.start_calls: list = []
        self.start_result = True
        self.stop_calls = 0
        self.stop_result = True
        self.adopt_calls: list[str] = []
        self.shutdown_calls = 0
        self.rebind_calls: list[tuple] = []
        self.rebind_result = True

    def snapshot(self) -> ServiceSnapshot:
        return self.snap

    @property
    def active(self) -> bool:
        return self.snap.busy

    def drain(self, max_events=400):
        out, self.events = self.events[:max_events], self.events[max_events:]
        return out

    def request_start(self, cfg, labels=None, *, port_error="", hooks):
        self.start_calls.append((cfg, labels, port_error, hooks))
        return self.start_result

    def request_stop(self):
        self.stop_calls += 1
        return self.stop_result

    def request_rebind(self, cfg, labels=None):
        self.rebind_calls.append((cfg, labels))
        return self.rebind_result

    def request_adopt(self, path):
        self.adopt_calls.append(path)

    def request_shutdown(self):
        self.shutdown_calls += 1

    def wait_closed(self, timeout=2.0):
        return True


def fake_interfaces():
    return [
        NetIf("回环", "127.0.0.1", 4, "loopback", True, True),
        NetIf("以太网", "10.0.0.5", 4, "ethernet", True, False),
    ]


@unittest.skipUnless(TK_AVAILABLE, "当前环境无法创建隐藏 Tk")
class AppTestBase(unittest.TestCase):
    def setUp(self):
        import app as appmod

        self.appmod = appmod
        self.tmp = tempfile.TemporaryDirectory()
        self.share = self.tmp.name
        self.save_calls: list[AppConfig] = []
        self.loaded = AppConfig()
        self._stack = contextlib.ExitStack()
        self._stack.enter_context(mock.patch.object(appmod.timing, "mark"))
        self._stack.enter_context(mock.patch.object(
            appmod, "list_interfaces", fake_interfaces))
        self._stack.enter_context(mock.patch.object(
            appmod, "save_config",
            side_effect=lambda cfg, *a, **k: self.save_calls.append(cfg)))
        self._stack.enter_context(mock.patch.object(
            appmod, "load_config", side_effect=lambda *a, **k: self.loaded))

    def tearDown(self):
        self._stack.close()
        self.tmp.cleanup()

    def make_gui(self, saved: dict | None = None, notice: str = ""):
        fake = FakeService()
        self.fake = fake
        if saved is not None or notice:
            self.loaded = AppConfig(current_config=dict(saved or {}),
                                    notice=notice)
        self._stack.enter_context(mock.patch.object(
            self.appmod, "Service", return_value=fake))
        gui = self.appmod.PlainGui()
        gui.withdraw()

        def cleanup():
            try:
                gui.destroy()
            except tk.TclError:
                pass
        self.addCleanup(cleanup)
        gui.update_idletasks()
        return gui

    def log_text(self, gui) -> str:
        return gui.log_text.get("1.0", "end")


@unittest.skipUnless(TK_AVAILABLE, "当前环境无法创建隐藏 Tk")
class LayoutAndRenderTest(AppTestBase):
    def test_window_title_shows_version(self):
        gui = self.make_gui()
        self.assertEqual(gui.title(), f"Dufs GUI v{APP_VERSION}")

    def test_layout_structure_matches_old_two_column_design(self):
        gui = self.make_gui()
        self.assertEqual(tuple(gui.minsize()), (960, 720))
        self.assertTrue(gui.geometry().startswith("960x720"))
        # 两栏 5:6 等宽比例；左列地址卡、右列日志卡吃掉剩余高度
        body = gui.body
        self.assertEqual(int(body.grid_columnconfigure(0)["weight"]), 5)
        self.assertEqual(int(body.grid_columnconfigure(1)["weight"]), 6)
        self.assertEqual(body.grid_columnconfigure(0)["uniform"], "col")
        self.assertEqual(body.grid_columnconfigure(1)["uniform"], "col")
        self.assertEqual(int(gui.left_col.grid_rowconfigure(1)["weight"]), 1)
        self.assertEqual(int(gui.right_col.grid_rowconfigure(1)["weight"]), 1)
        for name in ("ent_path", "btn_browse", "btn_open_dir", "addr_list",
                     "aux_canvas", "btn_binds", "ent_port", "btn_port",
                     "btn_adv", "dot", "lbl_status",
                     "status_rows_host", "detail_holder", "detail_text",
                     "btn_detail_toggle", "log_text", "log_vsb", "log_hsb"):
            self.assertTrue(hasattr(gui, name), f"缺少控件 {name}")
        self.assertFalse(hasattr(gui, "cmb_profile"),
                         "配置方案卡已移除")
        self.assertFalse(hasattr(gui, "v_profile"))

    def test_path_card_compacts_and_profile_widgets_removed(self):
        gui = self.make_gui()
        gui._on_path_card_resize(mock.Mock(width=300))
        self.assertEqual(gui.btn_open_dir.cget("text"), "目录")
        gui._on_path_card_resize(mock.Mock(width=500))
        self.assertEqual(gui.btn_open_dir.cget("text"), "打开目录")
        self.assertFalse(hasattr(gui, "_save_profile"))
        self.assertFalse(hasattr(gui, "_delete_profile"))
        self.assertTrue(hasattr(gui, "btn_adv"))

    def test_restore_maps_saved_config_and_preview(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "bind": "127.0.0.1",
            "binds": ["127.0.0.1"], "path_prefix": "/files", "allow_delete": True,
        })
        self.assertEqual(gui.v_path.get(), self.share)
        self.assertEqual(gui.v_port.get(), "5123")
        self.assertTrue(gui.v_delete.get())
        self.assertEqual(gui.selected_binds(), ["127.0.0.1"])
        self.assertEqual(len(gui._url_rows), 1)
        self.assertEqual(gui._url_rows[0][0],
                         "http://127.0.0.1:5123/files/")
        self.assertEqual(gui._url_rows[0][2], "预览")
        self.assertEqual(gui.addr_list.rows(), gui._url_rows)
        self.assertEqual(gui.v_status.get(), "未启动")
        self.assertEqual(gui.v_dufs.get(), "C:/fake/dufs.exe")
        self.assertIn("dufs 就绪：C:/fake/dufs.exe（v0.47.0）",
                      self.log_text(gui))
        self.assertEqual(str(gui.btn_start.cget("state")), "normal")
        self.assertEqual(str(gui.btn_stop.cget("state")), "disabled")

    def test_notice_and_invalid_saved_binds_logged(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "bind": "192.0.2.99",
            "binds": ["192.0.2.99", "127.0.0.1"],
        }, notice="配置已升级")
        text = self.log_text(gui)
        self.assertIn("配置：配置已升级", text)
        self.assertIn("以下监听地址已失效，已自动回退：192.0.2.99", text)
        self.assertEqual(gui.selected_binds(), ["127.0.0.1"])

    def test_preview_traces_port_and_prefix(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        gui.v_port.set("6000")
        gui.update_idletasks()
        self.assertIn("http://127.0.0.1:6000/", gui.addr_list.rows()[0][0])
        gui.v_prefix.set("share")
        gui.update_idletasks()
        self.assertIn("http://127.0.0.1:6000/share/",
                      gui.addr_list.rows()[0][0])
        gui.v_port.set("bad")
        gui.update_idletasks()
        self.assertEqual(gui._url_rows, [])
        self.assertIn("端口必须是 1-65535 的整数", gui.addr_list._empty_text)
        gui.v_port.set("")
        gui.update_idletasks()
        self.assertIn("端口不能为空", gui.addr_list._empty_text)
        gui.v_path.set("")
        gui.v_port.set("5000")
        gui.update_idletasks()
        self.assertIn("尚未选择共享地址", gui.addr_list._empty_text)

    def test_port_from_form_validation_and_fallback(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        self.assertEqual(gui.port_from_form(), (5123, ""))
        gui.v_port.set("70000")
        self.assertEqual(gui.port_from_form(), (None, "端口需在 1-65535 之间"))
        gui.v_port.set("abc")
        self.assertEqual(gui.port_from_form(),
                         (None, "端口必须是 1-65535 的整数"))
        gui.v_port.set("6200")
        self.assertEqual(gui.port_from_form(), (6200, ""))
        gui.v_port.set("abc")
        cfg = gui.current_config()
        self.assertEqual(cfg.port, 6200, "非法输入时回退到最近一次合法端口")

    def test_load_to_form_and_current_config_roundtrip(self):
        gui = self.make_gui()
        cfg = ServerConfig(
            share_path=self.share, bind="127.0.0.1", binds=["127.0.0.1"],
            port=5210, path_prefix="/p", allow_upload=False, allow_delete=True,
            allow_search=False, allow_archive=False, allow_symlink=True,
            enable_cors=True, custom_ui=False, assets_dir="D:/skin",
            web_title="标题", favicon_path="D:/fav.ico",
            tls_cert="D:/c.crt", tls_key="D:/c.key", auth_user="u",
            auth_pass="p")
        gui.load_to_form(cfg)
        self.assertEqual(gui._current_labels()["127.0.0.1"], "仅本机")
        gui._set_bind_selection(["127.0.0.1"])
        self.assertEqual(gui.selected_binds(), ["127.0.0.1"])
        got = gui.current_config()
        self.assertEqual(got.to_dict(),
                         replace(cfg, binds=list(cfg.binds)).to_dict())

    def test_address_rows_use_snapshot_views(self):
        gui = self.make_gui()
        view = InstanceView(
            bind="127.0.0.1", label="仅本机", url="http://127.0.0.1:5123/",
            port=5123, status=InstanceStatus.RUNNING, status_text="运行中",
            detail="", degraded=False)
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", level=Level.RUN,
            running=True, busy=True, states=(view,),
            running_urls=(view.url,))
        gui._render()
        self.assertEqual(gui._url_rows,
                         [(view.url, "仅本机", "运行中")])
        self.assertEqual(gui.addr_list.rows(), gui._url_rows)
        self.assertNotIn("InstanceStatus", str(gui._url_rows))
        self.assertEqual(str(gui.btn_stop.cget("state")), "normal")
        self.assertEqual(str(gui.btn_start.cget("state")), "disabled")
        for w in gui.config_widgets:
            expected = "normal" if w is gui.btn_binds else "disabled"
            self.assertEqual(str(w.cget("state")), expected,
                             "运行中仅「查看网卡」保持可点，其余配置锁定")

    def test_failure_detail_and_clear(self):
        gui = self.make_gui()
        self.fake.snap = make_snap(
            status=ServiceStatus.FAILED, status_text="启动失败", level=Level.ERR,
            failures_text="仅本机：端口占用")
        gui._render()
        self.assertEqual(
            gui.detail_text.get("1.0", "end").strip(), "仅本机：端口占用")
        self.assertNotEqual(gui.detail_holder.winfo_manager(), "")
        self.fake.snap = make_snap()
        gui._render()
        self.assertEqual(gui.detail_text.get("1.0", "end").strip(), "")
        self.assertEqual(gui.detail_holder.winfo_manager(), "")

    def test_detail_toggle_and_scrollbar_auto_height(self):
        gui = self.make_gui()
        text = "\n".join(f"地址{i}：端口占用" for i in range(12))
        view = InstanceView(
            bind="127.0.0.1", label="仅本机", url="http://127.0.0.1:5123/",
            port=5123, status=InstanceStatus.FAILED, status_text="失败",
            detail="端口占用", degraded=False)
        self.fake.snap = make_snap(
            status=ServiceStatus.FAILED, status_text="启动失败", level=Level.ERR,
            states=(view,), failures_text=text)
        gui._render()
        self.assertEqual(int(gui.detail_text.cget("height")), 6)
        self.assertNotEqual(gui.detail_vsb.winfo_manager(), "")
        self.assertEqual(gui.btn_detail_toggle.cget("text"), "收起")
        gui._toggle_detail()
        self.assertEqual(gui.detail_body.winfo_manager(), "")
        self.assertEqual(gui.btn_detail_toggle.cget("text"), "展开")
        gui._toggle_detail()
        self.assertNotEqual(gui.detail_body.winfo_manager(), "")

    def test_fatal_state_disables_controls_and_shows_message(self):
        gui = self.make_gui()
        self.fake.snap = make_snap(
            status=ServiceStatus.FAILED, status_text="后台服务异常，请重启程序",
            level=Level.ERR, fatal=True)
        gui._render()
        self.assertEqual(gui.v_status.get(), "后台服务异常，请重启程序")
        self.assertEqual(str(gui.btn_start.cget("state")), "disabled")
        self.assertEqual(str(gui.btn_stop.cget("state")), "disabled")
        for w in gui.config_widgets:
            self.assertEqual(str(w.cget("state")), "disabled")

    def test_sync_runtime_waits_then_logs_once_and_updates_on_adopt(self):
        self.loaded = AppConfig()
        fake = FakeService()
        fake.snap = make_snap(runtime_checked=False, runtime_path="",
                              runtime_version="")
        self.fake = fake
        self._stack.enter_context(mock.patch.object(
            self.appmod, "Service", return_value=fake))
        gui = self.appmod.PlainGui()
        gui.withdraw()
        self.addCleanup(lambda: gui.destroy() if gui.winfo_exists() else None)
        self.assertNotIn("未找到 dufs", self.log_text(gui))
        self.assertNotIn("dufs 就绪", self.log_text(gui))
        fake.snap = make_snap(runtime_checked=True, runtime_path="",
                              runtime_version="")
        gui._render()
        self.assertIn("未找到 dufs 可执行文件", self.log_text(gui))
        gui._render()
        self.assertEqual(self.log_text(gui).count("未找到 dufs 可执行文件"), 1)
        fake.snap = make_snap(runtime_checked=True,
                              runtime_path="C:/new/dufs.exe",
                              runtime_version="v0.48.0")
        gui._render()
        self.assertEqual(gui.v_dufs.get(), "C:/new/dufs.exe")
        self.assertEqual(self.log_text(gui).count("dufs 就绪"), 0)

    def test_refresh_binds_and_service_active_guard(self):
        gui = self.make_gui()
        before = len(gui._bind_items)
        with mock.patch.object(self.appmod, "list_interfaces",
                               return_value=fake_interfaces() + [
                                   NetIf("无线", "10.0.0.9", 4, "wifi", True, False)]):
            gui._refresh_binds()
        self.assertEqual(len(gui._bind_items), before + 1)
        self.assertIn("网卡列表已刷新：3 个地址", self.log_text(gui))
        self.fake.snap = make_snap(busy=True, running=True)
        with mock.patch.object(self.appmod, "list_interfaces") as lied:
            gui._refresh_binds()
            lied.assert_not_called()

    def test_error_and_confirm_hooks(self):
        gui = self.make_gui()
        with mock.patch.object(self.appmod.dialogs, "ask_yes_no",
                               return_value=True) as ask, \
                mock.patch.object(self.appmod.dialogs, "show_error") as err:
            hooks = gui._hooks()
            self.assertIsInstance(hooks, Hooks)
            self.assertTrue(hooks.confirm("t", "m", "ok", False))
            ask.assert_called_once_with(gui, "t", "m", ok_text="ok",
                                        destructive=False)
            hooks.error("标题", "内容")
            err.assert_called_once_with(gui, "标题", "内容")


@unittest.skipUnless(TK_AVAILABLE, "当前环境无法创建隐藏 Tk")
class ActionsTest(AppTestBase):
    def test_start_sets_pending_state(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        gui._start()
        self.assertEqual(len(self.fake.start_calls), 1)
        cfg, labels, port_error, _hooks = self.fake.start_calls[0]
        self.assertEqual(cfg.share_path, self.share)
        self.assertEqual(cfg.port, 5123)
        self.assertEqual(labels["127.0.0.1"], "仅本机")
        self.assertEqual(port_error, "")
        self.assertEqual(gui.v_status.get(), "启动中…")
        self.assertEqual(str(gui.btn_start.cget("state")), "disabled")
        self.assertEqual(str(gui.btn_stop.cget("state")), "normal",
                         "启动中也必须允许取消/停止")
        gui._stop()
        self.assertEqual(self.fake.stop_calls, 1)
        self.assertEqual(gui.v_status.get(), "停止中…")
        self.assertEqual(str(gui.btn_stop.cget("state")), "disabled")

    def test_start_rejected_does_not_set_pending(self):
        gui = self.make_gui()
        self.fake.start_result = False
        gui._start()
        self.assertFalse(gui._pending_start)
        self.assertEqual(gui.v_status.get(), "未启动")

    def test_stop_sets_pending_and_clears_on_events(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        view = InstanceView(
            bind="127.0.0.1", label="仅本机", url="http://127.0.0.1:5123/",
            port=5123, status=InstanceStatus.RUNNING, status_text="运行中",
            detail="", degraded=False)
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", level=Level.RUN,
            running=True, busy=True, states=(view,),
            running_urls=(view.url,))
        gui._render()
        gui._stop()
        self.assertEqual(self.fake.stop_calls, 1)
        self.assertEqual(gui.v_status.get(), "停止中…")
        self.assertEqual(str(gui.btn_stop.cget("state")), "disabled")
        self.fake.events = [StateChanged("stopping")]
        self.fake.snap = make_snap(
            status=ServiceStatus.STOPPING, status_text="停止中…",
            level=Level.WARN, stopping=True, busy=True,
            running=True, states=(view,), running_urls=(view.url,))
        gui._drain_queues()
        self.assertFalse(gui._pending_stop)
        self.assertEqual(gui.v_status.get(), "停止中…")
        self.fake.events = [Stopped("stopped"), StateChanged("stopped")]
        self.fake.snap = make_snap()
        gui._drain_queues()
        self.assertEqual(gui.v_status.get(), "未启动")
        self.assertEqual(str(gui.btn_start.cget("state")), "normal")

    def test_stop_rejected_keeps_state(self):
        gui = self.make_gui()
        self.fake.stop_result = False
        gui._stop()
        self.assertFalse(gui._pending_stop)
        self.assertEqual(gui.v_status.get(), "未启动")

    def test_drain_queues_handles_logs_start_finished_and_errors(self):
        gui = self.make_gui()
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", level=Level.RUN,
            running=True, busy=True)
        self.fake.events = [
            Log("第一行"),
            StateChanged("starting"),
            StartFinished("已启动"),
        ]
        gui._pending_start = True
        gui._drain_queues()
        self.assertFalse(gui._pending_start)
        self.assertIn("第一行", self.log_text(gui))
        self.assertEqual(len(self.save_calls), 1)
        with mock.patch.object(self.appmod.dialogs, "show_error") as err:
            self.fake.events = [ErrorOccurred("缺少 dufs", "详情")]
            gui._drain_queues()
            err.assert_called_once_with(gui, "缺少 dufs", "详情")

    def test_append_logs_colors_download_and_upload_lines(self):
        gui = self.make_gui()
        gui.log_text.configure(state="normal")
        gui.log_text.delete("1.0", "end")
        gui.log_text.configure(state="disabled")
        gui._append_logs([
            "下载完成：a.txt（来自 1.2.3.4） · 当前无下载",
            "打包下载完成：docs/（zip 打包）（来自 1.2.3.4） · 当前无下载",
            "上传完成：b.txt（来自 1.2.3.4） · 当前无上传",
            "普通日志",
        ])
        self.assertEqual(gui.log_text.tag_cget("download", "foreground"),
                         self.appmod.DARK["accent"])
        self.assertEqual(gui.log_text.tag_cget("upload", "foreground"),
                         self.appmod.DARK["ok"])
        tags_by_text = {}
        for lineno, line in enumerate(
                gui.log_text.get("1.0", "end").splitlines(), start=1):
            for marker in ("下载完成：a.txt", "打包下载完成",
                           "上传完成：b.txt", "普通日志"):
                if marker in line:
                    tags_by_text[marker] = gui.log_text.tag_names(
                        f"{lineno}.0")
        self.assertIn("download", tags_by_text["下载完成：a.txt"])
        self.assertIn("download", tags_by_text["打包下载完成"])
        self.assertIn("upload", tags_by_text["上传完成：b.txt"])
        self.assertNotIn("download", tags_by_text["普通日志"])
        self.assertNotIn("upload", tags_by_text["普通日志"])

    def test_drain_queues_isolates_handler_and_render_errors(self):
        gui = self.make_gui()
        self.fake.events = [StateChanged("running"), StateChanged("stopped")]
        real = gui._handle_event
        calls = []

        def flaky(event):
            calls.append(event)
            if len(calls) == 1:
                raise RuntimeError("处理炸了")
            real(event)

        with mock.patch.object(gui, "_handle_event", side_effect=flaky), \
                mock.patch("core.crashlog.write_report",
                           return_value="C:/crash.log") as report:
            gui._drain_queues()
        self.assertEqual(len(calls), 2, "单条事件异常不得中断后续事件")
        self.assertGreaterEqual(report.call_count, 1)
        self.assertIn("界面事件处理失败：RuntimeError: 处理炸了",
                      self.log_text(gui))
        self.assertIsNotNone(gui._drain_after_id, "异常后必须继续下一拍轮询")
        self.fake.events = [StateChanged("x")]
        with mock.patch.object(gui, "_render",
                               side_effect=RuntimeError("刷新炸了")), \
                mock.patch("core.crashlog.write_report",
                           return_value="C:/crash.log"):
            gui._drain_queues()
        self.assertIn("界面刷新失败：RuntimeError: 刷新炸了", self.log_text(gui))
        self.assertIsNotNone(gui._drain_after_id)

    def test_drain_queues_stops_when_closing(self):
        gui = self.make_gui()
        gui._closing = True
        self.fake.events = [Log("不应写入")]
        gui._drain_queues()
        self.assertNotIn("不应写入", self.log_text(gui))

    def test_copy_and_open_url(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        url = "http://127.0.0.1:5123/"
        gui._copy_one_url(url)
        self.assertEqual(gui.clipboard_get(), url)
        self.assertIn(f"已复制：{url}", self.log_text(gui))
        view = InstanceView(
            bind="127.0.0.1", label="仅本机", url=url, port=5123,
            status=InstanceStatus.RUNNING, status_text="运行中",
            detail="", degraded=False)
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", running=True,
            busy=True, states=(view,), running_urls=(url,))
        gui._render()
        with mock.patch.object(self.appmod.webbrowser, "open") as opened:
            gui._open_url(url)
            opened.assert_called_once_with(url)
        self.fake.snap = make_snap()
        gui._render()
        with mock.patch.object(self.appmod.dialogs, "show_info") as info:
            gui._open_url(url)
            info.assert_called_once_with(gui, "服务未运行",
                                         "请先开启共享，再打开网页。")
        self.assertIn("服务未运行，请先开启共享", self.log_text(gui))
        failed_url = "http://10.0.0.5:5123/"
        failed = InstanceView(
            bind="10.0.0.5", label="以太网", url=failed_url, port=5123,
            status=InstanceStatus.FAILED, status_text="失败",
            detail="端口被占用", degraded=False)
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="1 个中 0 个已启动 · 1 个失败",
            level=Level.WARN, running=True, busy=True,
            states=(view, failed), failures_text="10.0.0.5: 端口被占用",
            running_urls=(url,))
        gui._render()
        with mock.patch.object(self.appmod.dialogs, "show_info") as info, \
                mock.patch.object(self.appmod.webbrowser, "open") as wb:
            gui._open_url(failed_url)
            wb.assert_not_called()
            info.assert_called_once_with(
                gui, "该地址未运行",
                "这个共享地址当前未运行，请查看服务状态或失败详情。")

    def test_browse_and_pick_buttons_update_vars(self):
        gui = self.make_gui()
        with mock.patch.object(self.appmod.filedialog, "askdirectory",
                               return_value=self.share):
            gui._browse_dir()
        self.assertEqual(gui.v_path.get(), self.share)
        with mock.patch.object(self.appmod.filedialog, "askopenfilename",
                               return_value="D:/picked.ico"), \
                mock.patch.object(self.appmod.webtweak, "favicon_bytes",
                                  return_value=(b"ico", "")):
            gui._pick_favicon()
            gui._pick_cert()
            gui._pick_key()
        self.assertEqual(gui.v_favicon_path.get(), "D:/picked.ico")
        self.assertEqual(gui.v_cert.get(), "D:/picked.ico")
        self.assertEqual(gui.v_key.get(), "D:/picked.ico")
        self.assertFalse(hasattr(gui, "_pick_log"))
        self.assertFalse(hasattr(gui, "v_logpath"))
        with mock.patch.object(self.appmod.filedialog, "askdirectory",
                               return_value="D:/skin"), \
                mock.patch.object(self.appmod.dufsbin, "validate_assets_dir",
                                  return_value=(True, "")):
            gui._pick_assets()
        self.assertEqual(gui.v_assets_dir.get(), "D:/skin")
        with mock.patch.object(self.appmod.filedialog, "askdirectory",
                               return_value="D:/bad"), \
                mock.patch.object(self.appmod.dufsbin, "validate_assets_dir",
                                  return_value=(False, "缺少 index.html")), \
                mock.patch.object(self.appmod.dialogs, "show_error") as err:
            gui._pick_assets()
            err.assert_called_once()
        self.assertEqual(gui.v_assets_dir.get(), "D:/skin")
        with mock.patch.object(self.appmod.filedialog, "askopenfilename",
                               return_value="D:/dufs.exe"):
            gui._pick_dufs()
        self.assertEqual(self.fake.adopt_calls, ["D:/dufs.exe"])
        with mock.patch.object(self.appmod.filedialog, "askopenfilename",
                               return_value=""):
            gui._pick_dufs()
        self.assertEqual(self.fake.adopt_calls, ["D:/dufs.exe"])
        with mock.patch.object(self.appmod.filedialog, "askopenfilename",
                               return_value=""):
            self.assertEqual(gui._choose_dufs_path(), "")

    def test_check_port_all_branches(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        gui.v_port.set("bad")
        with mock.patch.object(self.appmod.dialogs, "show_warning") as warn:
            gui._check_port()
            warn.assert_called_once()
        gui.v_port.set("5123")
        gui._set_bind_selection([])
        with mock.patch.object(self.appmod.dialogs, "show_warning") as warn:
            gui._check_port()
            self.assertIn("请先勾选", warn.call_args[0][2])
        gui._set_bind_selection(["127.0.0.1"])
        with mock.patch.object(self.appmod, "port_in_use", return_value=False), \
                mock.patch.object(self.appmod.dialogs, "show_info") as info:
            gui._check_port()
            info.assert_called_once()
        with mock.patch.object(self.appmod, "port_in_use", return_value=True), \
                mock.patch.object(self.appmod, "find_free_port", return_value=5999), \
                mock.patch.object(self.appmod.dialogs, "ask_yes_no",
                                  return_value=True):
            gui._check_port()
        self.assertEqual(gui.v_port.get(), "5999")
        self.assertIn("端口 5123 被占用，已切换到 5999", self.log_text(gui))

    def test_removed_render_and_log_widgets_absent(self):
        gui = self.make_gui()
        for name in ("v_hidden", "v_render", "v_savelog", "v_logpath",
                     "_on_savelog_change", "_pick_log"):
            self.assertFalse(hasattr(gui, name), f"应已移除 {name}")
        self.assertFalse(hasattr(gui, "cmb_profile"))
        self.assertFalse(hasattr(gui, "v_profile"))

    def test_open_share_dir_actions(self):
        gui = self.make_gui()
        with mock.patch.object(self.appmod.dialogs, "show_info") as info:
            gui._open_share_dir()
            info.assert_called_once()
        gui.v_path.set(str(Path(self.share) / "missing"))
        with mock.patch.object(self.appmod.dialogs, "show_warning") as warn:
            gui._open_share_dir()
            warn.assert_called_once()
            self.assertIn("共享目录不存在", self.log_text(gui))
        f = Path(self.share) / "a.txt"
        f.write_text("x", encoding="utf-8")
        gui.v_path.set(str(f))
        with mock.patch.object(self.appmod.subprocess, "Popen") as popen:
            gui._open_share_dir()
            popen.assert_called_once()
        self.assertIn("已在资源管理器打开", self.log_text(gui))
        gui.v_path.set(self.share)
        with mock.patch.object(self.appmod.subprocess, "Popen",
                               side_effect=OSError("无法打开")), \
                mock.patch.object(self.appmod.dialogs, "show_error") as err:
            gui.v_path.set(str(f))
            gui._open_share_dir()
            err.assert_called_once()

    def test_save_config_success_and_failure(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        gui._save()
        self.assertEqual(len(self.save_calls), 1)
        self.assertEqual(self.save_calls[0].current_config["port"], 5123)
        self._stack.enter_context(mock.patch.object(
            self.appmod, "save_config", side_effect=OSError("磁盘满")))
        gui._save()
        self.assertIn("配置保存失败：磁盘满", self.log_text(gui))


@unittest.skipUnless(TK_AVAILABLE, "当前环境无法创建隐藏 Tk")
class AdvancedDialogTest(AppTestBase):
    def test_advanced_close_button_cleanup_margins_and_busy_lock(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        base = len(gui.config_widgets)
        gui._open_advanced()
        self.assertIsNotNone(gui.adv_win)
        self.assertIsNotNone(gui.btn_adv_close)
        self.assertEqual(int(gui._adv_content.grid_info()["padx"]), 16)
        self.assertEqual(int(gui._adv_content.grid_info()["pady"]), 16)
        gui.btn_adv_close.invoke()
        self.assertIsNone(gui.adv_win, "关闭按钮必须走统一清理入口")
        self.assertIsNone(gui.btn_adv_close)
        self.assertEqual(len(gui.config_widgets), base,
                         "复选框引用不得留在 config_widgets")

        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", running=True,
            busy=True, level=Level.RUN)
        gui._render()
        gui._open_advanced()
        self.assertEqual(len(gui._adv_widgets), 7)
        for cb in gui._adv_widgets:
            self.assertEqual(str(cb.cget("state")), "disabled")
        gui.btn_adv_close.invoke()
        self.assertEqual(len(gui.config_widgets), base)

        self.fake.snap = make_snap()
        gui._render()
        gui._open_advanced()
        for cb in gui._adv_widgets:
            self.assertEqual(str(cb.cget("state")), "normal")
        gui.btn_adv_close.invoke()

    def test_advanced_dialog_sections_and_web_meta(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        gui._open_advanced()
        win = gui.adv_win
        self.assertIsNotNone(win)
        self.assertTrue(win.winfo_exists())
        self.assertEqual(win.title(), "高级设置")
        gui._open_advanced()
        self.assertIs(gui.adv_win, win, "已打开时只置顶，不重复建窗口")
        texts: list[str] = []

        def walk(w):
            for child in w.winfo_children():
                try:
                    if child.winfo_class() == "Label":
                        texts.append(str(child.cget("text")))
                except tk.TclError:
                    pass
                walk(child)
        walk(win)
        joined = "\n".join(texts)
        for section in ("网页外观（浏览器标签页）", "路径前缀", "网页端能力",
                        "HTTPS", "访问口令（可选）", "网页皮肤", "dufs 程序"):
            self.assertIn(section, joined)
        for removed in ("文件与渲染", "运行日志", "隐藏规则", "渲染模式"):
            self.assertNotIn(removed, joined)
        self.assertIn("下次开启共享", gui.lbl_adv_hint.cget("text"))
        gui.v_web_title.set("我的共享")
        gui._apply_web_meta()
        self.assertIn("网页标题已保存：我的共享", self.log_text(gui))
        self.assertIn("下次开启共享生效", gui.lbl_web_hint.cget("text"))
        gui.v_web_title.set("x" * 60)
        with mock.patch.object(self.appmod.dialogs, "show_warning") as warn:
            gui._apply_web_meta()
            warn.assert_called_once()
        with mock.patch.object(self.appmod.filedialog, "askopenfilename",
                               return_value="D:/fav.ico"), \
                mock.patch.object(self.appmod.webtweak, "favicon_bytes",
                                  return_value=(b"ico", "")):
            gui._pick_favicon()
        self.assertEqual(gui.v_favicon_path.get(), "D:/fav.ico")
        gui._reset_favicon()
        self.assertEqual(gui.v_favicon_path.get(), "")
        self.assertIn("已恢复为 dufs 官方图标", self.log_text(gui))
        win.tk.call(win.protocol("WM_DELETE_WINDOW"))
        self.assertIsNone(gui.adv_win)

    def test_bind_selection_model_and_wildcard_exclusivity(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        gui._set_bind_selection(["127.0.0.1"])
        self.assertEqual(gui.selected_binds(), ["127.0.0.1"])
        gui._set_bind_selection([])
        self.assertEqual(gui.selected_binds(), [])
        gui.bindlist.select_defaults()
        self.assertEqual(gui.selected_binds(), ["10.0.0.5"])
        items = fake_interfaces() + [
            NetIf("所有网卡", "0.0.0.0", 4, "wildcard", True, False)]
        gui._fill_binds(items, ["127.0.0.1", "0.0.0.0"])
        self.assertEqual(gui.selected_binds(), ["0.0.0.0"])
        gui._set_bind_selection(["127.0.0.1"])
        self.assertEqual(gui.selected_binds(), ["127.0.0.1"])
        gui.bindlist.set_selection(["0.0.0.0", "10.0.0.5"])
        self.assertEqual(gui.selected_binds(), ["0.0.0.0"])

    def test_open_binds_dialog_result_and_busy_guard(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        with mock.patch.object(
                self.appmod.dialogs, "select_binds",
                return_value=(["10.0.0.5"], fake_interfaces())) as sel:
            gui._open_binds()
            sel.assert_called_once()
        self.assertEqual(gui.selected_binds(), ["10.0.0.5"])
        self.assertIn("共享网卡已更新：10.0.0.5", self.log_text(gui))
        self.fake.snap = make_snap(busy=True)
        with mock.patch.object(self.appmod.dialogs, "select_binds") as sel:
            gui._open_binds()
            sel.assert_not_called()

    def test_open_binds_running_requests_incremental_rebind(self):
        gui = self.make_gui(saved={
            "share_path": self.share, "port": 5123, "binds": ["127.0.0.1"]})
        view = InstanceView(
            bind="127.0.0.1", label="仅本机", url="http://127.0.0.1:5123/",
            port=5123, status=InstanceStatus.RUNNING, status_text="运行中",
            detail="", degraded=False)
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", level=Level.RUN,
            running=True, busy=True, states=(view,),
            running_urls=(view.url,))
        gui._render()
        self.assertEqual(str(gui.btn_binds.cget("state")), "normal",
                         "运行中应允许打开网卡窗口")
        items = fake_interfaces()
        with mock.patch.object(
                self.appmod.dialogs, "select_binds",
                return_value=(["127.0.0.1", "10.0.0.5"], items)):
            gui._open_binds()
        self.assertEqual(len(self.fake.rebind_calls), 1)
        cfg, labels = self.fake.rebind_calls[0]
        self.assertEqual(cfg.effective_binds(), ["127.0.0.1", "10.0.0.5"])
        self.assertEqual(labels.get("10.0.0.5"), "以太网")
        self.assertIn("正在应用新的共享网卡配置", self.log_text(gui))
        self.assertTrue(self.save_calls, "新网卡选择应立即保存到配置")
        self.fake.rebind_result = False
        with mock.patch.object(
                self.appmod.dialogs, "select_binds",
                return_value=(["10.0.0.5"], items)):
            gui._open_binds()
        self.assertIn("无法立即更新共享网卡", self.log_text(gui))


@unittest.skipUnless(TK_AVAILABLE, "当前环境无法创建隐藏 Tk")
class LogAndCloseTest(AppTestBase):
    def test_log_trim_clear_and_export(self):
        gui = self.make_gui()
        gui._clear_log()
        gui._append_logs([f"smoke {i}" for i in range(2300)])
        lines = int(gui.log_text.index("end-1c").split(".")[0])
        self.assertGreater(lines, 0)
        self.assertLessEqual(lines, self.appmod.MAX_LOG_LINES + 1)
        out = Path(self.share) / "export.log"
        with mock.patch.object(self.appmod.filedialog, "asksaveasfilename",
                               return_value=str(out)):
            gui._export_log()
        self.assertIn("smoke 2299", out.read_text(encoding="utf-8"))
        self.assertIn("日志已导出", self.log_text(gui))
        with mock.patch.object(self.appmod.filedialog, "asksaveasfilename",
                               return_value=""):
            gui._export_log()
        with mock.patch.object(self.appmod.filedialog, "asksaveasfilename",
                               return_value=str(out)), \
                mock.patch.object(Path, "write_text", side_effect=OSError("拒绝")), \
                mock.patch.object(self.appmod.dialogs, "show_error") as err:
            gui._export_log()
            err.assert_called_once()
            self.assertIn("日志导出失败：拒绝", self.log_text(gui))
        gui._clear_log()
        self.assertEqual(gui.log_text.get("1.0", "end").strip(), "")
        self.assertEqual(gui._log_lines, 0)

    def test_log_does_not_yank_scroll_when_viewing_history(self):
        gui = self.make_gui()
        gui._clear_log()
        gui._append_logs([f"line {i}" for i in range(200)])
        with mock.patch.object(gui, "_log_at_bottom", return_value=False), \
                mock.patch.object(gui, "_scroll_log_soon") as scroll:
            gui._log("新日志不应把上翻的视图拽到底部")
            scroll.assert_not_called()
        with mock.patch.object(gui, "_log_at_bottom", return_value=True), \
                mock.patch.object(gui, "_scroll_log_soon") as scroll:
            gui._log("在底部时跟随新日志")
            scroll.assert_called_once()

    def test_close_idle_sends_shutdown_and_saves(self):
        gui = self.make_gui()
        gui.on_close()
        self.assertTrue(gui._closing)
        self.assertEqual(self.fake.shutdown_calls, 1)
        self.assertEqual(len(self.save_calls), 1)

    def test_close_busy_asks_and_cancel_keeps_window(self):
        gui = self.make_gui()
        self.fake.snap = make_snap(
            status=ServiceStatus.RUNNING, status_text="运行中", running=True,
            busy=True)
        gui._render()
        with mock.patch.object(self.appmod.dialogs, "ask_yes_no",
                               return_value=False) as ask:
            gui.on_close()
            ask.assert_called_once()
        self.assertFalse(gui._closing)
        self.assertEqual(self.fake.shutdown_calls, 0)
        self.assertTrue(gui.winfo_exists())
        with mock.patch.object(self.appmod.dialogs, "ask_yes_no",
                               return_value=True):
            gui.on_close()
        self.assertEqual(self.fake.shutdown_calls, 1)

    def test_close_pending_start_asks(self):
        gui = self.make_gui()
        gui._pending_start = True
        with mock.patch.object(self.appmod.dialogs, "ask_yes_no",
                               return_value=False) as ask:
            gui.on_close()
            ask.assert_called_once()

    def test_report_callback_exception_writes_crashlog_and_shows_error(self):
        gui = self.make_gui()
        try:
            raise ValueError("界面炸了")
        except ValueError:
            exc, val, tb = sys.exc_info()
        with mock.patch("core.crashlog.write_report",
                        return_value="C:/crash.log") as report, \
                mock.patch.object(self.appmod.dialogs, "show_error") as err:
            gui.report_callback_exception(exc, val, tb)
            report.assert_called_once()
            err.assert_called_once()
        self.assertIn("界面出错：界面炸了", self.log_text(gui))

    def test_text_scroll_helpers_and_log_at_bottom(self):
        gui = self.make_gui()
        gui._clear_log()
        gui.update()
        with mock.patch.object(gui.log_text, "yview", return_value=(0.0, 1.0)):
            self.assertTrue(gui._log_at_bottom())
        with mock.patch.object(gui.log_text, "yview", return_value=(0.0, 0.5)):
            self.assertFalse(gui._log_at_bottom())
        gui._scroll_log_end()
        self.assertFalse(gui._log_scroll_pending)
        gui._scroll_log_soon()
        self.assertTrue(gui._log_scroll_pending)
        gui._scroll_log_soon()
        self.assertTrue(gui._log_scroll_pending)
        gui._scroll_log_end()
        self.assertFalse(gui._log_scroll_pending)
        self.assertEqual(gui._append_logs([]), None)

    def test_update_button_source_mode_and_async_check_cancel(self):
        import time
        gui = self.make_gui()
        self.assertEqual(gui.btn_update.cget("text"), "检查更新")
        with mock.patch.object(self.appmod.updater, "running_from_install",
                               return_value=False), \
                mock.patch.object(self.appmod.dialogs, "show_info") as info:
            gui._check_update()
            info.assert_called_once()
        self.assertFalse(gui._update_busy)

        info = {"version": "9.9.9", "notes": "改进", "size": 1024,
                "url": "https://e/x.zip", "sha256": "a" * 64}
        with mock.patch.object(self.appmod.updater, "running_from_install",
                               return_value=True), \
                mock.patch.object(self.appmod.updater, "fetch_manifest",
                                  return_value=info) as fetch, \
                mock.patch.object(self.appmod.dialogs, "ask_yes_no",
                                  return_value=False) as ask:
            gui._check_update()
            deadline = time.time() + 2
            while gui._update_busy and time.time() < deadline:
                gui._poll_update_results()
                time.sleep(0.01)
            gui._poll_update_results()
            fetch.assert_called_once()
            ask.assert_called_once()
        self.assertFalse(gui._update_busy)
        self.assertEqual(gui.btn_update.cget("text"), "检查更新")
        text = self.log_text(gui)
        self.assertIn("发现新版本 v9.9.9", text)
        self.assertIn("已取消更新", text)

    def test_update_error_and_ready_result_handling(self):
        gui = self.make_gui()
        gui._set_update_busy(True)
        with mock.patch.object(self.appmod.dialogs, "show_error") as err:
            gui._handle_update_result("update_failed", None,
                                      self.appmod.updater.UpdateError("断网"))
            err.assert_called_once()
        self.assertFalse(gui._update_busy)
        self.assertIn("更新失败：断网", self.log_text(gui))

        gui._set_update_busy(True)
        with mock.patch.object(gui, "after", return_value="after-id") as after:
            gui._handle_update_result("update_ready", {"version": "9.9.9"}, None)
            after.assert_called_once()
        self.assertIn("正在更新到 v9.9.9", self.log_text(gui))


if __name__ == "__main__":
    unittest.main(verbosity=2)
