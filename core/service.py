"""无界面服务编排：启停流程、健康检查与事件队列，不依赖 tkinter。

界面层只调用 start / stop / drain / snapshot，不再直接操作 InstanceManager
或队列细节；启停状态机、异常隔离与日志文案都在这里完成。
"""

from __future__ import annotations

import queue
import threading
import traceback
from dataclasses import dataclass, replace
from typing import Callable, Union

from . import dufsbin, webtweak
from .config import ServerConfig, config_file
from .dufsbin import webui_dir
from .instances import InstanceManager, InstanceState
from .launch import build_launch_plans
from .runtime import DufsRuntime

#: 单次启动等待每个地址就绪的最长时间（多地址并行，不叠加）
START_WAIT = 8.0


# ---------------- 类型化事件与快照 ----------------
@dataclass(frozen=True)
class Log:
    text: str


@dataclass(frozen=True)
class StateChanged:
    reason: str = ""


@dataclass(frozen=True)
class HealthChanged:
    bind: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class StartFinished:
    summary: str


@dataclass(frozen=True)
class ProcessExited:
    bind: str


ServiceEvent = Union[Log, StateChanged, HealthChanged, StartFinished, ProcessExited]


@dataclass(frozen=True)
class ServiceSnapshot:
    """界面渲染所需的只读状态。"""

    status: str
    level: str              # idle / run / warn / err
    starting: bool
    running: bool
    busy: bool              # 启动中或运行中：配置项应禁用
    states: tuple[InstanceState, ...]


@dataclass
class Hooks:
    """启动前需要界面配合的动作：确认、错误提示、手动选择 dufs。"""

    confirm: Callable[[str, str, str, bool], bool]
    error: Callable[[str, str], None]
    pick_dufs: Callable[[], None] = lambda: None


class Service:
    """无界面服务：生命周期与事件泵。只在主线程调用 start/stop/drain。"""

    def __init__(self, log_queue=None, wait: float = START_WAIT,
                 health_factory: Callable | None = None) -> None:
        #: 与 DufsProcess/HealthMonitor 共用的事件队列；有界防止高并发日志涨内存
        self.log_queue: queue.Queue = log_queue or queue.Queue(maxsize=4000)
        self.runtime = DufsRuntime()
        self.runtime.locate()
        self.manager = InstanceManager(self.log_queue)
        self._wait = wait
        self._health_factory = health_factory
        self._healths: list[tuple[str, object]] = []
        self._starting = False
        self._closing = False
        self._start_cfg: ServerConfig | None = None
        self._start_thread: threading.Thread | None = None
        self._status = "未启动"
        self._level = "idle"

    # ---------------- 只读状态 ----------------
    @property
    def starting(self) -> bool:
        return self._starting

    @property
    def running(self) -> bool:
        return self.manager.running

    @property
    def active(self) -> bool:
        """启动中或运行中。"""
        return self._starting or self.manager.running

    def snapshot(self) -> ServiceSnapshot:
        return ServiceSnapshot(
            status=self._status,
            level=self._level,
            starting=self._starting,
            running=self.manager.running,
            busy=self.active,
            states=tuple(self.manager.states),
        )

    def _set_status(self, text: str, level: str) -> None:
        self._status = text
        self._level = level

    def _log(self, line: str) -> None:
        self.log_queue.put(("log", line))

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

    # ---------------- 启动 ----------------
    def start(self, cfg: ServerConfig, labels: dict[str, str] | None = None,
              *, port_error: str = "", hooks: Hooks) -> bool:
        """预检与参数准备同步完成，进程拉起交给后台线程。返回是否已开始启动。"""
        if self._starting:
            return False
        if not cfg.effective_binds():
            self._set_status("请至少选择一个共享网卡", "warn")
            self._log("未选择任何共享网卡，已取消启动")
            return False

        group = build_launch_plans(cfg, diagnose_skin=False)
        errs = list(group.errors)
        if port_error:
            errs.insert(0, port_error)
        if errs:
            hooks.error("配置有误", "\n".join(errs))
            return False
        if group.auth_log:
            self._log(group.auth_log)

        info = self.runtime.ensure()
        if info is None:
            if hooks.confirm("缺少 dufs",
                             "没有找到 dufs 可执行文件。\n是否手动选择 dufs.exe？",
                             "选择", False):
                hooks.pick_dufs()
                info = self.runtime.info
                if info is None:
                    return False
            else:
                return False

        # 网页标题/favicon：复制皮肤到用户目录再注入，不改仓库/fetch 产物
        launch_cfg = cfg
        skin_dir = self.skin_dir(cfg)
        if cfg.custom_ui:
            overlay = webtweak.prepare_overlay(
                skin_dir, cfg.web_title, cfg.favicon_path)
            for note in overlay.notes:
                self._log(f"[网页] {note}")
            if overlay.assets_dir:
                skin_dir = overlay.assets_dir
                launch_cfg = replace(cfg, assets_dir=overlay.assets_dir)

        group = build_launch_plans(
            launch_cfg, binary=info.path, dufs_version=self.runtime.semver,
            skin_dir=skin_dir, skin_version=dufsbin.assets_version(),
            config_path=str(config_file()))
        for line in group.skin_logs:
            self._log(line)

        if cfg.allow_symlink and not hooks.confirm(
                "安全提示", "允许符号链接可能暴露共享目录之外的文件，确定开启？",
                "仍然开启", False):
            return False

        for plan in group.plans:
            self._log(f"[命令] {plan.bind}:{plan.port}  {plan.command}")

        self._start_cfg = cfg
        self._begin_starting()
        self._start_thread = threading.Thread(
            target=self._start_worker,
            args=(info.path, tuple(group.plans), dict(labels or {})),
            name="dufs-start", daemon=True)
        self._start_thread.start()
        return True

    def _begin_starting(self) -> None:
        self._starting = True
        self._stop_health()
        self._set_status("启动中…", "warn")

    def _start_worker(self, binary, plans, labels) -> None:
        try:
            summary = self.manager.start(binary, plans, labels, wait=self._wait)
        except Exception as e:  # noqa: BLE001 - 线程里的异常会静默消失
            summary = f"启动异常：{type(e).__name__}: {e}"
        self.log_queue.put(("start_done", summary))

    # ---------------- 停止 ----------------
    def stop(self, silent: bool = False) -> None:
        self._stop_health()
        self.manager.stop()
        self._set_status("未启动", "idle")
        if not silent:
            self._log("已停止服务")

    def shutdown(self) -> None:
        """关闭窗口时调用：不再接收事件，停掉所有子进程与探测线程。"""
        self._closing = True
        self._start_cfg = None
        self.manager.stop()
        self._stop_health()

    # ---------------- 健康检查 ----------------
    def _start_health(self, cfg: ServerConfig) -> None:
        self._stop_health()
        # 启动时才加载 health（会拉入 http.client/ssl），保持冷启动导入轻量
        factory = self._health_factory
        if factory is None:
            from .health import HealthMonitor
            factory = HealthMonitor
        for st in self.manager.running_states:
            url = cfg.health_url(bind=st.bind)
            bind = st.bind

            def emit(kind, detail, b=bind):
                self.log_queue.put((kind, f"{b}|{detail}"))

            monitor = factory(lambda u=url: u, emit)
            monitor.start()
            self._healths.append((bind, monitor))
        if self._healths:
            first = self._healths[0][1]
            self._log(f"健康检查：每 {first.interval:g}s HEAD 每个地址"
                      f"（连续 {first.failure_threshold} 次失败判无响应）")

    def _stop_health(self) -> None:
        for _, monitor in self._healths:
            try:
                monitor.stop(timeout=0.5)
            except Exception:  # noqa: BLE001
                pass
        self._healths = []

    # ---------------- 事件泵 ----------------
    def drain(self, max_events: int = 400) -> list[ServiceEvent]:
        """取出最多 max_events 条事件并推进状态机；单个事件失败不拖垮后续。"""
        if self._closing:
            return []
        events: list[ServiceEvent] = []
        budget = max_events
        try:
            while budget > 0:
                kind, payload = self.log_queue.get_nowait()
                budget -= 1
                try:
                    self._dispatch(kind, payload, events)
                except Exception as e:  # noqa: BLE001
                    events.append(Log(
                        f"事件处理失败（{kind}）：{type(e).__name__}: {e}"))
                    try:
                        from . import crashlog
                        crashlog.write_report("队列事件处理失败",
                                              traceback.format_exc())
                    except Exception:  # noqa: BLE001
                        pass
        except queue.Empty:
            pass
        return events

    def _dispatch(self, kind: str, payload, events: list[ServiceEvent]) -> None:
        if kind == "log":
            events.append(Log(str(payload)))
        elif kind in ("health_ok", "health_fail"):
            bind, _, detail = str(payload).partition("|")
            self._on_health(kind == "health_ok", bind, detail or str(payload), events)
        elif kind == "exit":
            self._on_instance_exit(str(payload or ""), events)
        elif kind == "start_done":
            self._on_start_done(str(payload or ""), events)

    def _on_start_done(self, summary: str, events: list[ServiceEvent]) -> None:
        if not self._starting:
            return
        self._starting = False
        self._start_thread = None
        cfg = self._start_cfg or ServerConfig()
        self._start_cfg = None
        events.append(Log(summary))

        running = len(self.manager.running_states)
        total = len(self.manager.states)
        if running == 0:
            self._set_status("启动失败", "err")
            events.append(Log(self.manager.failures_text()))
            events.append(StateChanged("start_failed"))
            events.append(StartFinished(summary))
            return

        if running == total:
            self._set_status("运行中", "run")
        else:
            self._set_status(self.manager.status_text, "warn")
        for st in self.manager.running_states:
            tag = "（已降级：未使用自定义皮肤）" if st.degraded else ""
            events.append(Log(f"已启动：{st.display} · {st.url}{tag}"))
        if self.manager.failed_states():
            events.append(Log(self.manager.failures_text()))
        self._start_health(cfg)
        events.append(StateChanged("started"))
        events.append(StartFinished(summary))

    def _on_health(self, ok: bool, bind: str, detail: str,
                   events: list[ServiceEvent]) -> None:
        state = next((s for s in self.manager.states if s.bind == bind), None)
        if state is None or state.process is None or not state.process.running:
            return
        if not ok:
            if state.status == "运行中":
                state.status = "无响应"
                state.detail = "健康检查连续失败"
                dead = sum(1 for s in self.manager.states if s.status == "无响应")
                self._set_status(
                    "所有地址无响应 · 进程仍在" if dead == len(self.manager.states)
                    else "部分地址无响应 · 进程仍在", "warn")
                events.append(Log(
                    f"[{state.display}] 服务无响应：健康检查连续失败（{detail}）"))
                events.append(HealthChanged(bind, False, detail))
                events.append(StateChanged("health"))
        elif state.status == "无响应":
            state.status = "运行中"
            state.detail = ""
            self._set_status(
                self.manager.status_text,
                "run" if len(self.manager.running_states)
                == len(self.manager.states) else "warn")
            events.append(Log(f"[{state.display}] 服务已恢复响应（{detail}）"))
            events.append(HealthChanged(bind, True, detail))
            events.append(StateChanged("health"))

    def _on_instance_exit(self, bind: str, events: list[ServiceEvent]) -> None:
        state = next((s for s in self.manager.states if s.bind == bind), None)
        if state is None:
            return
        if state.process is not None and state.process.running:
            return
        # 「启动中」交给 wait_ready 定性；「已停止」是用户主动停止，不要改写
        if state.status in ("启动中", "已停止"):
            return
        if state.status == "失败":
            state.detail = state.detail or "进程已退出"
        else:
            state.status = "已退出"
            state.detail = "进程已退出"
        events.append(ProcessExited(bind))
        if self._starting:
            events.append(StateChanged("exit"))
            return
        if not self.manager.running:
            self._stop_health()
            if self.manager.failed_states():
                self._set_status(self.manager.status_text, "err")
            else:
                self._set_status("已退出", "warn")
            events.append(Log("dufs 进程已退出"))
        else:
            self._set_status(self.manager.status_text, "warn")
            events.append(Log(f"[{state.display}] dufs 进程已退出，其余地址仍在运行"))
        events.append(StateChanged("exit"))
