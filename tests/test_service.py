"""无界面服务 core.service 的单元测试。

不依赖 tkinter、不启动真实 dufs：把运行时、实例管理器、健康探测器替换为
轻量替身，只验证状态机、事件类型、队列隔离与启停语义。
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from core.config import ServerConfig  # noqa: E402
from core.events import (EventBus, HealthChanged, Log, ProcessExited,  # noqa: E402
                         StartFinished, StateChanged)
from core.instances import InstanceState  # noqa: E402
from core.service import Hooks, Service  # noqa: E402


class FakeProc:
    def __init__(self, running: bool = True):
        self.running = running
        self.stopped = False

    def stop(self):
        self.stopped = True
        self.running = False

    def recent_output(self, _lines=0):
        return ""


class FakeRuntime:
    def __init__(self, info=True):
        self.info = FakeInfo() if info else None
        self.semver = "v0.47.0"

    def ensure(self):
        return self.info


class FakeInfo:
    path = Path("C:/fake/dufs.exe")
    version = "v0.47.0"


class FakeManager:
    def __init__(self):
        self.states: list[InstanceState] = []
        self.stopped = False
        self.start_args = None
        self.start_result = "ok"
        self.raise_start = None
        self._on_start = None
        self._done = threading.Event()

    @property
    def running_states(self):
        return [s for s in self.states if s.running]

    @property
    def running(self):
        return bool(self.running_states)

    def failed_states(self):
        return [s for s in self.states if s.status == "失败"]

    @property
    def status_text(self):
        total = len(self.states)
        running = len(self.running_states)
        failed = self.failed_states()
        if running == total and total:
            return f"运行中 · {total} 个地址"
        suffix = f" · {len(failed)} 个失败" if failed else ""
        if running:
            return f"{total} 个中 {running} 个已启动{suffix}"
        return f"启动失败{suffix}" if failed else "未启动"

    def failures_text(self):
        lines = [f"{s.display}：{s.detail or '未知原因'}" for s in self.failed_states()]
        return "\n".join(lines) or "没有失败项"

    def start(self, binary, plans, labels=None, wait=0.0):
        self.start_args = (binary, plans, labels, wait)
        if self.raise_start is not None:
            raise self.raise_start
        if self._on_start is not None:
            self._on_start(self)
        self._done.set()
        return self.start_result

    def stop(self):
        self.stopped = True
        for st in self.states:
            if st.process is not None:
                st.process.stop()
                st.process = None
            if st.status != "未启动":
                st.status = "已停止"
            st.detail = ""
        self._done.set()


class FakeMonitor:
    def __init__(self, url_getter, emit):
        self.url = url_getter()
        self.emit = emit
        self.interval = 2.0
        self.failure_threshold = 3
        self.started = False
        self.stopped = False
        self.stop_timeout = None

    def start(self):
        self.started = True

    def stop(self, timeout=0.0):
        self.stopped = True
        self.stop_timeout = timeout


def make_service(monitors=None):
    svc = Service(wait=5.0,
                  health_factory=lambda g, e: _new_monitor(monitors, g, e))
    svc.runtime = FakeRuntime()
    svc.manager = FakeManager()
    return svc


def _new_monitor(monitors, g, e):
    m = FakeMonitor(g, e)
    if monitors is not None:
        monitors.append(m)
    return m


class HooksSpy:
    def __init__(self, confirm=True, pick=None):
        self.confirms = []
        self.errors = []
        self.picked = 0
        self._confirm = confirm
        self._pick = pick

    def hooks(self):
        return Hooks(confirm=self.confirm, error=self.error, pick_dufs=self.pick)

    def confirm(self, title, message, ok_text, destructive):
        self.confirms.append((title, message, ok_text, destructive))
        return self._confirm

    def error(self, title, message):
        self.errors.append((title, message))

    def pick(self):
        self.picked += 1
        if self._pick:
            self._pick()


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.share = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def cfg(self, **kw):
        base = dict(share_path=self.share, bind="127.0.0.1", binds=["127.0.0.1"],
                    port=5123, custom_ui=False)
        base.update(kw)
        return ServerConfig(**base)

    def wait_drain(self, svc, timeout=2.0, max_events=400):
        events = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            events.extend(svc.drain(max_events))
            if any(isinstance(e, StartFinished) for e in events):
                break
            time.sleep(0.01)
        return events

    # ---------------- 初始状态 / 快照 ----------------
    def test_initial_snapshot_idle(self):
        svc = make_service()
        snap = svc.snapshot()
        self.assertEqual(snap.status, "未启动")
        self.assertEqual(snap.level, "idle")
        self.assertFalse(snap.busy)
        self.assertFalse(snap.starting)
        self.assertFalse(snap.running)
        self.assertFalse(svc.active)

    def test_snapshot_busy_when_starting(self):
        svc = make_service()
        svc._starting = True
        snap = svc.snapshot()
        self.assertTrue(snap.starting)
        self.assertTrue(snap.busy)
        self.assertTrue(svc.active)

    # ---------------- 启动预检 ----------------
    def test_start_without_binds_rejected(self):
        svc = make_service()
        spy = HooksSpy()
        ok = svc.start(self.cfg(binds=[], bind=""), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(spy.errors, [])
        snap = svc.snapshot()
        self.assertEqual(snap.status, "请至少选择一个共享网卡")
        self.assertEqual(snap.level, "warn")
        events = svc.drain()
        self.assertTrue(any(isinstance(e, Log) and "已取消启动" in e.text for e in events))

    def test_start_with_port_error_calls_error_hook(self):
        svc = make_service()
        spy = HooksSpy()
        ok = svc.start(self.cfg(), port_error="端口不能为空", hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(len(spy.errors), 1)
        self.assertEqual(spy.errors[0][0], "配置有误")
        self.assertIn("端口不能为空", spy.errors[0][1])
        self.assertFalse(svc.starting)

    def test_start_with_invalid_config_errors(self):
        svc = make_service()
        spy = HooksSpy()
        ok = svc.start(self.cfg(share_path=""), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertTrue(spy.errors)
        self.assertFalse(svc.starting)

    def test_start_missing_dufs_declined(self):
        svc = make_service()
        svc.runtime = FakeRuntime(info=False)
        spy = HooksSpy(confirm=False)
        ok = svc.start(self.cfg(), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(spy.picked, 0)
        self.assertEqual(spy.confirms[0][0], "缺少 dufs")
        self.assertFalse(svc.starting)

    def test_start_missing_dufs_picked(self):
        svc = make_service()
        svc.runtime = FakeRuntime(info=False)
        spy = HooksSpy(confirm=True, pick=lambda: setattr(svc.runtime, "info", FakeInfo()))
        svc.manager.start_result = "1 个地址均已启动"
        svc.manager._on_start = lambda m: m.states.extend([
            InstanceState(bind="127.0.0.1", label="", url="http://127.0.0.1:5123/",
                          port=5123, status="运行中", process=FakeProc())])
        ok = svc.start(self.cfg(), hooks=spy.hooks())
        self.assertTrue(ok)
        self.assertEqual(spy.picked, 1)
        self.wait_drain(svc)

    def test_start_symlink_confirm_declined(self):
        svc = make_service()
        spy = HooksSpy(confirm=False)
        ok = svc.start(self.cfg(allow_symlink=True), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(spy.confirms[-1][0], "安全提示")
        self.assertFalse(svc.starting)
        self.assertTrue(svc.manager.start_args is None)

    def test_start_twice_while_starting_rejected(self):
        svc = make_service()
        svc._starting = True
        spy = HooksSpy()
        self.assertFalse(svc.start(self.cfg(), hooks=spy.hooks()))
        self.assertEqual(spy.errors, [])

    def test_skin_dir_prefers_custom_assets(self):
        svc = make_service()
        self.assertEqual(svc.skin_dir(self.cfg(assets_dir=" D:/skin ")), "D:/skin")

    # ---------------- 启动完成 ----------------
    def test_start_success_flow(self):
        monitors = []
        svc = make_service(monitors)
        spy = HooksSpy()
        label = threading.Event()

        def on_start(m):
            m.states.append(InstanceState(
                bind="127.0.0.1", label="回环", url="http://127.0.0.1:5123/",
                port=5123, status="运行中", process=FakeProc()))
            label.set()

        svc.manager._on_start = on_start
        svc.manager.start_result = "1 个地址均已启动"
        cfg = self.cfg(auth_user="alice", auth_pass="s3cret")
        ok = svc.start(cfg, {"127.0.0.1": "回环"}, hooks=spy.hooks())
        self.assertTrue(ok)
        self.assertTrue(svc.starting)
        snap = svc.snapshot()
        self.assertEqual(snap.status, "启动中…")
        self.assertEqual(snap.level, "warn")

        events = self.wait_drain(svc)
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("访问口令：已启用（用户名 alice）" in x for x in logs))
        self.assertTrue(any(x.startswith("[命令]") for x in logs))
        self.assertTrue(all("s3cret" not in x for x in logs), "命令日志必须脱敏")
        self.assertIn("1 个地址均已启动", logs)
        self.assertTrue(any("已启动：回环 · http://127.0.0.1:5123/" in x for x in logs))
        self.assertTrue(any(isinstance(e, StartFinished) for e in events))
        self.assertTrue(any(isinstance(e, StateChanged) for e in events))

        snap = svc.snapshot()
        self.assertEqual(snap.status, "运行中")
        self.assertEqual(snap.level, "run")
        self.assertTrue(snap.running)
        self.assertFalse(snap.starting)
        self.assertEqual(len(monitors), 1)
        self.assertTrue(monitors[0].started)
        self.assertEqual(monitors[0].url, cfg.health_url(bind="127.0.0.1"))
        self.assertTrue(any("健康检查：每 2s HEAD 每个地址" in x for x in logs))
        # 启动参数带上了标签
        self.assertEqual(svc.manager.start_args[2], {"127.0.0.1": "回环"})

    def test_start_partial_failure(self):
        svc = make_service()
        svc.manager.start_result = "2 个中 1 个已启动，1 个失败：b（端口占用）"

        def on_start(m):
            m.states.extend([
                InstanceState(bind="a", label="A", url="http://a:1/", port=1,
                              status="运行中", process=FakeProc()),
                InstanceState(bind="b", label="B", url="http://b:1/", port=1,
                              status="失败", detail="端口占用", process=FakeProc(False)),
            ])

        svc.manager._on_start = on_start
        self.assertTrue(svc.start(self.cfg(binds=["127.0.0.1"], bind="127.0.0.1"),
                                  hooks=HooksSpy().hooks()))
        events = self.wait_drain(svc)
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("B：端口占用" in x for x in logs))
        self.assertTrue(any(isinstance(e, StartFinished) for e in events))
        snap = svc.snapshot()
        self.assertEqual(snap.status, "2 个中 1 个已启动 · 1 个失败")
        self.assertEqual(snap.level, "warn")
        self.assertTrue(snap.running)

    def test_start_all_failed(self):
        monitors = []
        svc = make_service(monitors)
        svc.manager.start_result = "1 个地址全部启动失败：127.0.0.1（端口占用）"

        def on_start(m):
            m.states.append(InstanceState(
                bind="127.0.0.1", label="", url="http://127.0.0.1:5123/", port=5123,
                status="失败", detail="端口占用", process=FakeProc(False)))

        svc.manager._on_start = on_start
        svc.start(self.cfg(), hooks=HooksSpy().hooks())
        events = self.wait_drain(svc)
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("127.0.0.1：端口占用" in x for x in logs))
        self.assertTrue(any(isinstance(e, StartFinished) for e in events))
        snap = svc.snapshot()
        self.assertEqual(snap.status, "启动失败")
        self.assertEqual(snap.level, "err")
        self.assertEqual(monitors, [], "失败时不应启动健康检查")

    def test_start_worker_exception_becomes_summary(self):
        svc = make_service()
        svc.manager.raise_start = RuntimeError("boom")
        svc.start(self.cfg(), hooks=HooksSpy().hooks())
        events = self.wait_drain(svc)
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("启动异常：RuntimeError: boom" in x for x in logs))
        self.assertTrue(any(isinstance(e, StartFinished) for e in events))
        self.assertEqual(svc.snapshot().status, "启动失败")

    def test_start_done_ignored_when_not_starting(self):
        svc = make_service()
        svc.bus.emit(StartFinished("late"))
        self.assertEqual(svc.drain(), [])
        self.assertEqual(svc.snapshot().status, "未启动")

    # ---------------- 停止 / 关闭 ----------------
    def test_stop_clears_health_and_logs(self):
        monitors = []
        svc = make_service(monitors)
        svc.manager.states.append(InstanceState(
            bind="127.0.0.1", label="", url="http://127.0.0.1:5123/", port=5123,
            status="运行中", process=FakeProc()))
        svc._start_health(self.cfg())
        svc.drain()
        monitors[0].stopped = False
        svc.stop()
        self.assertTrue(svc.manager.stopped)
        self.assertTrue(monitors[0].stopped)
        snap = svc.snapshot()
        self.assertEqual(snap.status, "未启动")
        self.assertEqual(snap.level, "idle")
        self.assertFalse(snap.busy)
        events = svc.drain()
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertIn("已停止服务", logs)

    def test_stop_silent_no_log(self):
        svc = make_service()
        svc.stop(silent=True)
        self.assertFalse(svc.drain())
        self.assertEqual(svc.snapshot().status, "未启动")

    def test_shutdown_sets_closing_and_drains_nothing(self):
        monitors = []
        svc = make_service(monitors)
        svc.manager.states.append(InstanceState(
            bind="127.0.0.1", label="", url="http://127.0.0.1:5123/", port=5123,
            status="运行中", process=FakeProc()))
        svc._start_health(self.cfg())
        svc.drain()
        svc.bus.emit(Log("after-shutdown"))
        svc.shutdown()
        self.assertTrue(svc.manager.stopped)
        self.assertTrue(monitors[0].stopped)
        self.assertEqual(svc.drain(), [])
        self.assertEqual(svc.bus.get_nowait(), Log("after-shutdown"))

    def test_stop_health_ignores_monitor_errors(self):
        class BadMonitor(FakeMonitor):
            def stop(self, timeout=0.0):
                raise RuntimeError("stop failed")

        svc = make_service()
        svc._healths = [("127.0.0.1", BadMonitor(lambda: "u", lambda *_: None))]
        svc._stop_health()
        self.assertEqual(svc._healths, [])

    # ---------------- 健康状态机 ----------------
    def _running_service(self, status="运行中", running=True):
        svc = make_service()
        svc.manager.states.append(InstanceState(
            bind="127.0.0.1", label="回环", url="http://127.0.0.1:5123/", port=5123,
            status=status, process=FakeProc(running)))
        return svc

    def test_health_fail_transitions_to_unresponsive(self):
        svc = self._running_service()
        svc.bus.emit(HealthChanged("127.0.0.1", False, "timed out"))
        events = svc.drain()
        st = svc.manager.states[0]
        self.assertEqual(st.status, "无响应")
        self.assertEqual(st.detail, "健康检查连续失败")
        snap = svc.snapshot()
        self.assertEqual(snap.status, "所有地址无响应 · 进程仍在")
        self.assertEqual(snap.level, "warn")
        self.assertTrue(any(isinstance(e, HealthChanged) and not e.ok
                            and e.detail == "timed out" for e in events))
        self.assertTrue(any(isinstance(e, Log) and "服务无响应：健康检查连续失败"
                            in e.text for e in events))
        self.assertTrue(any(isinstance(e, StateChanged) for e in events))

    def test_health_fail_partial(self):
        svc = self._running_service()
        svc.manager.states.append(InstanceState(
            bind="10.0.0.2", label="", url="http://10.0.0.2:5123/", port=5123,
            status="运行中", process=FakeProc()))
        svc.bus.emit(HealthChanged("127.0.0.1", False, "HTTP 500"))
        events = svc.drain()
        self.assertEqual(svc.snapshot().status, "部分地址无响应 · 进程仍在")
        self.assertTrue(any("HTTP 500" in e.text for e in events if isinstance(e, Log)))

    def test_health_ok_recovers(self):
        svc = self._running_service(status="无响应")
        svc.bus.emit(HealthChanged("127.0.0.1", True, "HTTP 200"))
        events = svc.drain()
        st = svc.manager.states[0]
        self.assertEqual(st.status, "运行中")
        self.assertEqual(st.detail, "")
        snap = svc.snapshot()
        self.assertEqual(snap.status, "运行中 · 1 个地址")
        self.assertEqual(snap.level, "run")
        self.assertTrue(any(isinstance(e, HealthChanged) and e.ok for e in events))
        self.assertTrue(any("服务已恢复响应" in e.text
                            for e in events if isinstance(e, Log)))

    def test_health_ok_ignored_when_already_running(self):
        svc = self._running_service()
        svc.bus.emit(HealthChanged("127.0.0.1", True, "HTTP 200"))
        self.assertEqual(svc.drain(), [])

    def test_health_fail_ignored_when_not_running(self):
        svc = self._running_service(status="无响应")
        svc.bus.emit(HealthChanged("127.0.0.1", False, "HTTP 500"))
        self.assertEqual(svc.drain(), [])

    def test_health_ignored_without_process_or_alive(self):
        for proc in (None, FakeProc(running=False)):
            svc = make_service()
            svc.manager.states.append(InstanceState(
                bind="127.0.0.1", label="", url="http://127.0.0.1:1/", port=1,
                status="运行中", process=proc))
            svc.bus.emit(HealthChanged("127.0.0.1", False, "x"))
            svc.bus.emit(HealthChanged("other", True, "x"))
            self.assertEqual(svc.drain(), [])

    def test_health_event_carries_full_detail(self):
        svc = self._running_service(status="无响应")
        svc.bus.emit(HealthChanged("127.0.0.1", True, "127.0.0.1"))
        events = svc.drain()
        hc = next(e for e in events if isinstance(e, HealthChanged))
        self.assertEqual(hc.bind, "127.0.0.1")
        self.assertEqual(hc.detail, "127.0.0.1")

    # ---------------- 进程退出 ----------------
    def test_instance_exit_marks_exited_and_stops(self):
        svc = self._running_service()
        svc.manager.states[0].process.running = False
        svc.bus.emit(ProcessExited("127.0.0.1"))
        events = svc.drain()
        st = svc.manager.states[0]
        self.assertEqual(st.status, "已退出")
        self.assertEqual(st.detail, "进程已退出")
        self.assertEqual(svc.snapshot().status, "已退出")
        self.assertEqual(svc.snapshot().level, "warn")
        self.assertFalse(svc.snapshot().busy)
        self.assertTrue(any(isinstance(e, ProcessExited) and e.bind == "127.0.0.1"
                            for e in events))
        self.assertTrue(any(isinstance(e, Log) and e.text == "dufs 进程已退出"
                            for e in events))

    def test_instance_exit_while_starting_keeps_state_only(self):
        svc = self._running_service()
        svc._starting = True
        svc.manager.states[0].process.running = False
        svc.bus.emit(ProcessExited("127.0.0.1"))
        events = svc.drain()
        self.assertEqual(svc.manager.states[0].status, "已退出")
        self.assertTrue(any(isinstance(e, ProcessExited) for e in events))
        self.assertFalse(any(isinstance(e, Log) and "dufs 进程已退出" in e.text
                             for e in events))

    def test_instance_exit_ignored_for_starting_or_stopped(self):
        for status in ("启动中", "已停止"):
            svc = self._running_service(status=status)
            svc.manager.states[0].process.running = False
            svc.bus.emit(ProcessExited("127.0.0.1"))
            self.assertEqual(svc.drain(), [])
            self.assertEqual(svc.manager.states[0].status, status)

    def test_instance_exit_failed_keeps_reason(self):
        svc = self._running_service(status="失败")
        svc.manager.states[0].process.running = False
        svc.bus.emit(ProcessExited("127.0.0.1"))
        events = svc.drain()
        self.assertTrue(any(isinstance(e, ProcessExited) for e in events))
        st = svc.manager.states[0]
        self.assertEqual(st.status, "失败")
        self.assertEqual(st.detail, "进程已退出")

    def test_instance_exit_partial_keeps_else_running(self):
        svc = self._running_service()
        svc.manager.states[0].process.running = False
        svc.manager.states.append(InstanceState(
            bind="10.0.0.2", label="", url="http://10.0.0.2:5123/", port=5123,
            status="运行中", process=FakeProc()))
        svc.bus.emit(ProcessExited("127.0.0.1"))
        events = svc.drain()
        self.assertEqual(svc.snapshot().status, "2 个中 1 个已启动")
        self.assertEqual(svc.snapshot().level, "warn")
        self.assertTrue(any(isinstance(e, Log) and "其余地址仍在运行" in e.text
                            for e in events))

    def test_instance_exit_ignored_when_process_still_running(self):
        svc = self._running_service()
        svc.bus.emit(ProcessExited("127.0.0.1"))
        self.assertEqual(svc.drain(), [])
        self.assertEqual(svc.manager.states[0].status, "运行中")

    def test_instance_exit_unknown_bind_ignored(self):
        svc = self._running_service()
        svc.bus.emit(ProcessExited("unknown"))
        self.assertEqual(svc.drain(), [])

    # ---------------- 事件泵 ----------------
    def test_drain_respects_budget(self):
        svc = make_service()
        for i in range(8):
            svc.bus.emit(Log(f"line-{i}"))
        first = svc.drain(3)
        self.assertEqual([e.text for e in first], ["line-0", "line-1", "line-2"])
        rest = svc.drain(100)
        self.assertEqual(len(rest), 5)

    def test_drain_isolates_handler_errors(self):
        svc = make_service()
        svc.bus.emit(Log("one"))
        svc.bus.emit(Log("two"))
        calls = {"n": 0}
        orig = svc._dispatch

        def flaky(event, events):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("bad event")
            orig(event, events)

        svc._dispatch = flaky
        with mock.patch("core.crashlog.write_report") as written:
            events = svc.drain()
        self.assertTrue(written.called)
        self.assertTrue(any(isinstance(e, Log) and "事件处理失败（Log）："
                            and "ValueError: bad event" in e.text for e in events))
        self.assertIn(Log("two"), events)
        self.assertIsNone(svc.bus.get_nowait())

    def test_drain_unknown_event_ignored(self):
        svc = make_service()
        svc.bus.emit(StateChanged("weird"))
        self.assertEqual(svc.drain(), [])

    def test_start_health_logs_and_multiple_monitors(self):
        monitors = []
        svc = make_service(monitors)
        svc.manager.states.extend([
            InstanceState(bind="127.0.0.1", label="", url="http://127.0.0.1:1/",
                          port=1, status="运行中", process=FakeProc()),
            InstanceState(bind="10.0.0.2", label="", url="http://10.0.0.2:1/",
                          port=1, status="运行中", process=FakeProc()),
        ])
        svc._start_health(self.cfg(binds=["127.0.0.1", "10.0.0.2"], port=1))
        self.assertEqual(len(monitors), 2)
        self.assertEqual(monitors[0].url, "http://127.0.0.1:1/__dufs__/health")
        self.assertEqual(monitors[1].url, "http://10.0.0.2:1/__dufs__/health")
        events = svc.drain()
        self.assertTrue(any("健康检查：每 2s HEAD 每个地址" in e.text
                            for e in events if isinstance(e, Log)))


class ImportWithoutTkTest(unittest.TestCase):
    """核心模块必须能在 tkinter 被屏蔽时导入（core 不再依赖 Tk）。"""

    def test_core_imports_with_tkinter_blocked(self):
        code = (
            "import os, sys\n"
            "sys.path.insert(0, os.getcwd())\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name == 'tkinter' or name.startswith('tkinter.'):\n"
            "            raise ImportError('tkinter blocked')\n"
            "        return None\n"
            "sys.meta_path.insert(0, Block())\n"
            "import core.service, core.instances, core.config, core.launch\n"
            "import core.server, core.health, core.crashlog, core.single_instance\n"
            "print('OK')\n"
        )
        import subprocess
        out = subprocess.run([sys.executable, "-I", "-c", code], cwd=str(REPO),
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "OK")

    def test_install_uses_injected_notifier_only(self):
        import io
        from contextlib import redirect_stderr
        from core import crashlog
        seen = []
        old_hook = sys.excepthook
        try:
            crashlog.install(popup=True, notifier=lambda t, m: seen.append((t, m)))
            try:
                with redirect_stderr(io.StringIO()):
                    raise RuntimeError("boom")
            except RuntimeError:
                with redirect_stderr(io.StringIO()):
                    sys.excepthook(*sys.exc_info())
        finally:
            sys.excepthook = old_hook
        self.assertTrue(seen)
        self.assertIn("Dufs GUI 出错了", seen[0][0])
        self.assertFalse(hasattr(crashlog, "_popup"), "crashlog 不应内置 Tk 弹窗")


class SingleInstanceTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "命名互斥量仅 Windows")
    def test_second_instance_detected(self):
        from core.single_instance import SingleInstance
        name = "Local\\DufsGuiTest-" + str(os.getpid())
        first = SingleInstance(name)
        try:
            self.assertFalse(first.already_running)
            second = SingleInstance(name)
            try:
                self.assertTrue(second.already_running)
            finally:
                second.close()
        finally:
            first.close()
        third = SingleInstance(name)
        try:
            self.assertFalse(third.already_running, "释放后应可重新获取")
        finally:
            third.close()


class StopOrderTest(unittest.TestCase):
    """InstanceManager.stop 先关闭共享 Job，再逐个停止进程。"""

    def test_job_closed_before_process_stop(self):
        from core import instances
        order = []

        class Job:
            def close(self):
                order.append("job")

        class Proc:
            def stop(self):
                order.append("proc")

        mgr = instances.InstanceManager(EventBus())
        mgr._job = Job()
        mgr.states = [instances.InstanceState(
            bind="127.0.0.1", label="", url="http://127.0.0.1:1/", port=1,
            status="运行中", process=Proc())]
        mgr.stop()
        self.assertEqual(order, ["job", "proc"])
        self.assertIsNone(mgr._job)


if __name__ == "__main__":
    unittest.main(verbosity=2)
