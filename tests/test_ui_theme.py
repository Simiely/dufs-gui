"""固定深色界面契约：色值、无浅色控件、深色标题栏与网卡弹窗。"""

from __future__ import annotations

import contextlib
import sys
import tempfile
import tkinter as tk
import unittest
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

from core.config import AppConfig  # noqa: E402
from core.netif import NetIf  # noqa: E402
from ui import dialogs  # noqa: E402
from ui.theme import DARK, enable_windows_dark_titlebar  # noqa: E402
from ui.widgets import FlatCheckbutton, FlatScrollbar  # noqa: E402

DARK_BGS = {v.lower() for v in (
    DARK["bg"], DARK["panel"], DARK["field"], DARK["well"], DARK["sel"],
    DARK["card"], "#252527", DARK["accent"], DARK["danger"])}


def fake_interfaces():
    return [
        NetIf("回环", "127.0.0.1", 4, "loopback", True, True),
        NetIf("以太网", "10.0.0.5", 4, "ethernet", True, False),
    ]


class _FakeService:
    def __init__(self):
        from core.service import Level, ServiceSnapshot, ServiceStatus
        self.snap = ServiceSnapshot(
            status=ServiceStatus.IDLE, status_text="未启动", level=Level.IDLE,
            starting=False, stopping=False, running=False, busy=False,
            states=(), failures_text="", running_urls=(),
            runtime_path="C:/fake/dufs.exe", runtime_version="v0.47.0",
            runtime_checked=True)

    def snapshot(self):
        return self.snap

    @property
    def active(self):
        return False

    def drain(self, max_events=400):
        return []

    def request_start(self, *a, **k):
        return False

    def request_stop(self):
        return False

    def request_adopt(self, path):
        pass

    def request_shutdown(self):
        pass


@unittest.skipUnless(TK_AVAILABLE, "当前环境无法创建隐藏 Tk")
class DarkThemeContractTest(unittest.TestCase):
    def setUp(self):
        import app as appmod

        self.appmod = appmod
        self.tmp = tempfile.TemporaryDirectory()
        self._stack = contextlib.ExitStack()
        self._stack.enter_context(mock.patch.object(appmod.timing, "mark"))
        self._stack.enter_context(mock.patch.object(
            appmod, "list_interfaces", fake_interfaces))
        self._stack.enter_context(mock.patch.object(
            appmod, "load_config",
            side_effect=lambda *a, **k: AppConfig(current_config={
                "share_path": self.tmp.name, "port": 5123,
                "binds": ["127.0.0.1"]})))
        self._stack.enter_context(mock.patch.object(
            appmod, "save_config"))
        self._stack.enter_context(mock.patch.object(
            appmod, "Service", side_effect=lambda: _FakeService()))
        self.gui = appmod.PlainGui()
        self.gui.withdraw()
        self.addCleanup(self._cleanup)
        self.gui.update_idletasks()

    def _cleanup(self):
        try:
            self.gui.destroy()
        except tk.TclError:
            pass
        self._stack.close()
        self.tmp.cleanup()

    def _assert_dark_tree(self, root: tk.Misc) -> None:
        for w in [root] + list(_walk(root)):
            cls = w.winfo_class()
            try:
                if cls in ("Frame", "Label", "Button", "Text", "Entry",
                           "Checkbutton", "Canvas", "Menubutton"):
                    bg = str(w.cget("bg")).lower()
                    self.assertIn(bg, DARK_BGS, f"{cls} {w} 出现浅色背景 {bg}")
                if cls in ("Label", "Button", "Text", "Entry",
                           "Checkbutton", "Menubutton"):
                    fg = str(w.cget("fg")).lower()
                    self.assertNotIn(fg, ("", "#000000", "black"),
                                     f"{cls} {w} 出现默认黑字")
            except tk.TclError:
                continue
            self.assertNotIsInstance(w, tk.Scrollbar,
                                     "不应使用系统浅色 tk.Scrollbar")
        self.assertNotIn("tkinter.ttk", sys.modules,
                         "固定深色界面不应加载 ttk")

    def test_palette_tokens_match_old_dark_theme(self):
        self.assertEqual(DARK["bg"], "#1e1e1e")
        self.assertEqual(DARK["panel"], "#232325")
        self.assertEqual(DARK["card"], "#2c2c2e")
        self.assertEqual(DARK["field"], "#2c2c2e")
        self.assertEqual(DARK["well"], "#1a1a1c")
        self.assertEqual(DARK["fg"], "#f2f2f7")
        self.assertEqual(DARK["muted"], "#8e8e93")
        self.assertEqual(DARK["border"], "#3a3a3c")
        self.assertEqual(DARK["sel"], "#3a3a3c")
        self.assertEqual(DARK["accent"], "#0a84ff")
        self.assertEqual(DARK["ok"], "#30d158")
        self.assertEqual(DARK["warn"], "#ffd60a")
        self.assertEqual(DARK["danger"], "#ff453a")

    def test_main_window_has_no_light_widgets(self):
        self._assert_dark_tree(self.gui)
        self.assertIsInstance(self.gui.log_vsb, FlatScrollbar)
        self.assertIsInstance(self.gui.log_hsb, FlatScrollbar)
        self.assertIsInstance(self.gui.detail_vsb, FlatScrollbar)
        self.assertEqual(self.gui.log_text.cget("bg"), DARK["well"])
        self.assertEqual(self.gui.addr_list.cget("bg"), DARK["panel"])

    def test_advanced_dialog_is_dark_and_checkboxes_are_own_images(self):
        self.gui._open_advanced()
        win = self.gui.adv_win
        self.assertIsNotNone(win)
        self._assert_dark_tree(win)
        checks = [w for w in _walk(win) if isinstance(w, FlatCheckbutton)]
        self.assertEqual(len(checks), 7)
        for cb in checks:
            self.assertEqual(int(cb.cget("indicatoron")), 0)
            self.assertIsNotNone(cb._img_un)
            self.assertIsNotNone(cb._img_on)
        win.tk.call(win.protocol("WM_DELETE_WINDOW"))
        self.assertIsNone(self.gui.adv_win)

    def test_bind_window_dark_and_selection(self):
        win = dialogs.build_bind_window(
            self.gui, fake_interfaces(), selected=["127.0.0.1"])
        self.addCleanup(lambda: win.destroy() if win.winfo_exists() else None)
        win.update_idletasks()
        self._assert_dark_tree(win)
        listing = win.binds_list
        self.assertEqual(listing.selected(), ["127.0.0.1"])
        self.assertEqual(str(win.binds_ok_button.cget("state")), "normal")
        listing._click_row(0)
        self.assertEqual(listing.selected(), [])
        self.assertEqual(str(win.binds_ok_button.cget("state")), "disabled")
        self.assertIn("至少选择一个", win.binds_reason.cget("text"))
        listing._click_row(1)
        self.assertEqual(listing.selected(), ["10.0.0.5"])
        self.assertEqual(str(win.binds_ok_button.cget("state")), "normal")
        listing._click_row(0)
        self.assertEqual(set(listing.selected()), {"127.0.0.1", "10.0.0.5"})
        listing._click_row(1)
        self.assertEqual(listing.selected(), ["127.0.0.1"])
        win.destroy()

    def test_bind_window_long_names_truncate_and_width_is_measured(self):
        long_name = "超长中文网卡名称用于测试省略回退" * 3
        items = [
            NetIf("回环", "127.0.0.1", 4, "loopback", True, True),
            NetIf(long_name, "10.0.0.5", 4, "ethernet", True, False),
        ]
        win = dialogs.build_bind_window(self.gui, items,
                                        selected=["127.0.0.1"])
        self.addCleanup(lambda: win.destroy() if win.winfo_exists() else None)
        listing = win.binds_list
        row = [r for r in listing._rows
               if r["item"].address == "10.0.0.5"][0]
        self.assertTrue(row["truncated"])
        self.assertEqual(row["addr_label"].cget("text"), "10.0.0.5")
        self.assertTrue(str(row["name_label"].cget("text")).endswith("…"))
        self.assertIn(long_name, row["full_text"])
        self.assertEqual(win._binds_size[0], dialogs.BIND_MAX_W)
        self.assertIsNotNone(win.binds_tip)

        short = [NetIf("中文网卡名称", "10.0.0.5", 4, "ethernet", True, False)]
        width, cols = dialogs._bind_width_for(short, False, win)
        addr_f = dialogs.font_object(win, dialogs.fonts()["mono"])
        name_f = dialogs.font_object(win, dialogs.fonts()["caption"])
        self.assertGreaterEqual(
            width, addr_f.measure("10.0.0.5") + 8
            + name_f.measure("中文网卡名称") + cols)
        win.destroy()

    def test_bind_rows_bind_wheel_arrow_focus_and_highlight(self):
        items = [NetIf(f"网卡{i}", f"10.0.0.{i + 1}", 4, "ethernet",
                       True, False) for i in range(22)]
        items.insert(1, NetIf("断开网卡", "10.0.0.99", 4, "ethernet",
                              False, False))
        win = dialogs.build_bind_window(self.gui, items,
                                        selected=["10.0.0.1"])
        self.addCleanup(lambda: win.destroy() if win.winfo_exists() else None)
        listing = win.binds_list
        self.assertTrue(win._binds_scroll)
        row = listing._rows[0]
        for widget in (listing.inner, listing.canvas, row["row"], row["cb"],
                       row["addr_label"], row["name_label"]):
            self.assertTrue(widget.bind("<MouseWheel>"),
                            f"{widget} 必须响应滚轮")
        for key in ("<Up>", "<Down>"):
            self.assertTrue(row["cb"].bind(key), f"复选框必须绑定 {key}")
        target = listing._rows[2]["cb"]
        with mock.patch.object(target, "focus_set") as focus, \
                mock.patch.object(listing, "_scroll_to_row") as scroll:
            self.assertEqual(listing._move_focus(0, 1), "break")
            focus.assert_called_once_with()
            scroll.assert_called_once_with(2)
        with mock.patch.object(listing._rows[0]["cb"],
                               "focus_set") as focus:
            self.assertEqual(listing._move_focus(0, -1), "break")
            focus.assert_not_called()

        listing._paint_row_focus(row, True)
        self.assertEqual(str(row["addr_label"].cget("bg")), DARK["sel"])
        self.assertEqual(str(row["cb"].cget("bg")), DARK["sel"])
        listing._paint_row_focus(row, False)
        self.assertEqual(str(row["addr_label"].cget("bg")), DARK["panel"])
        self.assertEqual(str(row["cb"].cget("bg")), DARK["panel"])
        self.assertEqual(listing._on_wheel(mock.Mock(delta=-120)), "break")
        with mock.patch.object(listing.canvas, "yview_scroll") as scrolled:
            listing._key_up()
            scrolled.assert_called_with(-1, "units")
            listing._key_down()
            scrolled.assert_called_with(1, "units")
        with mock.patch.object(listing._rows[2]["cb"],
                               "focus_set") as focus:
            listing._click_row(2)
            focus.assert_called_once_with()
        self.assertTrue(row["cb"].bind("<Button-1>"))
        win.destroy()

    def test_bind_window_refresh_add_remove_and_empty_roundtrip(self):
        two = [
            NetIf("回环", "127.0.0.1", 4, "loopback", True, True),
            NetIf("以太网", "10.0.0.5", 4, "ethernet", True, False),
        ]
        one = [two[0]]
        responses = iter([one, [], two])
        win = dialogs.build_bind_window(
            self.gui, two, selected=["127.0.0.1", "10.0.0.5"],
            lister=lambda: next(responses))
        self.addCleanup(lambda: win.destroy() if win.winfo_exists() else None)
        self.assertEqual(win.binds_list.selected(),
                         ["127.0.0.1", "10.0.0.5"])
        win.binds_refresh()
        self.assertEqual([i.address for i in win.binds_items], ["127.0.0.1"])
        self.assertEqual(win.binds_list.selected(), ["127.0.0.1"])
        self.assertIn("移除 1", win.binds_status.cget("text"))
        self.assertEqual(str(win.binds_ok_button.cget("state")), "normal")

        win.binds_refresh()
        self.assertEqual(win.binds_items, [])
        self.assertTrue(win._binds_empty)
        self.assertIn("未检测到", win.binds_status.cget("text"))
        self.assertEqual(win.binds_list.selected(), [])
        self.assertEqual(str(win.binds_ok_button.cget("state")), "disabled")

        win.binds_refresh()
        self.assertEqual(len(win.binds_items), 2)
        self.assertFalse(win._binds_empty)
        self.assertIn("新增 2", win.binds_status.cget("text"))
        self.assertEqual(win.binds_list.selected(), [])
        self.assertEqual(str(win.binds_ok_button.cget("state")), "disabled")
        win.binds_list._click_row(0)
        self.assertEqual(win.binds_list.selected(), ["127.0.0.1"])
        self.assertEqual(str(win.binds_ok_button.cget("state")), "normal")
        win.destroy()

    def test_dwm_dark_titlebar_call_is_safe(self):
        with mock.patch("ctypes.windll") as windll:
            enable_windows_dark_titlebar(1234)
            self.assertEqual(
                windll.dwmapi.DwmSetWindowAttribute.call_count, 2)


def _walk(w: tk.Misc):
    for child in w.winfo_children():
        yield child
        yield from _walk(child)


if __name__ == "__main__":
    unittest.main(verbosity=2)
