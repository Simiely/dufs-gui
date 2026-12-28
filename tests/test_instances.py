"""多地址实例编排：部分失败、端口占用隔离、统一停止。"""

from __future__ import annotations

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
from core.events import EventBus, Log  # noqa: E402
from core.instances import InstanceManager, InstanceStatus  # noqa: E402
from core.launch import build_launch_plans  # noqa: E402


class FakeDufsProcess:
    fail_binds: set[str] = set()

    def __init__(self, bus, job=None, prefix="", tag=""):
        self.bus = bus
        self.tag = tag
        self.prefix = prefix
        self.running = False
        self.args = []

    def start(self, binary, args, cwd=None):
        self.args = list(args)
        self.running = True

    def wait_ready(self, port, host, timeout=8, *, cancel=None, deadline=None):
        if cancel is not None and cancel.is_set():
            return None
        self.running = self.tag not in self.fail_binds
        return self.running

    def signal_terminate(self):
        self.running = False

    def finish_stop(self, deadline=None):
        self.running = False

    def stop(self):
        self.signal_terminate()
        self.finish_stop()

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
        manager = InstanceManager(EventBus())
        patcher = mock.patch("core.instances.DufsProcess", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(manager.stop)
        return manager

    @staticmethod
    def _logs(manager):
        logs = []
        while True:
            event = manager.bus.get_nowait()
            if event is None:
                break
            if isinstance(event, Log):
                logs.append(event.text)
        return logs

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
        self.assertEqual(states["127.0.0.1"].status, InstanceStatus.RUNNING)
        self.assertEqual(states["10.4.240.16"].status, InstanceStatus.FAILED)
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
        self.assertEqual(state.status, InstanceStatus.FAILED)
        self.assertFalse(state.retry_skin)
        self.assertIsNone(state.process, "端口被占的地址不应为重试再拉起进程")
        self.assertIn("1 个失败", summary)

        logs = self._logs(manager)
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
            self.assertEqual(state.status, InstanceStatus.FAILED)
            self.assertFalse(state.retry_skin)
            self.assertIn("拒绝访问", state.detail)

        logs = self._logs(manager)
        self.assertFalse([line for line in logs if "重试" in line],
                         "spawn 失败不应触发皮肤降级重试")

    def test_summary_is_logged_by_ui_only(self):
        """汇总文案只在界面层记一次，manager 不再重复投递到日志队列。"""
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": {"10.4.240.16"}})
        manager = self._manager(fake)
        summary = manager.start(sys.executable, self.group.plans, self.labels)
        self.assertIn("2 个中 1 个已启动", summary)

        logs = self._logs(manager)
        self.assertFalse([line for line in logs if "个中" in line],
                         "汇总行由界面层统一记，manager 不应再记一次")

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

        proc = DufsProcess(EventBus())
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
        self.assertEqual({s.status for s in manager.states},
                         {InstanceStatus.STOPPED})

    def test_retry_without_skin_runs_in_parallel_not_n_times(self):
        cfg = ServerConfig(share_path=self.tmp.name, port=5055, custom_ui=True,
                           binds=["127.0.0.1", "10.4.240.16", "10.4.240.17",
                                  "10.4.240.18"])
        group = build_launch_plans(cfg, binary=sys.executable,
                                   diagnose_skin=False)
        self.assertTrue(all(p.fallback_args for p in group.plans))

        class SlowFail(FakeDufsProcess):
            def wait_ready(self, port, host, timeout=8, *, cancel=None,
                           deadline=None):
                self.running = False
                until = (deadline if deadline is not None
                         else time.monotonic() + timeout)
                if cancel is not None:
                    if cancel.wait(max(0.0, until - time.monotonic())):
                        return None
                else:
                    time.sleep(max(0.0, until - time.monotonic()))
                return False

        manager = self._manager(SlowFail)
        t0 = time.perf_counter()
        summary = manager.start(sys.executable, group.plans, wait=0.2,
                                probe=lambda port, host: False)
        elapsed = time.perf_counter() - t0
        self.assertIn("全部启动失败", summary)
        self.assertLess(elapsed, 0.75,
                        f"首启+降级重试应共享预算并行，实际 {elapsed:.3f}s")

    def test_cancel_during_wait_stops_spawned_processes(self):
        cfg = ServerConfig(share_path=self.tmp.name, port=5055, custom_ui=False,
                           binds=["127.0.0.1", "10.4.240.16"])
        group = build_launch_plans(cfg, binary=sys.executable,
                                   diagnose_skin=False)

        class SlowReady(FakeDufsProcess):
            def wait_ready(self, port, host, timeout=8, *, cancel=None,
                           deadline=None):
                if cancel is not None:
                    cancel.wait(max(0.0, timeout))
                    return None
                return self.running

        manager = self._manager(SlowReady)
        cancel = threading.Event()
        result = {}

        def run():
            result["summary"] = manager.start(
                sys.executable, group.plans, wait=2.0,
                probe=lambda port, host: False, cancel=cancel)

        t = threading.Thread(target=run)
        t.start()
        time.sleep(0.05)
        t0 = time.perf_counter()
        cancel.set()
        t.join(timeout=1.0)
        elapsed = time.perf_counter() - t0
        self.assertFalse(t.is_alive())
        self.assertEqual(result.get("summary"), "已取消启动")
        self.assertLess(elapsed, 0.3)
        self.assertEqual(manager.running_states, [])
        self.assertTrue(all(not s.running for s in manager.states))

    def test_add_and_remove_binds_incrementally(self):
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)
        first = [p for p in self.group.plans if p.bind == "127.0.0.1"]
        second = [p for p in self.group.plans if p.bind == "10.4.240.16"]
        manager.start(sys.executable, first, self.labels,
                      probe=lambda port, host: False)
        old_process = manager.states[0].process

        summary = manager.add_binds(
            sys.executable, second, self.labels, probe=lambda port, host: False)
        self.assertIn("1 个地址均已启动", summary)
        self.assertEqual(len(manager.running_states), 2)
        states = {s.bind: s for s in manager.states}
        self.assertIs(states["127.0.0.1"].process, old_process)
        self.assertTrue(old_process.running, "新增地址不应重启已有地址进程")
        self.assertEqual(states["10.4.240.16"].label, "以太网")

        removed = manager.remove_binds(["127.0.0.1"])
        self.assertEqual([s.bind for s in removed], ["127.0.0.1"])
        self.assertFalse(old_process.running)
        self.assertFalse(states["127.0.0.1"].running)
        self.assertEqual([s.bind for s in manager.states], ["10.4.240.16"])
        self.assertEqual(len(manager.running_states), 1)

    def test_add_bind_port_occupied_keeps_existing(self):
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)
        first = [p for p in self.group.plans if p.bind == "127.0.0.1"]
        second = [p for p in self.group.plans if p.bind == "10.4.240.16"]
        manager.start(sys.executable, first, self.labels,
                      probe=lambda port, host: False)
        summary = manager.add_binds(
            sys.executable, second, self.labels,
            probe=lambda port, host: host == "10.4.240.16")
        states = {s.bind: s for s in manager.states}
        self.assertEqual(states["127.0.0.1"].status, InstanceStatus.RUNNING)
        self.assertEqual(states["10.4.240.16"].status, InstanceStatus.FAILED)
        self.assertIn("端口", states["10.4.240.16"].detail)
        self.assertIsNone(states["10.4.240.16"].process)
        self.assertIn("全部启动失败", summary)

    def test_cancel_add_keeps_existing_states(self):
        fake = type("Fake", (FakeDufsProcess,), {"fail_binds": set()})
        manager = self._manager(fake)
        first = [p for p in self.group.plans if p.bind == "127.0.0.1"]
        second = [p for p in self.group.plans if p.bind == "10.4.240.16"]
        manager.start(sys.executable, first, self.labels,
                      probe=lambda port, host: False)
        old_process = manager.states[0].process
        cancel = threading.Event()
        cancel.set()
        summary = manager.add_binds(
            sys.executable, second, self.labels, cancel=cancel,
            probe=lambda port, host: False)
        self.assertEqual(summary, "已取消启动")
        self.assertEqual([s.bind for s in manager.states], ["127.0.0.1"])
        self.assertIs(manager.states[0].process, old_process)
        self.assertTrue(old_process.running)

    def test_stop_shares_one_deadline_across_processes(self):
        class SlowStopProc(FakeDufsProcess):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.finished = False

            def finish_stop(self, deadline=None):
                if deadline is not None:
                    time.sleep(max(0.0, min(0.5, deadline - time.monotonic())))
                else:
                    time.sleep(0.5)
                self.running = False
                self.finished = True

        from core.instances import InstanceState

        manager = self._manager(SlowStopProc)
        procs = []
        for i in range(4):
            p = SlowStopProc(EventBus(), tag=f"10.4.240.{i}")
            p.start(sys.executable, [])
            proc_state = InstanceState(
                bind=p.tag, label="", url=f"http://{p.tag}:5055/", port=5055,
                status=InstanceStatus.RUNNING, process=p)
            manager.states.append(proc_state)
            procs.append(p)
        t0 = time.perf_counter()
        manager.stop(timeout=0.2)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.4,
                        f"4 个进程停止应共享 0.2s 预算，实际 {elapsed:.3f}s")
        self.assertTrue(all(p.finished for p in procs))


if __name__ == "__main__":
    unittest.main()
