"""无界面服务 core.service 的单元测试。

不依赖 tkinter、不启动真实 dufs：把运行时、实例管理器、健康探测器替换为
轻量替身，验证工作线程单所有权、非阻塞命令、只读快照、事件契约、
满队列不阻塞与慢依赖不占界面线程。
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
                         StartFinished, StateChanged, Stopped)
from core.instances import InstanceState, InstanceStatus  # noqa: E402
from core.service import (SERVICE_STATUS_TEXT, Hooks, Level, Service,  # noqa: E402
                          ServiceStatus)


def wait_until(predicate, timeout: float = 3.0, interval: float = 0.002) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


class FakeProc:
    def __init__(self, running: bool = True, stop_delay: float = 0.0):
        self.running = running
        self.stopped = False
        self.stop_delay = stop_delay
        self.stop_thread = ""
        self.signal_thread = ""

    def signal_terminate(self):
        self.signal_thread = threading.current_thread().name

    def finish_stop(self, deadline=None):
        if self.stop_delay:
            time.sleep(self.stop_delay)
        self.stop_thread = threading.current_thread().name
        self.stopped = True
        self.running = False

    def stop(self):
        self.signal_terminate()
        self.finish_stop()

    def recent_output(self, _lines=0):
        return ""


class FakeInfo:
    def __init__(self, path="C:/fake/dufs.exe", version="v0.47.0"):
        self.path = Path(path)
        self.version = version


class FakeRuntime:
    def __init__(self, info=True, locate_delay: float = 0.0,
                 ensure_delay: float = 0.0):
        self.info = FakeInfo() if info else None
        self.semver = "v0.47.0"
        self.locate_delay = locate_delay
        self.ensure_delay = ensure_delay
        self.ensure_none = False
        self.adopt_error: Exception | None = None
        self.located = False
        self.adopted: list[str] = []

    def locate(self, cancel=None):
        if self.locate_delay:
            if cancel is not None:
                if cancel.wait(self.locate_delay):
                    from core.cancel import Cancelled
                    raise Cancelled()
            else:
                time.sleep(self.locate_delay)
        self.located = True
        return self.info

    def ensure(self, cancel=None):
        if self.ensure_delay:
            time.sleep(self.ensure_delay)
        if self.ensure_none:
            self.info = None
        return self.info

    def adopt(self, path, cancel=None):
        self.adopted.append(str(path))
        if self.adopt_error is not None:
            raise self.adopt_error
        self.info = FakeInfo(path)
        return self.info


def running_state(bind="127.0.0.1", label="", **kw) -> InstanceState:
    base = dict(
        bind=bind, label=label, url=f"http://{bind}:5123/", port=5123,
        status=InstanceStatus.RUNNING, process=FakeProc())
    base.update(kw)
    return InstanceState(**base)


class FakeManager:
    def __init__(self):
        self.bus: EventBus | None = None
        self.states: list[InstanceState] = []
        self.stopped = False
        self.start_args = None
        self.start_result = "ok"
        self.raise_start: Exception | None = None
        self.start_delay = 0.0
        self.stop_delay = 0.0
        self.start_thread = ""
        self.stop_thread = ""
        self.add_args = None
        self.removed: list[list[str]] = []
        self._on_start = None

    @property
    def running_states(self):
        return [s for s in self.states if s.running]

    @property
    def running(self):
        return bool(self.running_states)

    def failed_states(self):
        return [s for s in self.states if s.status is InstanceStatus.FAILED]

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

    def start(self, binary, plans, labels=None, wait=0.0, cancel=None):
        self.start_thread = threading.current_thread().name
        self.start_args = (binary, plans, labels, wait)
        self.stopped = False
        self.states = []
        if self.start_delay:
            if cancel is not None and cancel.wait(self.start_delay):
                return "已取消启动"
            if cancel is None:
                time.sleep(self.start_delay)
        if self.raise_start is not None:
            raise self.raise_start
        if self._on_start is not None:
            self._on_start(self)
        return self.start_result

    def stop(self):
        self.stop_thread = threading.current_thread().name
        self.stopped = True
        if self.stop_delay:
            time.sleep(self.stop_delay)
        for st in self.states:
            if st.process is not None:
                st.process.stop()
                st.process = None
            if st.status is not InstanceStatus.IDLE:
                st.status = InstanceStatus.STOPPED
            st.detail = ""

    def add_binds(self, binary, plans, labels=None, wait=0.0, cancel=None):
        self.add_args = (binary, plans, labels, wait)
        added = []
        for plan in plans:
            st = InstanceState(
                bind=plan.bind, label=(labels or {}).get(plan.bind, plan.bind),
                url=plan.url, port=plan.port, status=InstanceStatus.RUNNING,
                process=FakeProc(), plan=plan)
            added.append(st)
        self.states.extend(added)
        return f"{len(added)} 个地址均已启动"

    def remove_binds(self, binds, timeout=0.0):
        wanted = set(binds)
        self.removed.append(list(binds))
        removed = [s for s in self.states if s.bind in wanted]
        self.states = [s for s in self.states if s.bind not in wanted]
        for st in removed:
            if st.process is not None:
                st.process.stop()
                st.process = None
            st.status = InstanceStatus.STOPPED
        return removed


class FakeMonitor:
    def __init__(self, url_getter, emit):
        self.url = url_getter()
        self.emit = emit
        self.interval = 2.0
        self.failure_threshold = 3
        self.started = False
        self.stopped = False
        self.stop_delay = 0.0
        self.stop_timeout = None

    def start(self):
        self.started = True

    def request_stop(self):
        self.stopped = True

    def join(self, timeout=None):
        if self.stop_delay:
            time.sleep(self.stop_delay if timeout is None
                       else min(self.stop_delay, timeout))
        return False

    def stop(self, timeout=0.0):
        self.request_stop()
        self.join(timeout)
        self.stop_timeout = timeout


def _new_monitor(monitors, g, e):
    m = FakeMonitor(g, e)
    if monitors is not None:
        monitors.append(m)
    return m


class HooksSpy:
    def __init__(self, confirm=True, pick_path=""):
        self.confirms = []
        self.errors = []
        self.picked = 0
        self._confirm = confirm
        self._pick_path = pick_path

    def hooks(self):
        return Hooks(confirm=self.confirm, error=self.error, pick_dufs=self.pick)

    def confirm(self, title, message, ok_text, destructive):
        self.confirms.append((title, message, ok_text, destructive))
        return self._confirm

    def error(self, title, message):
        self.errors.append((title, message))

    def pick(self):
        self.picked += 1
        return self._pick_path


class Harness:
    """把 Service 与替身组装在一起，并等待初始运行时定位完成。"""

    def __init__(self, monitors=None, *, runtime=None, manager=None,
                 wait: float = 5.0, log_maxsize: int | None = None,
                 health_factory=None, wait_ready: bool = True):
        self.monitors = [] if monitors is None else monitors
        self.runtime = runtime or FakeRuntime()
        self.manager = manager or FakeManager()

        def factory(bus):
            self.manager.bus = bus
            return self.manager

        hf = health_factory or (
            lambda g, e: _new_monitor(self.monitors, g, e))
        self.svc = Service(
            wait=wait, runtime=self.runtime, manager_factory=factory,
            health_factory=hf, log_maxsize=log_maxsize)
        if wait_ready:
            assert wait_until(lambda: self.svc.snapshot().runtime_checked), \
                "初始运行时定位未完成"

    def close(self) -> None:
        self.svc.request_shutdown()
        wait_until(lambda: not self.svc._worker.is_alive(), timeout=2.0)


class ServiceTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.share = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def make(self, *args, **kwargs) -> Harness:
        h = Harness(*args, **kwargs)
        self.addCleanup(h.close)
        return h

    def cfg(self, **kw):
        base = dict(share_path=self.share, bind="127.0.0.1", binds=["127.0.0.1"],
                    port=5123, custom_ui=False)
        base.update(kw)
        return ServerConfig(**base)

    def drain_until(self, h, predicate, timeout=3.0):
        events = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            events.extend(h.svc.drain(400))
            if predicate(events):
                return events
            time.sleep(0.003)
        return events

    def flush(self, h, timeout=2.0):
        """插入一条标记日志并等它回到界面，确保此前的事件已处理。"""
        marker = "\u2014flush\u2014"
        h.manager.bus.emit(Log(marker))
        return self.drain_until(
            h, lambda es: any(isinstance(e, Log) and e.text == marker for e in es),
            timeout)

    def start_running(self, h, states=None, binds=None, labels=None, cfg=None,
                      timeout=3.0):
        if states is None:
            states = [running_state()]
        if states:
            h.manager._on_start = lambda m: setattr(m, "states", list(states))
        if binds is None:
            binds = [s.bind for s in states] or ["127.0.0.1"]
        cfg = cfg or self.cfg(binds=binds, bind=binds[0])
        spy = HooksSpy()
        self.assertTrue(h.svc.request_start(
            cfg, labels or {}, hooks=spy.hooks()))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es), timeout)
        return cfg, spy, events


class InitialStateTest(ServiceTestBase):
    def test_initial_snapshot_idle(self):
        h = self.make()
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.IDLE)
        self.assertEqual(snap.status_text, "未启动")
        self.assertIs(snap.level, Level.IDLE)
        self.assertFalse(snap.busy)
        self.assertFalse(snap.starting)
        self.assertFalse(snap.stopping)
        self.assertFalse(snap.running)
        self.assertFalse(h.svc.active)
        self.assertEqual(snap.status_text, SERVICE_STATUS_TEXT[ServiceStatus.IDLE])
        self.assertTrue(snap.runtime_checked)
        self.assertTrue(snap.runtime_path)
        self.assertEqual(snap.runtime_version, "v0.47.0")
        self.assertEqual(snap.states, ())
        self.assertEqual(snap.failures_text, "")
        self.assertEqual(snap.running_urls, ())

    def test_runtime_locate_runs_off_calling_thread(self):
        rt = FakeRuntime(locate_delay=0.3)
        manager = FakeManager()

        def factory(bus):
            manager.bus = bus
            return manager

        t0 = time.perf_counter()
        svc = Service(runtime=rt, manager_factory=factory)
        self.addCleanup(lambda: (svc.request_shutdown(),
                                 wait_until(lambda: not svc._worker.is_alive())))
        self.assertLess(time.perf_counter() - t0, 0.05,
                        "Service 构造不应等待 dufs 定位/版本探测")
        self.assertFalse(svc.snapshot().runtime_checked)
        spy = HooksSpy()
        self.assertFalse(svc.request_start(self.cfg(), hooks=spy.hooks()))
        events = svc.drain()
        self.assertTrue(any(isinstance(e, Log) and "正在检查" in e.text
                            for e in events))
        self.assertTrue(wait_until(lambda: svc.snapshot().runtime_checked, 2.0))
        self.assertTrue(svc.snapshot().runtime_path)

    def test_runtime_locate_failure_keeps_worker_alive(self):
        class BadRuntime(FakeRuntime):
            def locate(self):
                raise OSError("盘符不可用")

        h = self.make(runtime=BadRuntime(info=False))
        snap = h.svc.snapshot()
        self.assertTrue(snap.runtime_checked)
        self.assertEqual(snap.runtime_path, "")
        events = h.svc.drain()
        self.assertTrue(any("定位 dufs 失败" in e.text
                            for e in events if isinstance(e, Log)))


class StartValidationTest(ServiceTestBase):
    def test_start_without_binds_logged(self):
        h = self.make()
        spy = HooksSpy()
        ok = h.svc.request_start(self.cfg(binds=[], bind=""), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(spy.errors, [])
        events = h.svc.drain()
        self.assertTrue(any(isinstance(e, Log) and "已取消启动" in e.text
                            for e in events))
        self.assertIs(h.svc.snapshot().status, ServiceStatus.IDLE)
        self.assertIsNone(h.manager.start_args)

    def test_start_with_port_error_calls_error_hook(self):
        h = self.make()
        spy = HooksSpy()
        ok = h.svc.request_start(self.cfg(), port_error="端口不能为空",
                                 hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(len(spy.errors), 1)
        self.assertEqual(spy.errors[0][0], "配置有误")
        self.assertIn("端口不能为空", spy.errors[0][1])
        self.assertFalse(h.svc.snapshot().starting)

    def test_start_with_invalid_config_errors(self):
        h = self.make()
        spy = HooksSpy()
        ok = h.svc.request_start(self.cfg(share_path=""), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertTrue(spy.errors)
        self.assertIsNone(h.manager.start_args)

    def test_start_missing_dufs_declined(self):
        h = self.make(runtime=FakeRuntime(info=False))
        spy = HooksSpy(confirm=False)
        ok = h.svc.request_start(self.cfg(), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(spy.picked, 0)
        self.assertEqual(spy.confirms[0][0], "缺少 dufs")
        self.assertFalse(h.svc.snapshot().starting)

    def test_start_missing_dufs_pick_without_path(self):
        h = self.make(runtime=FakeRuntime(info=False))
        spy = HooksSpy(confirm=True, pick_path="")
        self.assertFalse(h.svc.request_start(self.cfg(), hooks=spy.hooks()))
        self.assertEqual(spy.picked, 1)
        self.assertEqual(h.runtime.adopted, [])

    def test_start_missing_dufs_picked_adopts_then_starts(self):
        rt = FakeRuntime(info=False)
        h = self.make(runtime=rt)
        h.manager._on_start = lambda m: m.states.extend([running_state()])
        h.manager.start_result = "1 个地址均已启动"
        spy = HooksSpy(confirm=True, pick_path="C:/picked/dufs.exe")
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=spy.hooks()))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es))
        self.assertEqual(spy.picked, 1)
        self.assertEqual(rt.adopted, ["C:/picked/dufs.exe"])
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("已更换 dufs" in x for x in logs))
        self.assertTrue(any("1 个地址均已启动" in x for x in logs))
        self.assertIs(h.svc.snapshot().status, ServiceStatus.RUNNING)
        self.assertTrue(wait_until(lambda: h.monitors and h.monitors[0].started))

    def test_start_symlink_confirm_declined(self):
        h = self.make()
        spy = HooksSpy(confirm=False)
        ok = h.svc.request_start(self.cfg(allow_symlink=True), hooks=spy.hooks())
        self.assertFalse(ok)
        self.assertEqual(spy.confirms[-1][0], "安全提示")
        self.assertFalse(h.svc.snapshot().starting)
        self.assertIsNone(h.manager.start_args)

    def test_start_while_busy_rejected(self):
        h = self.make()
        h.manager.start_delay = 0.1
        h.manager._on_start = lambda m: m.states.extend([running_state()])
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        self.assertTrue(wait_until(lambda: h.svc.snapshot().starting, 2.0))
        spy = HooksSpy()
        self.assertFalse(h.svc.request_start(self.cfg(), hooks=spy.hooks()))
        self.assertEqual(spy.errors, [])
        self.assertTrue(wait_until(
            lambda: h.svc.snapshot().status is ServiceStatus.RUNNING, 2.0))

    def test_skin_dir_prefers_custom_assets(self):
        h = self.make()
        self.assertEqual(h.svc.skin_dir(self.cfg(assets_dir=" D:/skin ")), "D:/skin")

    def test_skin_dir_builtin_fallback_and_error(self):
        h = self.make()
        with mock.patch("core.service.webui_dir", return_value=Path("D:/webui")):
            self.assertEqual(h.svc.skin_dir(self.cfg()),
                             str(Path("D:/webui")))
        with mock.patch("core.service.webui_dir", side_effect=RuntimeError("no")):
            self.assertEqual(h.svc.skin_dir(self.cfg()), "")

    def test_worker_fatal_error_reported(self):
        class BrokenService(Service):
            def _locate_runtime(self):
                raise RuntimeError("早期失败")

        rt = FakeRuntime()
        manager = FakeManager()
        with mock.patch("core.crashlog.write_report") as report:
            svc = BrokenService(runtime=rt, manager_factory=lambda bus: manager)
            self.addCleanup(lambda: (svc.request_shutdown(),
                                     wait_until(lambda: not svc._worker.is_alive())))
            events = []
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and not events:
                events.extend(svc.drain(400))
                time.sleep(0.005)
            snap = svc.snapshot()
            spy = HooksSpy()
            self.assertFalse(svc.request_start(self.cfg(), hooks=spy.hooks()))
            events.extend(svc.drain(400))
        errs = [e for e in events if e.__class__.__name__ == "ErrorOccurred"]
        self.assertTrue(errs)
        self.assertEqual(errs[0].title, "后台服务出错")
        self.assertIn("RuntimeError: 早期失败", errs[0].message)
        self.assertTrue(report.called)
        self.assertIs(snap.status, ServiceStatus.FAILED)
        self.assertTrue(snap.fatal)
        self.assertIn("请重启程序", snap.status_text)
        self.assertIsNone(manager.start_args)

    def test_start_missing_directory_error_arrives_from_worker(self):
        h = self.make()
        missing = str(Path(self.share) / "missing")
        spy = HooksSpy()
        # 目录存在性属 I/O，不在界面线程同步校验；由工作线程报错
        self.assertTrue(h.svc.request_start(
            self.cfg(share_path=missing), hooks=spy.hooks()))
        self.assertEqual(spy.errors, [])
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es))
        errs = [e for e in events if e.__class__.__name__ == "ErrorOccurred"]
        self.assertTrue(errs)
        self.assertEqual(errs[0].title, "配置有误")
        self.assertIn("目录不存在", errs[0].message)
        self.assertIs(h.svc.snapshot().status, ServiceStatus.IDLE)
        self.assertFalse(h.svc.snapshot().starting)

    def test_start_builds_plans_only_on_worker_thread(self):
        from core import service as service_mod
        h = self.make()
        h.manager._on_start = lambda m: m.states.append(running_state())
        threads = []
        real = service_mod.build_launch_plans

        def wrapped(*args, **kwargs):
            threads.append(threading.current_thread().name)
            return real(*args, **kwargs)

        with mock.patch.object(service_mod, "build_launch_plans", side_effect=wrapped):
            self.assertTrue(h.svc.request_start(
                self.cfg(), hooks=HooksSpy().hooks()))
            self.drain_until(
                h, lambda es: any(isinstance(e, StartFinished) for e in es))
        self.assertEqual(threads, ["dufs-service"],
                         "启动计划构建/文件检查只能在服务工作线程执行")


class StartFlowTest(ServiceTestBase):
    def test_start_success_flow(self):
        h = self.make()
        h.manager._on_start = lambda m: m.states.append(
            running_state(label="回环"))
        h.manager.start_result = "1 个地址均已启动"
        cfg = self.cfg(auth_user="alice", auth_pass="s3cret")
        spy = HooksSpy()
        self.assertTrue(h.svc.request_start(
            cfg, {"127.0.0.1": "回环"}, hooks=spy.hooks()))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es))
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("访问口令：已启用（用户名 alice）" in x for x in logs))
        self.assertTrue(any(x.startswith("[命令]") for x in logs))
        self.assertTrue(all("s3cret" not in x for x in logs), "命令日志必须脱敏")
        self.assertIn("1 个地址均已启动", logs)
        self.assertTrue(any("已启动：回环 · http://127.0.0.1:5123/" in x
                            for x in logs))
        self.assertTrue(any(isinstance(e, StartFinished) for e in events))
        self.assertTrue(any(isinstance(e, StateChanged) for e in events))

        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.RUNNING)
        self.assertEqual(snap.status_text, "运行中")
        self.assertIs(snap.level, Level.RUN)
        self.assertTrue(snap.running)
        self.assertTrue(snap.busy)
        self.assertFalse(snap.starting)
        self.assertEqual(len(snap.states), 1)
        self.assertEqual(snap.states[0].status_text, "运行中")
        self.assertEqual(snap.states[0].display, "回环")
        self.assertEqual(snap.running_urls, ("http://127.0.0.1:5123/",))
        self.assertEqual(h.monitors[0].url, cfg.health_url(bind="127.0.0.1"))
        self.assertTrue(h.monitors[0].started)
        self.assertTrue(any("健康检查：每 2s HEAD 每个地址" in x for x in logs))
        self.assertEqual(h.manager.start_args[2], {"127.0.0.1": "回环"})
        self.assertEqual(h.manager.start_thread, "dufs-service")

    def test_start_partial_failure(self):
        h = self.make()
        h.manager.start_result = "2 个中 1 个已启动，1 个失败：b（端口占用）"

        def on_start(m):
            m.states.extend([
                running_state(bind="a", label="A", url="http://a:1/", port=1),
                InstanceState(bind="b", label="B", url="http://b:1/", port=1,
                              status=InstanceStatus.FAILED, detail="端口占用",
                              process=FakeProc(False)),
            ])

        h.manager._on_start = on_start
        events = self.start_running(h, states=[], cfg=self.cfg())[2]
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("B：端口占用" in x for x in logs))
        self.assertTrue(any(isinstance(e, StartFinished) for e in events))
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.RUNNING)
        self.assertEqual(snap.status_text, "2 个中 1 个已启动 · 1 个失败")
        self.assertIs(snap.level, Level.WARN)
        self.assertTrue(snap.running)
        self.assertIn("B：端口占用", snap.failures_text)

    def test_start_all_failed(self):
        h = self.make()
        h.manager.start_result = "1 个地址全部启动失败：127.0.0.1（端口占用）"

        def on_start(m):
            m.states.append(InstanceState(
                bind="127.0.0.1", label="", url="http://127.0.0.1:5123/",
                port=5123, status=InstanceStatus.FAILED, detail="端口占用",
                process=FakeProc(False)))

        h.manager._on_start = on_start
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es))
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("127.0.0.1：端口占用" in x for x in logs))
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.FAILED)
        self.assertEqual(snap.status_text, "启动失败")
        self.assertIs(snap.level, Level.ERR)
        self.assertEqual(h.monitors, [], "失败时不应启动健康检查")
        self.assertFalse(snap.busy)

    def test_start_worker_exception_becomes_summary(self):
        h = self.make()
        h.manager.raise_start = RuntimeError("boom")
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es))
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("启动异常：RuntimeError: boom" in x for x in logs))
        self.assertIs(h.svc.snapshot().status, ServiceStatus.FAILED)

    def test_start_ensure_missing_emits_error(self):
        rt = FakeRuntime(info=True)
        rt.ensure_none = True
        h = self.make(runtime=rt)
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StartFinished) for e in es))
        errs = [e for e in events if e.__class__.__name__ == "ErrorOccurred"]
        self.assertTrue(errs)
        self.assertEqual(errs[0].title, "缺少 dufs")
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertTrue(any("未找到 dufs 可执行文件" in x for x in logs))
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.IDLE)
        self.assertFalse(snap.busy)

    def test_start_preflight_heavy_work_does_not_block_ui(self):
        rt = FakeRuntime(ensure_delay=0.3)
        h = self.make(runtime=rt)
        h.manager._on_start = lambda m: m.states.append(running_state())
        skin = Path(self.share) / "skin"
        skin.mkdir()
        (skin / "index.html").write_text("<html></html>", encoding="utf-8")
        overlay = mock.Mock(assets_dir=str(skin), notes=["已注入标题"],
                            applied=True)
        slow_overlay = lambda *a, **k: (time.sleep(0.3), overlay)[1]
        with mock.patch("core.service.webtweak.prepare_overlay", slow_overlay):
            t0 = time.perf_counter()
            ok = h.svc.request_start(self.cfg(custom_ui=True), hooks=HooksSpy().hooks())
            elapsed = time.perf_counter() - t0
            self.assertTrue(ok)
            self.assertLess(elapsed, 0.05,
                            "runtime.ensure/overlay 不得在界面线程执行")
            self.assertTrue(wait_until(
                lambda: h.svc.snapshot().status is ServiceStatus.RUNNING, 3.0))
        self.assertEqual(h.manager.start_thread, "dufs-service")
        logs = [e.text for e in h.svc.drain(1000) if isinstance(e, Log)]
        self.assertTrue(any("[网页] 已注入标题" in x for x in logs))

    def test_default_health_factory_path(self):
        rt = FakeRuntime()
        manager = FakeManager()
        manager._on_start = lambda m: m.states.append(running_state())
        monitors = []

        def factory(bus):
            manager.bus = bus
            return manager

        svc = Service(wait=2.0, runtime=rt, manager_factory=factory)
        self.addCleanup(lambda: (svc.request_shutdown(),
                                 wait_until(lambda: not svc._worker.is_alive())))
        self.assertTrue(wait_until(lambda: svc.snapshot().runtime_checked))
        with mock.patch(
                "core.health.HealthMonitor",
                side_effect=lambda g, e: (monitors.append(FakeMonitor(g, e))
                                          or monitors[-1])):
            self.assertTrue(svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
            self.assertTrue(wait_until(
                lambda: svc.snapshot().status is ServiceStatus.RUNNING, 2.0))
        self.assertEqual(len(monitors), 1)
        # 默认工厂传入的 emit 回调应把健康事件送进服务工作线程
        monitors[0].emit(True, "HTTP 200")
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and not svc._worker.is_alive():
            time.sleep(0.01)
        self.assertTrue(svc._worker.is_alive())

    def test_start_health_logs_and_multiple_monitors(self):
        h = self.make()
        states = [running_state(bind="127.0.0.1", url="http://127.0.0.1:1/", port=1),
                  running_state(bind="10.0.0.2", url="http://10.0.0.2:1/", port=1)]
        self.start_running(h, states=states,
                           binds=["127.0.0.1", "10.0.0.2"],
                           cfg=self.cfg(binds=["127.0.0.1", "10.0.0.2"], port=1))
        self.assertEqual(len(h.monitors), 2)
        self.assertEqual(h.monitors[0].url,
                         "http://127.0.0.1:1/__dufs__/health")
        self.assertEqual(h.monitors[1].url,
                         "http://10.0.0.2:1/__dufs__/health")


class StopFlowTest(ServiceTestBase):
    def test_stop_clears_health_and_logs(self):
        h = self.make()
        self.start_running(h)
        self.assertTrue(h.monitors[0].started)
        self.assertTrue(h.svc.request_stop())
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Stopped) for e in es))
        self.assertTrue(h.manager.stopped)
        self.assertTrue(h.monitors[0].stopped)
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.IDLE)
        self.assertEqual(snap.status_text, "未启动")
        self.assertIs(snap.level, Level.IDLE)
        self.assertFalse(snap.busy)
        self.assertEqual(snap.failures_text, "")
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertIn("已停止服务", logs)
        self.assertEqual(h.manager.stop_thread, "dufs-service")

    def test_request_stop_when_idle_returns_false(self):
        h = self.make()
        self.assertFalse(h.svc.request_stop())
        self.assertEqual(h.svc.snapshot().status_text, "未启动")

    def test_stop_during_start_cancels_after_start_finishes(self):
        h = self.make()
        h.manager.start_delay = 0.1
        h.manager._on_start = lambda m: m.states.append(running_state())
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        self.assertTrue(wait_until(lambda: h.svc.snapshot().starting, 2.0))
        self.assertTrue(h.svc.request_stop())
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Stopped) for e in es), 4.0)
        self.assertTrue(h.manager.stopped)
        self.assertIs(h.svc.snapshot().status, ServiceStatus.IDLE)
        logs = [e.text for e in events if isinstance(e, Log)]
        self.assertIn("已停止服务", logs)

    def test_stop_during_slow_start_cancels_promptly(self):
        h = self.make()
        h.manager.start_delay = 0.8
        h.manager._on_start = lambda m: m.states.append(running_state())
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        self.assertTrue(wait_until(lambda: h.svc.snapshot().starting, 2.0))
        t0 = time.perf_counter()
        self.assertTrue(h.svc.request_stop())
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Stopped) for e in es), 2.0)
        elapsed = time.perf_counter() - t0
        self.assertTrue(any(isinstance(e, Stopped) for e in events))
        self.assertLess(elapsed, 0.25,
                        f"取消启动应立即生效，实际等待 {elapsed:.3f}s")
        self.assertTrue(h.manager.stopped)
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.IDLE)
        self.assertFalse(snap.starting)
        self.assertFalse(snap.busy)
        self.assertTrue(h.svc._worker.is_alive())

    def test_shutdown_during_runtime_locate_cancels_and_exits(self):
        h = self.make(runtime=FakeRuntime(locate_delay=2.0))
        time.sleep(0.05)
        t0 = time.perf_counter()
        h.svc.request_shutdown()
        self.assertTrue(h.svc.wait_closed(1.0))
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.35,
                        f"关闭应取消运行环境定位，实际 {elapsed:.3f}s")

    def test_shutdown_during_slow_start_cancels_and_exits(self):
        h = self.make()
        h.manager.start_delay = 2.0
        h.manager._on_start = lambda m: m.states.append(running_state())
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        self.assertTrue(wait_until(lambda: h.svc.snapshot().starting, 2.0))
        t0 = time.perf_counter()
        h.svc.request_shutdown()
        self.assertTrue(h.svc.wait_closed(1.0))
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.35, f"关闭应取消启动并快速退出，实际 {elapsed:.3f}s")
        self.assertTrue(h.manager.stopped)
        self.assertFalse(h.manager.running)

    def test_stop_health_tolerates_monitor_errors(self):
        class BadMonitor(FakeMonitor):
            def request_stop(self):
                raise RuntimeError("stop failed")

        h = self.make(health_factory=lambda g, e: BadMonitor(g, e))
        self.start_running(h)
        self.assertIs(h.svc.snapshot().status, ServiceStatus.RUNNING)
        self.assertTrue(h.svc.request_stop())
        self.drain_until(h, lambda es: any(isinstance(e, Stopped) for e in es))
        self.assertTrue(h.manager.stopped)
        self.assertIs(h.svc.snapshot().status, ServiceStatus.IDLE)

    def test_shutdown_sets_closing_and_returns_immediately(self):
        h = self.make()
        h.manager._on_start = lambda m: m.states.append(running_state())
        h.manager.stop_delay = 0.3
        self.assertTrue(h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks()))
        self.assertTrue(wait_until(
            lambda: h.svc.snapshot().status is ServiceStatus.RUNNING, 2.0))
        h.svc.drain()
        t0 = time.perf_counter()
        h.svc.request_shutdown()
        self.assertLess(time.perf_counter() - t0, 0.02)
        self.assertEqual(h.svc.drain(), [])
        self.assertTrue(wait_until(lambda: h.manager.stopped, 2.0))
        self.assertTrue(wait_until(lambda: not h.svc._worker.is_alive(), 2.0))

    def test_slow_monitors_stop_concurrently_not_ui_thread(self):
        h = self.make()
        binds = ["127.0.0.1", "127.0.0.2", "127.0.0.3", "127.0.0.4"]
        states = [running_state(bind=b, url=f"http://{b}:5123/", port=5123)
                  for b in binds]
        cfg = self.cfg(binds=binds, port=5123)
        self.start_running(h, states=states, binds=binds, cfg=cfg)
        self.assertEqual(len(h.monitors), 4)
        for m in h.monitors:
            m.stop_delay = 0.55
        t0 = time.perf_counter()
        self.assertTrue(h.svc.request_stop())
        ui_elapsed = time.perf_counter() - t0
        self.assertLess(ui_elapsed, 0.02, "request_stop 不得阻塞界面线程")
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Stopped) for e in es), 2.0)
        total = time.perf_counter() - t0
        self.assertTrue(any(isinstance(e, Stopped) for e in events))
        self.assertLess(total, 1.2, "4 个探测器应并行停止，不能按 4×0.55s 叠加")
        self.assertTrue(wait_until(lambda: all(m.stopped for m in h.monitors), 1.0))
        self.assertEqual(h.manager.stop_thread, "dufs-service")

    def test_slow_process_stop_does_not_block_ui(self):
        h = self.make()
        states = [running_state(bind=f"127.0.0.{i}", url=f"http://127.0.0.{i}:1/",
                                port=1, process=FakeProc(stop_delay=0.25))
                  for i in range(1, 5)]
        binds = [s.bind for s in states]
        procs = [s.process for s in states]
        self.start_running(h, states=states, binds=binds,
                           cfg=self.cfg(binds=binds, port=1))
        t0 = time.perf_counter()
        self.assertTrue(h.svc.request_stop())
        self.assertLess(time.perf_counter() - t0, 0.02)
        t1 = time.perf_counter()
        h.svc.drain(400)
        self.assertLess(time.perf_counter() - t1, 0.05)
        self.drain_until(h, lambda es: any(isinstance(e, Stopped) for e in es), 3.0)
        self.assertTrue(all(s.process is None for s in states))
        self.assertTrue(all(p.stop_thread == "dufs-service" for p in procs),
                        "进程 stop 必须在服务工作线程执行")


class ConcurrencyTest(ServiceTestBase):
    def test_start_stop_cycles_only_mutate_on_worker_thread(self):
        h = self.make()
        h.manager.start_delay = 0.001
        h.manager._on_start = lambda m: m.states.append(running_state())
        threads = set()
        errors = []
        for _ in range(100):
            spy = HooksSpy()
            self.assertTrue(h.svc.request_start(self.cfg(), hooks=spy.hooks()))
            self.assertTrue(wait_until(
                lambda: h.svc.snapshot().starting or h.svc.snapshot().running,
                2.0))
            self.assertTrue(wait_until(lambda: bool(h.manager.start_thread), 2.0),
                            "启动命令应已进入 manager.start")
            threads.add(h.manager.start_thread)
            h.svc.request_stop()
            self.assertTrue(wait_until(
                lambda: h.svc.snapshot().status is ServiceStatus.IDLE
                and not h.svc.snapshot().busy, 2.0))
            threads.add(h.manager.stop_thread)
            for e in h.svc.drain(400):
                if e.__class__.__name__ == "ErrorOccurred":
                    errors.append(e)
        self.assertEqual(threads, {"dufs-service"},
                         "实例状态只能由服务工作线程修改")
        self.assertEqual(errors, [])
        self.assertTrue(h.svc._worker.is_alive())


class FaultIsolationTest(ServiceTestBase):
    def test_inbound_event_error_does_not_kill_worker(self):
        h = self.make()
        self.start_running(h)
        with mock.patch("core.crashlog.write_report") as report, \
                mock.patch.object(h.svc, "_on_health",
                                  side_effect=RuntimeError("bad event")):
            h.manager.bus.emit(HealthChanged("127.0.0.1", False, "x"))
            events = self.drain_until(
                h, lambda es: any(e.__class__.__name__ == "ErrorOccurred"
                                  for e in es))
        errs = [e for e in events if e.__class__.__name__ == "ErrorOccurred"]
        self.assertTrue(errs)
        self.assertEqual(errs[0].title, "后台事件处理失败")
        self.assertIn("RuntimeError: bad event", errs[0].message)
        self.assertTrue(report.called)
        self.assertTrue(h.svc._worker.is_alive())
        # 后续事件仍由同一工作线程处理
        logs = self.flush(h)
        self.assertTrue(any(isinstance(e, Log) and e.text == "\u2014flush\u2014"
                            for e in logs))


class HealthTest(ServiceTestBase):
    def _emit(self, h, bind, ok, detail):
        h.manager.bus.emit(HealthChanged(bind, ok, detail))

    def test_health_fail_transitions_to_unresponsive(self):
        h = self.make()
        self.start_running(h, states=[running_state(label="回环")])
        self._emit(h, "127.0.0.1", False, "timed out")
        events = self.drain_until(
            h, lambda es: any(isinstance(e, HealthChanged) for e in es))
        self.assertTrue(wait_until(
            lambda: h.svc.snapshot().status is ServiceStatus.UNRESPONSIVE, 1.0))
        snap = h.svc.snapshot()
        self.assertEqual(snap.status_text, "所有地址无响应 · 进程仍在")
        self.assertIs(snap.level, Level.WARN)
        self.assertEqual(snap.states[0].status, InstanceStatus.UNRESPONSIVE)
        self.assertEqual(snap.states[0].status_text, "无响应")
        self.assertTrue(any(isinstance(e, HealthChanged) and not e.ok
                            and e.detail == "timed out" for e in events))
        self.assertTrue(any(isinstance(e, Log) and "服务无响应：健康检查连续失败"
                            in e.text for e in events))
        self.assertTrue(any(isinstance(e, StateChanged) for e in events))

    def test_health_fail_partial(self):
        h = self.make()
        states = [running_state(label="回环"),
                  running_state(bind="10.0.0.2", label="")]
        self.start_running(h, states=states, binds=["127.0.0.1", "10.0.0.2"])
        self._emit(h, "127.0.0.1", False, "HTTP 500")
        events = self.drain_until(
            h, lambda es: any(isinstance(e, HealthChanged) for e in es))
        self.assertEqual(h.svc.snapshot().status_text, "部分地址无响应 · 进程仍在")
        self.assertTrue(any("HTTP 500" in e.text
                            for e in events if isinstance(e, Log)))

    def test_health_ok_recovers(self):
        h = self.make()
        state = running_state(label="回环", status=InstanceStatus.UNRESPONSIVE)
        self.start_running(h, states=[state])
        self._emit(h, "127.0.0.1", True, "HTTP 200")
        events = self.drain_until(
            h, lambda es: any(isinstance(e, HealthChanged) for e in es))
        snap = h.svc.snapshot()
        self.assertIs(snap.status, ServiceStatus.RUNNING)
        self.assertEqual(snap.status_text, "运行中 · 1 个地址")
        self.assertIs(snap.level, Level.RUN)
        self.assertEqual(snap.states[0].status, InstanceStatus.RUNNING)
        self.assertEqual(snap.states[0].detail, "")
        self.assertTrue(any(isinstance(e, HealthChanged) and e.ok for e in events))
        self.assertTrue(any("服务已恢复响应" in e.text
                            for e in events if isinstance(e, Log)))

    def test_health_ok_ignored_when_already_running(self):
        h = self.make()
        self.start_running(h)
        self._emit(h, "127.0.0.1", True, "HTTP 200")
        events = self.flush(h)
        self.assertFalse(any(isinstance(e, (HealthChanged, StateChanged))
                             for e in events))

    def test_health_fail_ignored_when_not_running(self):
        h = self.make()
        state = running_state(status=InstanceStatus.UNRESPONSIVE)
        self.start_running(h, states=[state])
        self._emit(h, "127.0.0.1", False, "HTTP 500")
        events = self.flush(h)
        self.assertFalse(any(isinstance(e, (HealthChanged, StateChanged))
                             for e in events))

    def test_health_ignored_without_alive_process(self):
        h = self.make()
        state = running_state(status=InstanceStatus.UNRESPONSIVE,
                              process=FakeProc(running=False))
        self.start_running(h, states=[state])
        self._emit(h, "127.0.0.1", False, "x")
        self._emit(h, "other", True, "x")
        events = self.flush(h)
        self.assertFalse(any(isinstance(e, (HealthChanged, StateChanged))
                             for e in events))

    def test_health_event_carries_full_detail(self):
        h = self.make()
        self.start_running(h, states=[running_state(status=InstanceStatus.UNRESPONSIVE)])
        self._emit(h, "127.0.0.1", True, "127.0.0.1")
        events = self.drain_until(
            h, lambda es: any(isinstance(e, HealthChanged) for e in es))
        hc = next(e for e in events if isinstance(e, HealthChanged))
        self.assertEqual(hc.bind, "127.0.0.1")
        self.assertEqual(hc.detail, "127.0.0.1")


class ProcessExitTest(ServiceTestBase):
    def _exit(self, h, proc, bind="127.0.0.1"):
        proc.running = False
        h.manager.bus.emit(ProcessExited(bind))

    def test_instance_exit_marks_exited_and_stops(self):
        h = self.make()
        state = running_state()
        self.start_running(h, states=[state])
        proc = state.process
        self._exit(h, proc)
        events = self.drain_until(
            h, lambda es: any(isinstance(e, ProcessExited) for e in es))
        snap = h.svc.snapshot()
        self.assertEqual(snap.states[0].status, InstanceStatus.EXITED)
        self.assertEqual(snap.states[0].detail, "进程已退出")
        self.assertEqual(snap.status_text, "已退出")
        self.assertIs(snap.level, Level.WARN)
        self.assertFalse(snap.busy)
        self.assertTrue(any(isinstance(e, ProcessExited) and e.bind == "127.0.0.1"
                            for e in events))
        self.assertTrue(any(isinstance(e, Log) and e.text == "dufs 进程已退出"
                            for e in events))

    def test_instance_exit_ignored_for_starting_or_stopped(self):
        for status in (InstanceStatus.STARTING, InstanceStatus.STOPPED):
            h = self.make()
            state = InstanceState(
                bind="127.0.0.1", label="", url="http://127.0.0.1:5123/",
                port=5123, status=status, process=FakeProc(False))
            h.manager._on_start = lambda m, s=state: m.states.append(s)
            h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks())
            self.drain_until(h, lambda es: any(isinstance(e, StartFinished)
                                               for e in es))
            h.manager.bus.emit(ProcessExited("127.0.0.1"))
            events = self.flush(h)
            self.assertFalse(any(isinstance(e, ProcessExited) for e in events))
            self.assertEqual(h.svc.snapshot().states[0].status, status)

    def test_instance_exit_failed_keeps_reason(self):
        h = self.make()
        state = InstanceState(
            bind="127.0.0.1", label="", url="http://127.0.0.1:5123/",
            port=5123, status=InstanceStatus.FAILED, detail="端口占用",
            process=FakeProc(False))
        h.manager._on_start = lambda m: m.states.append(state)
        h.svc.request_start(self.cfg(), hooks=HooksSpy().hooks())
        self.drain_until(h, lambda es: any(isinstance(e, StartFinished)
                                           for e in es))
        h.manager.bus.emit(ProcessExited("127.0.0.1"))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, ProcessExited) for e in es))
        self.assertTrue(any(isinstance(e, ProcessExited) for e in events))
        self.assertEqual(h.svc.snapshot().states[0].status, InstanceStatus.FAILED)
        self.assertEqual(h.svc.snapshot().states[0].detail, "端口占用")

    def test_instance_exit_partial_keeps_else_running(self):
        h = self.make()
        first = running_state()
        other = running_state(bind="10.0.0.2", label="")
        self.start_running(h, states=[first, other], binds=["127.0.0.1", "10.0.0.2"])
        self._exit(h, first.process)
        events = self.drain_until(
            h, lambda es: any(isinstance(e, ProcessExited) for e in es))
        snap = h.svc.snapshot()
        self.assertEqual(snap.status_text, "2 个中 1 个已启动")
        self.assertIs(snap.level, Level.WARN)
        self.assertTrue(any(isinstance(e, Log) and "其余地址仍在运行" in e.text
                            for e in events))

    def test_instance_exit_ignored_when_process_still_running(self):
        h = self.make()
        self.start_running(h)
        h.manager.bus.emit(ProcessExited("127.0.0.1"))
        events = self.flush(h)
        self.assertFalse(any(isinstance(e, ProcessExited) for e in events))
        self.assertEqual(h.svc.snapshot().states[0].status, InstanceStatus.RUNNING)

    def test_instance_exit_unknown_bind_ignored(self):
        h = self.make()
        self.start_running(h)
        h.manager.bus.emit(ProcessExited("unknown"))
        events = self.flush(h)
        self.assertFalse(any(isinstance(e, ProcessExited) for e in events))


class PumpAndSaturationTest(ServiceTestBase):
    def test_drain_respects_budget(self):
        h = self.make()
        h.svc.drain(1000)       # 清掉初始 runtime 定位事件
        for i in range(8):
            h.svc._outbound.emit(Log(f"line-{i}"))
        first = h.svc.drain(3)
        self.assertEqual([e.text for e in first], ["line-0", "line-1", "line-2"])
        rest = h.svc.drain(100)
        self.assertEqual(len(rest), 5)

    def test_drain_reports_outbound_dropped_logs(self):
        h = self.make(log_maxsize=1)
        h.svc._outbound.log("one")
        h.svc._outbound.log("two")
        events = h.svc.drain()
        self.assertTrue(any(isinstance(e, Log) and "日志过载" in e.text
                            and "丢弃 1 行" in e.text for e in events))

    def test_bus_saturation_drops_logs_but_keeps_control_events(self):
        bus = EventBus(log_maxsize=4000)
        t0 = time.perf_counter()
        for i in range(5000):
            bus.log(f"line {i}")
        self.assertLess(time.perf_counter() - t0, 0.5)
        self.assertEqual(bus.take_dropped(), 1000)
        bus.emit(ProcessExited("127.0.0.1"))
        t1 = time.perf_counter()
        event = bus.get_nowait()
        self.assertLess(time.perf_counter() - t1, 0.05)
        self.assertIsInstance(event, ProcessExited)
        self.assertEqual(event.bind, "127.0.0.1")

    def test_saturated_log_channel_delivers_exit_event_and_drop_note(self):
        h = self.make(log_maxsize=1)
        state = running_state()
        self.start_running(h, states=[state])
        for i in range(50):
            h.manager.bus.log(f"flood {i}")
        state.process.running = False
        h.manager.bus.emit(ProcessExited("127.0.0.1"))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, ProcessExited) for e in es), 2.0)
        self.assertTrue(any(isinstance(e, ProcessExited) for e in events),
                        "日志满队列时退出事件仍必须送达")
        self.assertTrue(any(isinstance(e, Log) and "日志过载" in e.text
                            for e in events), "丢弃日志应通过控制通道补报")

    def test_saturated_queues_request_stop_and_drain_fast(self):
        h = self.make(log_maxsize=1)
        self.start_running(h)
        for i in range(100):
            h.manager.bus.log(f"flood {i}")
        t0 = time.perf_counter()
        ok = h.svc.request_stop()
        elapsed_req = time.perf_counter() - t0
        t1 = time.perf_counter()
        h.svc.drain(400)
        elapsed_drain = time.perf_counter() - t1
        self.assertTrue(ok)
        self.assertLess(elapsed_req, 0.05)
        self.assertLess(elapsed_drain, 0.05)
        self.drain_until(h, lambda es: any(isinstance(e, Stopped) for e in es), 2.0)

    def test_shutdown_can_be_called_without_draining(self):
        h = self.make()
        h.svc.request_shutdown()
        self.assertEqual(h.svc.drain(), [])

    def test_bus_log_wakes_waiter_for_delivered_and_dropped_logs(self):
        wake = threading.Event()
        bus = EventBus(log_maxsize=1, wakeup=wake)
        bus.log("第一行")
        self.assertTrue(wake.is_set())
        wake.clear()
        bus.log("占满容量")
        wake.clear()
        bus.log("被丢弃的一行")
        self.assertTrue(wake.is_set(), "丢弃计数也需要唤醒消费端补报")

    def test_inbound_log_wakes_worker_without_polling(self):
        h = self.make()
        h.svc.drain(1000)
        with mock.patch("core.service.WORKER_POLL", 5.0):
            time.sleep(0.1)  # 让工作线程进入 5s 空闲等待
            t0 = time.perf_counter()
            h.manager.bus.log("wake-log-line")
            events = self.drain_until(
                h, lambda es: any(isinstance(e, Log) and e.text == "wake-log-line"
                                  for e in es), 1.0)
            elapsed = time.perf_counter() - t0
        self.assertTrue(any(isinstance(e, Log) and e.text == "wake-log-line"
                            for e in events))
        self.assertLess(elapsed, 0.5, "日志入队应唤醒工作线程，而不是等轮询到期")


class AdoptTest(ServiceTestBase):
    def test_adopt_updates_snapshot_and_logs(self):
        h = self.make()
        h.svc.request_adopt("C:/new/dufs.exe")
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Log) and "已更换 dufs" in e.text
                              for e in es))
        snap = h.svc.snapshot()
        self.assertEqual(Path(snap.runtime_path), Path("C:/new/dufs.exe"))
        self.assertEqual(snap.runtime_version, "v0.47.0")
        self.assertTrue(any(isinstance(e, StateChanged) and e.reason == "runtime"
                            for e in events))

    def test_adopt_oserror_emits_error_event(self):
        h = self.make()
        h.runtime.adopt_error = OSError("拒绝访问")
        h.svc.request_adopt("C:/bad/dufs.exe")
        events = self.drain_until(
            h, lambda es: any(e.__class__.__name__ == "ErrorOccurred" for e in es))
        err = next(e for e in events if e.__class__.__name__ == "ErrorOccurred")
        self.assertEqual(err.title, "无法使用")
        self.assertIn("拒绝访问", err.message)

    def test_unexpected_command_error_keeps_worker_alive(self):
        h = self.make()
        h.runtime.adopt_error = RuntimeError("boom")
        h.svc.request_adopt("C:/bad/dufs.exe")
        events = self.drain_until(
            h, lambda es: any(e.__class__.__name__ == "ErrorOccurred" for e in es))
        err = next(e for e in events if e.__class__.__name__ == "ErrorOccurred")
        self.assertEqual(err.title, "服务操作失败")
        self.assertIn("RuntimeError: boom", err.message)
        self.assertTrue(h.svc._worker.is_alive())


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
            "import core.events\n"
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
    """InstanceManager.stop 先关闭共享 Job，再统一发信号并等待进程收尾。"""

    def test_job_closed_before_process_stop(self):
        from core import instances
        order = []

        class Job:
            def close(self):
                order.append("job")

        class Proc:
            def signal_terminate(self):
                order.append("proc-signal")

            def finish_stop(self, deadline=None):
                order.append("proc-finish")

        mgr = instances.InstanceManager(EventBus())
        mgr._job = Job()
        mgr.states = [instances.InstanceState(
            bind="127.0.0.1", label="", url="http://127.0.0.1:1/", port=1,
            status=InstanceStatus.RUNNING, process=Proc())]
        mgr.stop()
        self.assertEqual(order, ["job", "proc-signal", "proc-finish"])
        self.assertIsNone(mgr._job)


class RebindTest(ServiceTestBase):
    def test_rebind_adds_and_removes_only_diff_binds(self):
        h = self.make()
        old_state = running_state("127.0.0.1", label="仅本机")
        old_proc = old_state.process
        self.start_running(
            h, states=[old_state], binds=["127.0.0.1"], labels={"127.0.0.1": "仅本机"})
        self.assertEqual(len(h.svc._healths), 1)
        old_monitor = h.svc._healths[0][1]

        cfg = self.cfg(bind="127.0.0.1", binds=["127.0.0.1", "10.0.0.5"])
        mgr = h.manager
        h.svc.drain(1000)
        self.assertTrue(h.svc.request_rebind(
            cfg, {"127.0.0.1": "仅本机", "10.0.0.5": "以太网"}))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StateChanged)
                              and e.reason == "rebind" for e in es))
        self.assertTrue(any(isinstance(e, StateChanged)
                            and e.reason == "rebind" for e in events))
        states = {s.bind: s for s in mgr.states}
        self.assertEqual(set(states), {"127.0.0.1", "10.0.0.5"})
        self.assertIs(states["127.0.0.1"], old_state)
        self.assertIs(states["127.0.0.1"].process, old_proc)
        self.assertFalse(old_proc.stopped, "原有地址进程不应被重启")
        self.assertTrue(states["10.0.0.5"].running)
        self.assertEqual(len(h.svc._healths), 2)
        self.assertTrue(any("已新增共享网卡：以太网" in e.text
                            for e in events if isinstance(e, Log)))
        self.assertTrue(any("127.0.0.1" in text
                            for text in (m.url for _, m in h.svc._healths)))
        self.assertTrue(any("10.0.0.5" in text
                            for text in (m.url for _, m in h.svc._healths)))

        cfg2 = self.cfg(bind="10.0.0.5", binds=["10.0.0.5"])
        h.svc.drain(1000)
        self.assertTrue(h.svc.request_rebind(
            cfg2, {"127.0.0.1": "仅本机", "10.0.0.5": "以太网"}))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, StateChanged)
                              and e.reason == "rebind" for e in es))
        states = {s.bind: s for s in mgr.states}
        self.assertEqual(set(states), {"10.0.0.5"})
        self.assertTrue(old_proc.stopped)
        self.assertTrue(old_monitor.stopped)
        self.assertEqual([b for b, _ in h.svc._healths], ["10.0.0.5"])
        self.assertTrue(any("已移除共享网卡：仅本机" in e.text
                            for e in events if isinstance(e, Log)))
        snap = h.svc.snapshot()
        self.assertTrue(snap.running)
        self.assertEqual(snap.running_urls, (states["10.0.0.5"].url,))

    def test_rebind_rejects_when_idle_or_empty_binds(self):
        h = self.make()
        self.assertFalse(h.svc.request_rebind(self.cfg(), {}))
        self.start_running(h)
        self.assertFalse(h.svc.request_rebind(
            self.cfg(binds=[], bind=""), {}))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Log)
                              and "至少保留一个共享网卡" in e.text for e in es))
        self.assertTrue(any("至少保留一个共享网卡" in e.text
                            for e in events if isinstance(e, Log)))

    def test_rebind_same_binds_is_noop(self):
        h = self.make()
        self.start_running(h)
        self.assertTrue(h.svc.request_rebind(self.cfg(), {}))
        events = self.drain_until(
            h, lambda es: any(isinstance(e, Log)
                              and "共享网卡未变化" in e.text for e in es))
        self.assertTrue(any("共享网卡未变化" in e.text
                            for e in events if isinstance(e, Log)))
        self.assertEqual(h.manager.removed, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
