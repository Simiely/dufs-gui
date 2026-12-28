"""无界面服务：唯一工作线程拥有运行时、实例、健康检查与状态机。

界面层只做三件事：投递非阻塞命令（request_start / request_stop /
request_adopt / request_shutdown）、读取不可变快照 snapshot()、消费
drain() 返回的类型化事件。所有阻塞操作（复制 dufs、生成网页覆盖、
子进程等待与停止、停止健康探测）都在 dufs-service 工作线程完成。
"""

from __future__ import annotations

import queue
import threading
import time
import traceback
from dataclasses import dataclass, replace
from enum import Enum
from typing import Callable

from . import dufsbin, webtweak
from .cancel import Cancelled, check
from .config import ServerConfig, config_file
from .dufsbin import webui_dir
from .downloads import DownloadTracker
from .events import (ErrorOccurred, EventBus, HealthChanged, Log,
                     ProcessExited, ServiceEvent, StartFinished,
                     StateChanged, Stopped)
from .instances import (CANCELED_SUMMARY, InstanceManager, InstanceStatus,
                        InstanceView)
from .launch import build_launch_plans
from .runtime import DufsRuntime

#: 单次启动等待每个地址就绪的最长时间（多地址并行，不叠加）
START_WAIT = 8.0
#: 停止健康探测线程的共享总预算：多个探测器并行等待，不按地址数叠加
HEALTH_STOP_TIMEOUT = 0.5
#: 工作线程空闲等待上限：命令/控制事件/日志入队都会立即唤醒（Event.set），
#: 这里只兜底顺带回收已退出的健康探测线程，不承担日志转发延迟
WORKER_POLL = 0.25
#: 单轮最多转发的高频日志行数，避免日志洪泛饿死命令处理
LOG_FORWARD_MAX = 400


class ServiceStatus(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    STOPPING = "stopping"
    RUNNING = "running"
    UNRESPONSIVE = "unresponsive"
    EXITED = "exited"
    FAILED = "failed"


class Level(str, Enum):
    IDLE = "idle"
    RUN = "run"
    WARN = "warn"
    ERR = "err"


#: 服务状态中文展示文案的唯一真源
SERVICE_STATUS_TEXT = {
    ServiceStatus.IDLE: "未启动",
    ServiceStatus.STARTING: "启动中…",
    ServiceStatus.STOPPING: "停止中…",
    ServiceStatus.RUNNING: "运行中",
    ServiceStatus.UNRESPONSIVE: "无响应",
    ServiceStatus.EXITED: "已退出",
    ServiceStatus.FAILED: "启动失败",
}

#: 后台工作线程不可恢复异常时的终态文案；与「启动失败」区分
FATAL_STATUS_TEXT = "后台服务异常，请重启程序"


@dataclass(frozen=True)
class ServiceSnapshot:
    """界面渲染所需的只读状态；由工作线程整体替换，UI 只读引用。"""

    status: ServiceStatus
    status_text: str
    level: Level
    starting: bool
    stopping: bool
    running: bool
    busy: bool              # 启动中/停止中/运行中：配置项应禁用
    states: tuple[InstanceView, ...]
    failures_text: str
    running_urls: tuple[str, ...]
    runtime_path: str
    runtime_version: str
    runtime_checked: bool
    fatal: bool = False


@dataclass
class Hooks:
    """启动前需要界面配合的动作：确认、错误提示、手动选择 dufs。"""

    confirm: Callable[[str, str, str, bool], bool]
    error: Callable[[str, str], None]
    pick_dufs: Callable[[], str] = lambda: ""


# ---------------- 内部命令：界面 -> 工作线程 ----------------
@dataclass(frozen=True)
class _StartCmd:
    cfg: ServerConfig
    labels: dict[str, str]
    auth_log: str = ""
    cancel: threading.Event | None = None


@dataclass(frozen=True)
class _StopCmd:
    pass


@dataclass(frozen=True)
class _ShutdownCmd:
    pass


@dataclass(frozen=True)
class _AdoptCmd:
    path: str
    cancel: threading.Event | None = None


@dataclass(frozen=True)
class _RebindCmd:
    """运行中增量调整共享网卡：只增删差异地址，不重启仍在运行的地址。"""

    cfg: ServerConfig
    labels: dict[str, str]
    cancel: threading.Event | None = None


class Service:
    """无界面服务：dufs-service 工作线程是运行时与实例状态的唯一写者。"""

    def __init__(self, *, wait: float = START_WAIT,
                 health_factory: Callable | None = None,
                 runtime=None, manager_factory=None,
                 log_maxsize: int | None = None) -> None:
        self._wait = wait
        self._health_factory = health_factory
        self._wake = threading.Event()
        bus_kwargs = {}
        if log_maxsize is not None:
            bus_kwargs["log_maxsize"] = log_maxsize
        #: 进程读取线程 / 健康探测线程 -> 工作线程 的内部事件通道
        self._inbound = EventBus(wakeup=self._wake, **bus_kwargs)
        self._downloads = DownloadTracker()
        #: 工作线程 -> 界面线程 的事件通道
        self._outbound = EventBus(**bus_kwargs)
        self._commands: queue.SimpleQueue = queue.SimpleQueue()
        self._runtime = runtime or DufsRuntime()
        factory = manager_factory or (lambda bus: InstanceManager(bus))
        self._manager = factory(self._inbound)
        self._healths: list[tuple[str, object]] = []
        self._retiring: list[object] = []
        self._starting = False
        self._start_cfg: ServerConfig | None = None
        #: 运行中实际生效的配置/启动配置/皮肤目录，供运行中增量新增网卡复用
        self._active_cfg: ServerConfig | None = None
        self._launch_cfg: ServerConfig | None = None
        self._skin_dir: str = ""
        self._status = ServiceStatus.IDLE
        self._status_text = SERVICE_STATUS_TEXT[ServiceStatus.IDLE]
        self._level = Level.IDLE
        self._runtime_checked = False
        self._closing = False
        self._worker_done = False
        self._fatal = False
        self._cancel_lock = threading.Lock()
        self._current_cancel: threading.Event | None = None
        self._adopt_cancels: list[threading.Event] = []
        self._shutdown = threading.Event()
        self._snapshot = self._make_snapshot()
        self._worker = threading.Thread(
            target=self._run, name="dufs-service", daemon=True)
        self._worker.start()

    # ---------------- 只读契约 ----------------
    def snapshot(self) -> ServiceSnapshot:
        return self._snapshot

    @property
    def active(self) -> bool:
        return self._snapshot.busy

    def skin_dir(self, cfg: ServerConfig) -> str:
        """本次生效的网页皮肤目录：外部指定优先，否则用内置。"""
        v = (cfg.assets_dir or "").strip()
        if v:
            return v
        try:
            d = webui_dir()
            return str(d) if d else ""
        except Exception:  # noqa: BLE001
            return ""

    # ---------------- 界面线程：非阻塞命令 ----------------
    def request_start(self, cfg: ServerConfig, labels: dict[str, str] | None = None,
                      *, port_error: str = "", hooks: Hooks) -> bool:
        """界面线程只做纯内存校验与确认，文件/皮肤/子进程重活交给工作线程。"""
        snap = self._snapshot
        if snap.fatal:
            self._outbound.emit(Log("后台服务已异常停止，请重启程序"))
            return False
        if snap.busy or snap.starting or snap.stopping:
            return False
        if not cfg.effective_binds():
            self._outbound.emit(Log("未选择任何共享网卡，已取消启动"))
            return False

        # UI 线程只跑纯内存规则；目录/皮肤/证书存在性等 I/O 校验在 worker 里做
        errs = list(cfg.validate_pure())
        if port_error:
            errs.insert(0, port_error)
        if errs:
            hooks.error("配置有误", "\n".join(errs))
            return False

        if cfg.allow_symlink and not hooks.confirm(
                "安全提示", "允许符号链接可能暴露共享目录之外的文件，确定开启？",
                "仍然开启", False):
            return False

        if not snap.runtime_checked:
            self._outbound.emit(Log("正在检查 dufs 运行环境，请稍候…"))
            return False

        if not snap.runtime_path:
            if not hooks.confirm("缺少 dufs",
                                 "没有找到 dufs 可执行文件。\n是否手动选择 dufs.exe？",
                                 "选择", False):
                return False
            path = hooks.pick_dufs() or ""
            if not path:
                return False
            self.request_adopt(path)

        cancel = threading.Event()
        with self._cancel_lock:
            if self._current_cancel is not None:
                return False
            self._current_cancel = cancel
        self._post(_StartCmd(
            cfg=replace(cfg, binds=list(cfg.binds)),
            labels=dict(labels or {}),
            cancel=cancel))
        return True

    def request_stop(self) -> bool:
        snap = self._snapshot
        with self._cancel_lock:
            cancel = self._current_cancel
        busy = snap.busy or snap.starting or cancel is not None
        if snap.fatal or snap.stopping or not busy:
            return False
        if cancel is not None:
            cancel.set()
        self._post(_StopCmd())
        return True

    def request_adopt(self, path: str) -> None:
        if path:
            cancel = threading.Event()
            with self._cancel_lock:
                self._adopt_cancels.append(cancel)
            self._post(_AdoptCmd(str(path), cancel=cancel))

    def request_rebind(self, cfg: ServerConfig,
                       labels: dict[str, str] | None = None) -> bool:
        """运行中调整共享网卡：界面线程只做校验与投递，实际增删在 worker 完成。"""
        snap = self._snapshot
        if snap.fatal or snap.starting or snap.stopping or not snap.running:
            return False
        if not cfg.effective_binds():
            self._outbound.emit(Log(
                "至少保留一个共享网卡；如需全部关闭请停止共享"))
            return False
        cancel = threading.Event()
        with self._cancel_lock:
            if self._current_cancel is not None:
                return False
            self._current_cancel = cancel
        self._post(_RebindCmd(
            cfg=replace(cfg, binds=list(cfg.binds)),
            labels=dict(labels or {}),
            cancel=cancel))
        return True

    def request_shutdown(self) -> None:
        """关闭窗口时调用：先取消进行中的操作，再投递收尾命令。"""
        self._closing = True
        self._shutdown.set()
        with self._cancel_lock:
            cancels = ([self._current_cancel] if self._current_cancel
                       else []) + list(self._adopt_cancels)
        for cancel in cancels:
            cancel.set()
        self._post(_ShutdownCmd())

    def wait_closed(self, timeout: float = 2.0) -> bool:
        """等待工作线程优雅退出；返回 True 表示已退出。"""
        worker = self._worker
        if worker is not None and worker.is_alive() \
                and worker is not threading.current_thread():
            worker.join(timeout=max(0.0, timeout))
        return not worker.is_alive()

    # ---------------- 界面线程：事件泵 ----------------
    def drain(self, max_events: int = 400) -> list[ServiceEvent]:
        """取出最多 max_events 条界面事件；不修改服务状态、不阻塞。"""
        if self._closing:
            return []
        events: list[ServiceEvent] = []
        budget = max_events
        while budget > 0:
            event = self._outbound.get_nowait()
            if event is None:
                break
            events.append(event)
            budget -= 1
        dropped = self._outbound.take_dropped()
        if dropped:
            events.append(Log(f"（日志过载，已丢弃 {dropped} 行）"))
        return events

    # ---------------- 工作线程内部 ----------------
    def _post(self, cmd) -> None:
        self._commands.put(cmd)
        self._wake.set()

    def _run(self) -> None:
        try:
            self._locate_runtime()
            while not self._worker_done:
                # 先清唤醒标记再处理队列：处理期间到达的命令/事件/日志不会丢唤醒，
                # 等待返回后立即可再处理，不依赖固定轮询间隔
                self._wake.clear()
                self._drain_inbound()
                self._reap_health()
                self._drain_commands()
                if self._worker_done:
                    break
                self._wake.wait(WORKER_POLL)
        except Exception as e:  # noqa: BLE001 - 后台线程异常不能静默消失
            self._starting = False
            self._start_cfg = None
            self._fatal = True
            self._set_status(ServiceStatus.FAILED, Level.ERR, FATAL_STATUS_TEXT)
            try:
                self._publish()
            except Exception:  # noqa: BLE001
                pass
            self._outbound.emit(ErrorOccurred(
                "后台服务出错", f"{type(e).__name__}: {e}"))
            self._outbound.emit(StateChanged("fatal"))
            try:
                from . import crashlog
                crashlog.write_report("后台服务线程异常", traceback.format_exc())
            except Exception:  # noqa: BLE001
                pass

    def _locate_runtime(self) -> None:
        try:
            self._runtime.locate(cancel=self._shutdown)
        except Cancelled:
            return
        except Exception as e:  # noqa: BLE001
            self._outbound.emit(Log(f"定位 dufs 失败：{type(e).__name__}: {e}"))
        self._runtime_checked = True
        self._publish()
        self._outbound.emit(StateChanged("runtime"))

    def _drain_commands(self) -> None:
        while not self._worker_done:
            try:
                cmd = self._commands.get_nowait()
            except queue.Empty:
                return
            try:
                self._handle_command(cmd)
            except Exception as e:  # noqa: BLE001
                self._outbound.emit(ErrorOccurred(
                    "服务操作失败", f"{type(e).__name__}: {e}"))
                try:
                    from . import crashlog
                    crashlog.write_report("服务命令处理失败",
                                          traceback.format_exc())
                except Exception:  # noqa: BLE001
                    pass

    def _handle_command(self, cmd) -> None:
        if isinstance(cmd, _StartCmd):
            self._do_start(cmd)
        elif isinstance(cmd, _StopCmd):
            self._do_stop()
        elif isinstance(cmd, _AdoptCmd):
            self._do_adopt(cmd)
        elif isinstance(cmd, _RebindCmd):
            self._do_rebind(cmd)
        elif isinstance(cmd, _ShutdownCmd):
            self._do_shutdown()

    def _drain_inbound(self) -> None:
        while True:
            event = self._inbound.get_control_nowait()
            if event is None:
                break
            try:
                self._handle_event(event)
            except Exception as e:  # noqa: BLE001 - 单条事件异常不能杀死工作线程
                self._outbound.emit(ErrorOccurred(
                    "后台事件处理失败", f"{type(e).__name__}: {e}"))
                try:
                    from . import crashlog
                    crashlog.write_report("后台事件处理失败",
                                          traceback.format_exc())
                except Exception:  # noqa: BLE001
                    pass
        lines: list[str] = []
        while len(lines) < LOG_FORWARD_MAX:
            line = self._inbound.get_log_nowait()
            if line is None:
                break
            lines.append(line)
        if lines:
            for line in self._downloads.process_lines(lines):
                self._outbound.log(line)
        dropped = self._inbound.take_dropped()
        if dropped:
            self._outbound.emit(Log(f"（日志过载，已丢弃 {dropped} 行）"))

    def _handle_event(self, event) -> None:
        if isinstance(event, Log):
            self._outbound.emit(event)
        elif isinstance(event, HealthChanged):
            self._on_health(event.ok, event.bind, event.detail)
        elif isinstance(event, ProcessExited):
            self._on_instance_exit(event.bind)

    # ---------------- 状态与快照 ----------------
    def _set_status(self, status: ServiceStatus, level: Level,
                    text: str | None = None) -> None:
        self._status = status
        self._level = level
        self._status_text = SERVICE_STATUS_TEXT[status] if text is None else text

    def _log(self, line: str) -> None:
        self._outbound.emit(Log(line))

    def _make_snapshot(self) -> ServiceSnapshot:
        states = tuple(st.to_view() for st in self._manager.states)
        running_states = self._manager.running_states
        info = self._runtime.info
        return ServiceSnapshot(
            status=self._status,
            status_text=self._status_text,
            level=self._level,
            starting=self._starting,
            stopping=self._status is ServiceStatus.STOPPING,
            running=bool(running_states),
            busy=bool(self._starting or running_states
                      or self._status is ServiceStatus.STOPPING),
            states=states,
            failures_text=(self._manager.failures_text()
                           if self._manager.failed_states() else ""),
            running_urls=tuple(st.url for st in running_states),
            runtime_path=str(info.path) if info else "",
            runtime_version=info.version if info else "",
            runtime_checked=self._runtime_checked,
            fatal=self._fatal,
        )

    def _publish(self) -> None:
        self._snapshot = self._make_snapshot()

    # ---------------- 启动 ----------------
    def _clear_cancel(self, cancel: threading.Event | None = None) -> None:
        with self._cancel_lock:
            if cancel is None or self._current_cancel is cancel:
                self._current_cancel = None

    def _do_start(self, cmd: _StartCmd) -> None:
        cancel = cmd.cancel
        if self._starting:
            self._clear_cancel(cancel)
            return
        if cancel is not None and cancel.is_set():
            self._clear_cancel(cancel)
            self._log("已取消启动")
            self._outbound.emit(StartFinished(""))
            return
        self._starting = True
        self._start_cfg = cmd.cfg
        self._downloads.set_config(None)
        self._set_status(ServiceStatus.STARTING, Level.WARN)
        self._stop_health(wait=True)
        self._publish()
        self._outbound.emit(StateChanged("starting"))
        try:
            self._preflight_and_start(cmd)
        except Cancelled:
            self._on_start_cancelled(cancel)
        except Exception as e:  # noqa: BLE001 - 线程里的异常会静默消失
            try:
                self._manager.stop()
            except Exception:  # noqa: BLE001
                pass
            self._on_start_done(f"启动异常：{type(e).__name__}: {e}")

    def _preflight_and_start(self, cmd: _StartCmd) -> None:
        cfg = cmd.cfg
        cancel = cmd.cancel
        check(cancel)
        if cmd.auth_log:
            self._log(cmd.auth_log)

        info = self._runtime.ensure(cancel=cancel)
        check(cancel)
        if info is None:
            self._outbound.emit(ErrorOccurred(
                "缺少 dufs", "没有找到 dufs 可执行文件，请在高级设置中选择。"))
            self._cancel_start("未找到 dufs 可执行文件，已取消启动", cancel)
            return

        # 网页标题/favicon：复制皮肤到用户目录再注入，不改仓库/fetch 产物
        launch_cfg = cfg
        skin_dir = self.skin_dir(cfg)
        if cfg.custom_ui:
            overlay = webtweak.prepare_overlay(
                skin_dir, cfg.web_title, cfg.favicon_path, cancel=cancel)
            check(cancel)
            for note in overlay.notes:
                self._log(f"[网页] {note}")
            if overlay.assets_dir:
                skin_dir = overlay.assets_dir
                launch_cfg = replace(cfg, assets_dir=overlay.assets_dir)

        group = build_launch_plans(
            launch_cfg, binary=info.path, dufs_version=self._runtime.semver,
            skin_dir=skin_dir, skin_version=dufsbin.assets_version(),
            config_path=str(config_file()))
        check(cancel)
        if group.errors:
            self._outbound.emit(ErrorOccurred("配置有误", "\n".join(group.errors)))
            self._cancel_start("", cancel)
            return
        if group.auth_log:
            self._log(group.auth_log)
        for line in group.skin_logs:
            self._log(line)
        for plan in group.plans:
            self._log(f"[命令] {plan.bind}:{plan.port}  {plan.command}")

        # 留存本次真正生效的启动配置与皮肤目录，运行中新增网卡时复用
        self._launch_cfg = launch_cfg
        self._skin_dir = skin_dir
        summary = self._manager.start(
            info.path, tuple(group.plans), cmd.labels, wait=self._wait,
            cancel=cancel)
        check(cancel)
        if summary == CANCELED_SUMMARY:
            raise Cancelled()
        self._on_start_done(summary, cancel)

    def _cancel_start(self, line: str = "",
                      cancel: threading.Event | None = None) -> None:
        self._starting = False
        self._start_cfg = None
        self._active_cfg = None
        self._launch_cfg = None
        self._skin_dir = ""
        self._clear_cancel(cancel)
        self._set_status(ServiceStatus.IDLE, Level.IDLE)
        if line:
            self._log(line)
        self._publish()
        self._outbound.emit(StateChanged("start_cancelled"))
        self._outbound.emit(StartFinished(""))

    def _on_start_cancelled(self, cancel: threading.Event | None = None) -> None:
        self._log("已取消启动")
        try:
            self._manager.stop()
        except Exception:  # noqa: BLE001
            pass
        self._starting = False
        self._start_cfg = None
        self._active_cfg = None
        self._launch_cfg = None
        self._skin_dir = ""
        self._clear_cancel(cancel)
        self._set_status(ServiceStatus.IDLE, Level.IDLE)
        self._publish()
        self._outbound.emit(StateChanged("start_cancelled"))
        self._outbound.emit(StartFinished(CANCELED_SUMMARY))

    def _on_start_done(self, summary: str,
                       cancel: threading.Event | None = None) -> None:
        if cancel is None:
            with self._cancel_lock:
                cancel = self._current_cancel
        if not self._starting:
            self._clear_cancel(cancel)
            return
        self._starting = False
        cfg = self._start_cfg or ServerConfig()
        self._start_cfg = None
        self._clear_cancel(cancel)
        self._log(summary)

        running = len(self._manager.running_states)
        total = len(self._manager.states)
        if running == 0:
            self._set_status(ServiceStatus.FAILED, Level.ERR)
            self._active_cfg = None
            self._launch_cfg = None
            self._skin_dir = ""
            self._log(self._manager.failures_text())
            self._publish()
            self._outbound.emit(StateChanged("start_failed"))
            self._outbound.emit(StartFinished(summary))
            return
        self._active_cfg = cfg

        if running == total:
            self._set_status(ServiceStatus.RUNNING, Level.RUN)
        else:
            self._set_status(ServiceStatus.RUNNING, Level.WARN,
                             self._manager.status_text)
        for st in self._manager.running_states:
            tag = "（已降级：未使用自定义皮肤）" if st.degraded else ""
            self._log(f"已启动：{st.display} · {st.url}{tag}")
        if self._manager.failed_states():
            self._log(self._manager.failures_text())
        self._downloads.set_config(cfg)
        self._start_health(cfg)
        self._publish()
        self._outbound.emit(StateChanged("started"))
        self._outbound.emit(StartFinished(summary))

    # ---------------- 停止 / 关闭 ----------------
    def _do_stop(self) -> None:
        self._starting = False
        self._start_cfg = None
        self._active_cfg = None
        self._launch_cfg = None
        self._skin_dir = ""
        self._downloads.set_config(None)
        self._set_status(ServiceStatus.STOPPING, Level.WARN)
        self._publish()
        self._outbound.emit(StateChanged("stopping"))
        self._stop_health(wait=True)
        self._manager.stop()
        self._set_status(ServiceStatus.IDLE, Level.IDLE)
        self._log("已停止服务")
        self._publish()
        self._outbound.emit(StateChanged("stopped"))
        self._outbound.emit(Stopped("stopped"))

    def _do_shutdown(self) -> None:
        self._starting = False
        self._start_cfg = None
        self._active_cfg = None
        self._launch_cfg = None
        self._skin_dir = ""
        self._downloads.set_config(None)
        try:
            self._stop_health(wait=True)
            self._manager.stop()
        finally:
            self._worker_done = True

    # ---------------- 更换 dufs ----------------
    def _do_adopt(self, cmd: _AdoptCmd) -> None:
        cancel = cmd.cancel
        try:
            info = self._runtime.adopt(cmd.path, cancel=cancel)
        except Cancelled:
            self._log("已取消更换 dufs")
        except (OSError, ValueError) as e:
            self._outbound.emit(ErrorOccurred("无法使用", str(e)))
        else:
            self._log(f"已更换 dufs：{info.path}")
            self._publish()
            self._outbound.emit(StateChanged("runtime"))
        finally:
            with self._cancel_lock:
                if cancel in self._adopt_cancels:
                    self._adopt_cancels.remove(cancel)

    # ---------------- 运行中调整共享网卡 ----------------
    def _do_rebind(self, cmd: _RebindCmd) -> None:
        cancel = cmd.cancel
        try:
            if cancel is not None and cancel.is_set():
                self._log("已取消更新共享网卡")
                return
            base_cfg = self._active_cfg
            if base_cfg is None or not self._manager.running:
                self._log("服务未运行，无法更新共享网卡")
                return
            desired = cmd.cfg.effective_binds()
            current = [st.bind for st in self._manager.states]
            removed = [b for b in current if b not in desired]
            added = [b for b in desired if b not in current]
            if not removed and not added:
                self._log("共享网卡未变化")
                return
            if removed:
                removed_states = self._manager.remove_binds(removed)
                self._stop_health_binds(set(removed))
                for st in removed_states:
                    self._log(f"已移除共享网卡：{st.display}（{st.bind}）")
            if added:
                info = self._runtime.info
                launch_cfg = self._launch_cfg or base_cfg
                group = None
                if info is not None:
                    group = build_launch_plans(
                        replace(launch_cfg, bind=added[0], binds=list(added)),
                        binary=info.path, dufs_version=self._runtime.semver,
                        skin_dir=self._skin_dir,
                        skin_version=dufsbin.assets_version(),
                        config_path=str(config_file()))
                if info is None:
                    self._outbound.emit(ErrorOccurred(
                        "缺少 dufs", "没有找到 dufs 可执行文件，无法新增共享网卡。"))
                elif group is not None and group.errors:
                    self._outbound.emit(ErrorOccurred(
                        "配置有误", "\n".join(group.errors)))
                elif group is not None:
                    if group.auth_log:
                        self._log(group.auth_log)
                    for line in group.skin_logs:
                        self._log(line)
                    for plan in group.plans:
                        self._log(f"[命令] {plan.bind}:{plan.port}  {plan.command}")
                    self._manager.add_binds(
                        info.path, tuple(group.plans), cmd.labels,
                        wait=self._wait, cancel=cancel)
                    for st in self._manager.states:
                        if st.bind not in added:
                            continue
                        if st.running:
                            self._log(f"已新增共享网卡：{st.display} · {st.url}")
                        else:
                            self._log(f"新增共享网卡失败：{st.display}："
                                      f"{st.detail or '未知原因'}")
                    self._add_health_for(
                        {st.bind for st in self._manager.states
                         if st.bind in added and st.running},
                        base_cfg)
            self._active_cfg = replace(cmd.cfg, bind=desired[0],
                                       binds=list(desired))
            if self._launch_cfg is not None:
                self._launch_cfg = replace(
                    self._launch_cfg, bind=desired[0], binds=list(desired))
            self._downloads.set_config(self._active_cfg)
            running = len(self._manager.running_states)
            total = len(self._manager.states)
            if running == 0:
                self._set_status(ServiceStatus.FAILED, Level.ERR)
                self._log("没有正在运行的共享地址")
            elif running == total:
                self._set_status(ServiceStatus.RUNNING, Level.RUN)
            else:
                self._set_status(ServiceStatus.RUNNING, Level.WARN,
                                 self._manager.status_text)
            if self._manager.failed_states():
                self._log(self._manager.failures_text())
            self._publish()
            self._outbound.emit(StateChanged("rebind"))
        finally:
            self._clear_cancel(cancel)

    # ---------------- 健康检查 ----------------
    def _add_health_for(self, binds: set[str], cfg: ServerConfig) -> None:
        if not binds:
            return
        # 启动时才加载 health（会拉入 http.client/ssl），保持冷启动导入轻量
        factory = self._health_factory
        if factory is None:
            from .health import HealthMonitor
            factory = HealthMonitor
        for st in self._manager.running_states:
            if st.bind not in binds:
                continue
            url = cfg.health_url(bind=st.bind)
            bind = st.bind

            def emit(ok, detail, b=bind):
                self._inbound.emit(HealthChanged(b, ok, detail))

            monitor = factory(lambda u=url: u, emit)
            monitor.start()
            self._healths.append((bind, monitor))

    def _stop_health_binds(self, binds: set[str]) -> None:
        """停止被移除地址对应的健康探测器，不阻塞工作线程。"""
        keep = []
        stopped = []
        for bind, monitor in self._healths:
            if bind in binds:
                stopped.append(monitor)
            else:
                keep.append((bind, monitor))
        self._healths = keep
        for monitor in stopped:
            try:
                if hasattr(monitor, "request_stop"):
                    monitor.request_stop()
                else:
                    monitor.stop(timeout=0.0)
            except Exception:  # noqa: BLE001 - 单个探测器失败不影响其他
                pass
            self._retiring.append(monitor)

    def _start_health(self, cfg: ServerConfig) -> None:
        self._stop_health(wait=True)
        self._add_health_for(
            {st.bind for st in self._manager.running_states}, cfg)
        if self._healths:
            first = self._healths[0][1]
            self._log(f"健康检查：每 {first.interval:g}s HEAD 每个地址"
                      f"（连续 {first.failure_threshold} 次失败判无响应）")

    def _stop_health(self, wait: bool = False) -> None:
        """先向全部探测器发停止信号，再按需共享一个总预算等待；零额外线程。"""
        monitors = [m for _, m in self._healths]
        self._healths = []
        if not monitors:
            return
        for monitor in monitors:
            try:
                if hasattr(monitor, "request_stop"):
                    monitor.request_stop()
                else:
                    monitor.stop(timeout=0.0)
            except Exception:  # noqa: BLE001 - 单个探测器失败不影响其他
                pass
            self._retiring.append(monitor)
        if wait:
            self._reap_health(time.monotonic() + HEALTH_STOP_TIMEOUT)

    def _reap_health(self, deadline: float | None = None) -> None:
        """顺带回收已发停止信号的探测器；不阻塞工作线程。"""
        if not self._retiring:
            return
        keep = []
        for monitor in self._retiring:
            timeout = 0.0
            if deadline is not None:
                timeout = max(0.0, deadline - time.monotonic())
            try:
                alive = (bool(monitor.join(timeout))
                         if hasattr(monitor, "join") else False)
            except Exception:  # noqa: BLE001
                alive = False
            if alive and (deadline is None or time.monotonic() < deadline):
                keep.append(monitor)
        self._retiring = keep

    def _on_health(self, ok: bool, bind: str, detail: str) -> None:
        state = next((s for s in self._manager.states if s.bind == bind), None)
        if state is None or state.process is None or not state.process.running:
            return
        if not ok:
            if state.status is InstanceStatus.RUNNING:
                state.status = InstanceStatus.UNRESPONSIVE
                state.detail = "健康检查连续失败"
                dead = sum(1 for s in self._manager.states
                           if s.status is InstanceStatus.UNRESPONSIVE)
                text = ("所有地址无响应 · 进程仍在" if dead == len(self._manager.states)
                        else "部分地址无响应 · 进程仍在")
                self._set_status(ServiceStatus.UNRESPONSIVE, Level.WARN, text)
                self._log(
                    f"[{state.display}] 服务无响应：健康检查连续失败（{detail}）")
                self._publish()
                self._outbound.emit(HealthChanged(bind, False, detail))
                self._outbound.emit(StateChanged("health"))
        elif state.status is InstanceStatus.UNRESPONSIVE:
            state.status = InstanceStatus.RUNNING
            state.detail = ""
            running = len(self._manager.running_states)
            self._set_status(
                ServiceStatus.RUNNING,
                Level.RUN if running == len(self._manager.states) else Level.WARN,
                self._manager.status_text)
            self._log(f"[{state.display}] 服务已恢复响应（{detail}）")
            self._publish()
            self._outbound.emit(HealthChanged(bind, True, detail))
            self._outbound.emit(StateChanged("health"))

    # ---------------- 进程退出 ----------------
    def _on_instance_exit(self, bind: str) -> None:
        state = next((s for s in self._manager.states if s.bind == bind), None)
        if state is None:
            return
        if state.process is not None and state.process.running:
            return
        # 「启动中」交给 wait_ready 定性；「已停止」是用户主动停止，不要改写
        if state.status in (InstanceStatus.STARTING, InstanceStatus.STOPPED):
            return
        if state.status is InstanceStatus.FAILED:
            state.detail = state.detail or "进程已退出"
        else:
            state.status = InstanceStatus.EXITED
            state.detail = "进程已退出"
        self._outbound.emit(ProcessExited(bind))
        if self._starting:
            self._publish()
            self._outbound.emit(StateChanged("exit"))
            return
        if not self._manager.running:
            self._stop_health()
            if self._manager.failed_states():
                self._set_status(ServiceStatus.FAILED, Level.ERR,
                                 self._manager.status_text)
            else:
                self._set_status(ServiceStatus.EXITED, Level.WARN)
            self._log("dufs 进程已退出")
        else:
            self._set_status(ServiceStatus.RUNNING, Level.WARN,
                             self._manager.status_text)
            self._log(f"[{state.display}] dufs 进程已退出，其余地址仍在运行")
        self._publish()
        self._outbound.emit(StateChanged("exit"))
