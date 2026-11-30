"""多地址实例编排：部分失败、端口占用隔离、统一停止。"""

from __future__ import annotations

import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.config import ServerConfig  # noqa: E402
from core.instances import InstanceManager  # noqa: E402
from core.launch import build_launch_plans  # noqa: E402


class FakeDufsProcess:
    fail_binds: set[str] = set()

    def __init__(self, log_queue, job=None, prefix="", tag=""):
        self.log_queue = log_queue
        self.tag = tag
        self.prefix = prefix
        self.running = False
        self.args = []

    def start(self, binary, args, cwd=None):
        self.args = list(args)
        self.running = True

    def wait_ready(self, port, host, timeout=8):
        self.running = self.tag not in self.fail_binds
        return self.running

    def stop(self):
        self.running = False

    def recent_output(self, _lines=0):
        return "模拟启动错误"


class InstanceManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = ServerConfig(
            share_path=self.tmp.name, port=5055, custom_ui=False,
            binds=["127.0.0.1", "10.4.240.16"])
        self.group = build_launch_plans(self.cfg, binary=sys.executable,
                                        diagnose_skin=False)
        self.labels = {"127.0.0.1": "仅本机", "10.4.240.16": "以太网"}

    def tearDown(self):
        self.tmp.cleanup()

    def _manager(self, fake):
        manager = InstanceManager(queue.Queue())
        patcher = mock.patch("core.instances.DufsProcess", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(manager.stop)
        return manager

    def test_all_binds_start_and_stop_together(self):
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)
        summary = manager.start(sys.executable, self.group.plans, self.labels)

        self.assertEqual(summary, "2 个地址均已启动")
        self.assertEqual(manager.status_text, "运行中 · 2 个地址")
        self.assertEqual(len(manager.running_states), 2)
        self.assertEqual({s.url for s in manager.states},
                         {"http://127.0.0.1:5055/",
                          "http://10.4.240.16:5055/"})
        for state in manager.states:
            self.assertEqual(
                state.process.args[state.process.args.index("-b") + 1],
                state.bind)

        manager.stop()
        self.assertFalse(manager.running)
        self.assertTrue(all(not s.running for s in manager.states))

    def test_partial_failure_is_reported_per_address(self):
        fake = type("Fake", (FakeDufsProcess,),
                    {"fail_binds": {"10.4.240.16"}})
        manager = self._manager(fake)
        summary = manager.start(sys.executable, self.group.plans, self.labels)

        self.assertEqual(len(manager.running_states), 1)
        self.assertEqual(manager.running_states[0].bind, "127.0.0.1")
        self.assertIn("2 个中 1 个已启动", summary)
        self.assertIn("10.4.240.16", summary)
        self.assertIn("模拟启动错误", summary)
        self.assertEqual(manager.status_text, "2 个中 1 个已启动 · 1 个失败")
        self.assertTrue(manager.failed_states())

    def test_occupied_port_only_skips_that_address(self):
        """某个 IP 的端口被占：只跳过该地址，其他照常启动。"""
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)
        probe = lambda port, host: host == "10.4.240.16"  # noqa: E731
        summary = manager.start(sys.executable, self.group.plans, self.labels,
                                probe=probe)

        states = {s.bind: s for s in manager.states}
        self.assertEqual(states["127.0.0.1"].status, "运行中")
        self.assertEqual(states["10.4.240.16"].status, "失败")
        self.assertIn("端口", states["10.4.240.16"].detail)
        self.assertIn("2 个中 1 个已启动", summary)
        self.assertIsNone(states["10.4.240.16"].process,
                          "端口被占的地址不应创建进程")

    def test_occupied_port_is_not_retried_without_skin(self):
        """端口冲突不是皮肤造成的，不能触发「去皮肤重试」。

        实机踩到的链路：探到端口被占 → 判失败 → 仍按皮肤失败重试 → dufs 绑定
        失败秒退，而重试期间「端口能连上」其实是别人在监听 → 谎报「降级启动
        成功」，汇总成「2 个地址均已启动」，用户以为两个都起来了。
        """
        cfg = ServerConfig(share_path=self.tmp.name, port=5055, custom_ui=True,
                           binds=["127.0.0.1", "10.4.240.16"])
        group = build_launch_plans(cfg, binary=sys.executable, diagnose_skin=False)
        self.assertTrue(any(p.fallback_args for p in group.plans),
                        "前置条件：启用网页美化时每个地址都应有降级参数")

        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)
        probe = lambda port, host: host == "10.4.240.16"  # noqa: E731
        summary = manager.start(sys.executable, group.plans, self.labels,
                                probe=probe)

        state = {s.bind: s for s in manager.states}["10.4.240.16"]
        self.assertEqual(state.status, "失败")
        self.assertFalse(state.retry_skin)
        self.assertIsNone(state.process, "端口被占的地址不应为重试再拉起进程")
        self.assertIn("1 个失败", summary)

        logs = []
        while not manager.log_queue.empty():
            kind, payload = manager.log_queue.get_nowait()
            if kind == "log":
                logs.append(payload)
        self.assertFalse([line for line in logs if "重试" in line],
                         "端口冲突不应出现「尝试不带网页皮肤重试」")

    def test_spawn_failure_is_not_retried_without_skin(self):
        """进程根本没起来（exe 缺失/无权限）也不要换皮肤重试。"""

        class CannotStart(FakeDufsProcess):
            def start(self, binary, args, cwd=None):
                raise OSError("拒绝访问")

        cfg = ServerConfig(share_path=self.tmp.name, port=5055, custom_ui=True,
                           binds=["127.0.0.1", "10.4.240.16"])
        group = build_launch_plans(cfg, binary=sys.executable, diagnose_skin=False)
        manager = self._manager(CannotStart)
        manager.start(sys.executable, group.plans, self.labels,
                      probe=lambda port, host: False)

        for state in manager.states:
            self.assertEqual(state.status, "失败")
            self.assertFalse(state.retry_skin)
            self.assertIn("拒绝访问", state.detail)

        logs = []
        while not manager.log_queue.empty():
            kind, payload = manager.log_queue.get_nowait()
            if kind == "log":
                logs.append(payload)
        self.assertFalse([line for line in logs if "重试" in line],
                         "spawn 失败不应触发皮肤降级重试")

    def test_summary_is_logged_by_ui_only(self):
        """汇总文案只在界面层记一次，manager 不再重复投递到日志队列。"""
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": {"10.4.240.16"}})
        manager = self._manager(fake)
        summary = manager.start(sys.executable, self.group.plans, self.labels)
        self.assertIn("2 个中 1 个已启动", summary)

        logs = []
        while not manager.log_queue.empty():
            kind, payload = manager.log_queue.get_nowait()
            if kind == "log":
                logs.append(payload)
        self.assertFalse([line for line in logs if "个中" in line],
                         "汇总行由 _on_start_done 统一记，manager 不应再记一次")

    def test_stop_during_start_cancels_remaining_spawns(self):
        """启动途中点停止：剩余地址不再拉起进程，避免留下没人管的子进程。"""
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)

        def probe(port, host):
            if host == "10.4.240.16":
                manager.stop()      # 模拟主线程此刻点了「停止」/关窗
            return False

        manager.start(sys.executable, self.group.plans, self.labels, probe=probe)
        states = {s.bind: s for s in manager.states}
        cancelled = states["10.4.240.16"]
        self.assertEqual(cancelled.status, "失败")
        self.assertIn("取消", cancelled.detail)
        self.assertIsNone(cancelled.process, "已取消的地址不该再有进程")

    def test_stop_during_wait_keeps_stopped_state(self):
        """停止之后，后台等待结果不能把「已停止」改回「失败」。"""
        class SlowFake(FakeDufsProcess):
            def wait_ready(self, port, host, timeout=8):
                time.sleep(0.2)
                return self.running

        manager = self._manager(SlowFake)
        worker = threading.Thread(
            target=manager.start,
            args=(sys.executable, self.group.plans, self.labels))
        worker.start()
        time.sleep(0.05)          # 让 spawn 与 wait 起来
        manager.stop()            # 用户此刻点了停止/关窗
        worker.join(5)
        self.assertFalse(worker.is_alive(), "启动线程应当很快收口")
        self.assertEqual({s.status for s in manager.states}, {"已停止"},
                         "停止后状态必须保持「已停止」，不能被迟到的等待结果改写")
        self.assertEqual(manager.last_summary, "启动已取消")

    def test_wait_ready_rejects_foreign_listener(self):
        """端口能连上但 dufs 已死：不能判定为就绪。

        别人占着端口时，connect_ex 会成功；若不做存活确认，就会把别人的监听
        当成自己的服务，界面显示「已启动」，实际一个包都送不到 dufs。

        用可控的假进程代替真实子进程：真子进程的启动耗时不确定（Python 解释器
        冷启动就可能超过落定窗口），那样写出来的用例会时红时绿。
        """

        class DyingProc:
            """首次 poll 还活着（对应"连上端口的瞬间"），落定后已退出。"""

            def __init__(self):
                self.calls = 0

            def poll(self):
                self.calls += 1
                return None if self.calls == 1 else 1

        import socket

        from core.netutil import find_free_port
        from core.server import DufsProcess

        port = find_free_port(5490, "127.0.0.1")
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        holder.bind(("127.0.0.1", port))
        holder.listen(1)
        self.addCleanup(holder.close)

        proc = DufsProcess(queue.Queue())
        proc.proc = DyingProc()
        self.assertFalse(proc.wait_ready(port, "127.0.0.1", timeout=2.0),
                         "子进程在落定窗口内退出时不得因为端口可连就判就绪")
        self.assertGreaterEqual(proc.proc.calls, 2,
                                "应在落定窗口后重新确认进程存活")

    def test_all_failed_status(self):
        fake = type("Fake", (FakeDufsProcess,),
                    {"fail_binds": {"127.0.0.1", "10.4.240.16"}})
        manager = self._manager(fake)
        summary = manager.start(sys.executable, self.group.plans, self.labels)
        self.assertEqual(manager.status_text, "启动失败 · 2 个失败")
        self.assertIn("全部启动失败", summary)

        # 主动停止后失败状态清空，界面据此收起失败详情区
        manager.stop()
        self.assertEqual(manager.failed_states(), [])
        self.assertEqual({s.status for s in manager.states}, {"已停止"})


if __name__ == "__main__":
    unittest.main()
