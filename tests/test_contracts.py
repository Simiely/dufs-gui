"""架构契约与入口测试：静态门禁 + main.py 子进程验证。"""

from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class AstGateTest(unittest.TestCase):
    def test_ui_never_touches_service_internals(self):
        """app.py 只能通过 snapshot / 命令 / drain 使用 Service。"""
        tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
        bad = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute) or node.attr not in ("manager", "runtime"):
                continue
            value = node.value
            if isinstance(value, ast.Attribute) and value.attr == "service":
                bad.append(f"{node.lineno}: service.{node.attr}")
        self.assertEqual(bad, [], f"界面穿透 Service 内部对象：{bad}")

    def test_no_blocking_queue_put_without_timeout(self):
        """core/ 与 app.py 不得出现无超时的阻塞 put（控制通道只允许 SimpleQueue）。"""
        files = [ROOT / "app.py"] + sorted((ROOT / "core").glob("*.py"))
        bad = []
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("put", "put_nowait")):
                    continue
                if node.func.attr == "put_nowait":
                    continue
                if any(k.arg == "timeout" for k in node.keywords):
                    continue
                recv = node.func.value
                if isinstance(recv, ast.Attribute) and recv.attr in ("_control", "_commands"):
                    continue      # SimpleQueue.put 永不阻塞
                bad.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(bad, [], f"发现无超时阻塞 put：{bad}")

    def test_no_chinese_status_string_comparisons(self):
        """状态比较用枚举；中文只允许出现在展示映射表/日志文案里。"""
        statuses = {"未启动", "启动中", "运行中", "启动失败", "失败", "已停止",
                    "无响应", "已退出", "停止中…"}
        files = [ROOT / "app.py", ROOT / "core" / "service.py",
                 ROOT / "core" / "instances.py"]
        bad = []
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Compare):
                    continue
                for part in [node.left, *node.comparators]:
                    for sub in ast.walk(part):
                        if (isinstance(sub, ast.Constant)
                                and isinstance(sub.value, str)
                                and sub.value in statuses):
                            bad.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(bad, [], f"散落的中文状态比较：{bad}")
        app_src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("LIVE_STATUS", app_src)

    def test_app_uses_classic_tk_only(self):
        ui_files = [ROOT / "app.py"] + sorted((ROOT / "ui").glob("*.py"))
        for path in ui_files:
            src = path.read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name, ("tkinter.ttk", "ttk"),
                                         f"{path.name} 导入了 ttk")
                if (isinstance(node, ast.ImportFrom)
                        and node.module and node.module.startswith("tkinter")):
                    for alias in node.names:
                        self.assertNotIn(alias.name, ("ttk", "messagebox"),
                                         f"{path.name} 导入了 {alias.name}")
        app_src = (ROOT / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(app_src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "tkinter":
                self.assertEqual([a.name for a in node.names], ["filedialog"])

    def test_ui_start_does_not_build_launch_plans(self):
        """界面层不得调用启动计划构建（含皮肤目录/文件 stat）；该活归工作线程。"""
        for path in [ROOT / "app.py"] + sorted((ROOT / "ui").glob("*.py")):
            app_src = path.read_text(encoding="utf-8")
            self.assertNotIn("build_launch_plan", app_src)
            tree = ast.parse(app_src)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotEqual(node.module, "core.launch",
                                        f"{path.name} 不应导入 core.launch")
        app_src = (ROOT / "app.py").read_text(encoding="utf-8")
        svc_tree = ast.parse((ROOT / "core" / "service.py").read_text(encoding="utf-8"))
        for cls in [n for n in svc_tree.body
                    if isinstance(n, ast.ClassDef) and n.name == "Service"]:
            for fn in [n for n in cls.body
                       if isinstance(n, ast.FunctionDef)
                       and n.name == "request_start"]:
                for sub in ast.walk(fn):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        self.assertNotIn(sub.func.attr,
                                         ("build_launch_plans", "validate"),
                                         "request_start 只允许纯校验 validate_pure")

    def test_qr_dead_code_removed(self):
        self.assertFalse((ROOT / "core" / "qr.py").exists())
        self.assertFalse((ROOT / "tests" / "test_qr.py").exists())
        self.assertNotIn("core.qr", (ROOT / "main.py").read_text(encoding="utf-8"))


class MainEntryTest(unittest.TestCase):
    def test_selftest_subprocess_ok(self):
        out = subprocess.run(
            [sys.executable, "-I", str(ROOT / "main.py"), "--selftest"],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("SELFTEST-OK", out.stdout)
        self.assertNotIn("qr          :", out.stdout)

    def test_duplicate_instance_exits_without_opening_real_dialog(self):
        """重复实例走系统通知后退出；用假的 MessageBoxW 防止测试弹真窗。"""
        script = (
            "import ctypes, runpy, sys, types\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "class FakeInstance:\n"
            "    already_running = True\n"
            "import core.single_instance as si\n"
            "si.SingleInstance = lambda: FakeInstance()\n"
            "calls = []\n"
            "class User32:\n"
            "    def MessageBoxW(self, hwnd, text, title, flags):\n"
            "        calls.append((text, title, flags))\n"
            "        return 0\n"
            "ctypes.windll = types.SimpleNamespace(user32=User32())\n"
            "sys.argv = ['main.py']\n"
            "code = None\n"
            "try:\n"
            f"    runpy.run_path({str(ROOT / 'main.py')!r}, run_name='__main__')\n"
            "except SystemExit as e:\n"
            "    code = e.code\n"
            "print('EXIT', code)\n"
            "ok = int(bool(calls) and '已经在运行' in calls[0][0])\n"
            "print('CALLS', len(calls), ok)\n"
        )
        out = subprocess.run(
            [sys.executable, "-I", "-c", script],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("EXIT 0", out.stdout)
        self.assertIn("CALLS 1 1", out.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
