"""多地址实例管理：每块选中的网卡一个 dufs 进程。

为什么不用 dufs 原生的逗号多绑定：实测 0.47 支持 ``-b a,b``，但端口冲突等
失败是"全有或全无"——一个地址起不来整进程退出，无法满足"其他照常启动、
明确报出哪个地址失败"。因此这里按地址拆分进程，各自绑定自己的 IP、共用
同一端口（不同 IP 同端口合法）、同一目录与同一套参数。

所有子进程逐个加入同一个 Windows Job Object，父进程退出时一起结束。
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from .events import EventBus, Log
from .launch import LaunchPlan, summarize_start_results
from .netutil import port_in_use
from .server import DufsProcess, _WinJob

#: 单实例等待就绪的最长时间；多个实例并行等待，不叠加
DEFAULT_WAIT = 8.0
#: 多地址停止共享的总预算（先统一发信号，再在同一个 deadline 内等待）
STOP_TIMEOUT = 5.0
#: 启动被取消时统一返回的汇总文案
CANCELED_SUMMARY = "已取消启动"


class InstanceStatus(str, Enum):
    """实例状态真源：内部比较用枚举，中文只从展示映射表取。"""

    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    FAILED = "failed"
    STOPPED = "stopped"
    UNRESPONSIVE = "unresponsive"
    EXITED = "exited"


INSTANCE_STATUS_TEXT = {
    InstanceStatus.IDLE: "未启动",
    InstanceStatus.STARTING: "启动中",
    InstanceStatus.RUNNING: "运行中",
    InstanceStatus.FAILED: "失败",
    InstanceStatus.STOPPED: "已停止",
    InstanceStatus.UNRESPONSIVE: "无响应",
    InstanceStatus.EXITED: "已退出",
}

_RUNNING_STATUSES = frozenset({InstanceStatus.RUNNING, InstanceStatus.UNRESPONSIVE})
_LIVE_STATUSES = frozenset({
    InstanceStatus.STARTING, InstanceStatus.RUNNING, InstanceStatus.FAILED,
    InstanceStatus.UNRESPONSIVE, InstanceStatus.EXITED,
})


@dataclass(frozen=True)
class InstanceView:
    """交给界面渲染的只读快照项。"""

    bind: str
    label: str
    url: str
    port: int
    status: InstanceStatus
    status_text: str
    detail: str
    degraded: bool

    @property
    def display(self) -> str:
        return self.label or self.bind or "（未知地址）"

    @property
    def running(self) -> bool:
        return self.status in _RUNNING_STATUSES

    @property
    def live(self) -> bool:
        """是否应出现在地址列表（未启动/已停止之外的状态）。"""
        return self.status in _LIVE_STATUSES


@dataclass
class InstanceState:
    bind: str
    label: str
    url: str
    port: int
    status: InstanceStatus = InstanceStatus.IDLE
    detail: str = ""
    process: DufsProcess | None = None
    plan: LaunchPlan | None = None
    degraded: bool = False
    #: 失败原因是否与网页皮肤有关、值得去掉皮肤再试一次。
    #: 端口冲突这类失败重试毫无意义，还会把「别人占着的端口」误当成自己的
    #: 就绪信号（实测会谎报「降级启动成功」并汇总成「均已启动」）。
    retry_skin: bool = True

    @property
    def running(self) -> bool:
        return self.status in _RUNNING_STATUSES and self.process is not None \
            and self.process.running

    @property
    def display(self) -> str:
        return self.label or self.bind or "（未知地址）"

    @property
    def status_text(self) -> str:
        return INSTANCE_STATUS_TEXT[self.status]

    def to_view(self) -> InstanceView:
        return InstanceView(
            bind=self.bind,
            label=self.label,
            url=self.url,
            port=self.port,
            status=self.status,
            status_text=self.status_text,
            detail=self.detail,
            degraded=self.degraded,
        )


class InstanceManager:
    """一次操作启停全部地址，并保留每个地址的状态与失败原因。"""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self.states: list[InstanceState] = []
        self.last_summary = ""
        self._job: _WinJob | None = (_WinJob() if os.name == "nt" else None)

    # ---------- 状态 ----------
    @property
    def running_states(self) -> list[InstanceState]:
        return [s for s in self.states if s.running]

    @property
    def running(self) -> bool:
        return bool(self.running_states)

    @property
    def status_text(self) -> str:
        total = len(self.states)
        if total == 0:
            return "未启动"
        running = len(self.running_states)
        failed = self.failed_states()
        if running == total:
            return f"运行中 · {total} 个地址"
        # 失败数量放在状态栏做摘要，具体原因在失败详情区，避免两处重复长文案
        suffix = f" · {len(failed)} 个失败" if failed else ""
        if running:
            return f"{total} 个中 {running} 个已启动{suffix}"
        return f"启动失败{suffix}" if failed else "未启动"

    def failed_states(self) -> list[InstanceState]:
        return [s for s in self.states if s.status is InstanceStatus.FAILED]

    def failures_text(self) -> str:
        lines = []
        for s in self.failed_states():
            lines.append(f"{s.display}：{s.detail or '未知原因'}")
        return "\n".join(lines) or "没有失败项"

    # ---------- 启停 ----------
    def start(self, binary: str | os.PathLike, plans: list[LaunchPlan] | tuple[LaunchPlan, ...],
              labels: dict[str, str] | None = None,
              wait: float = DEFAULT_WAIT,
              probe: Callable[[int, str], bool] = port_in_use,
              cancel: threading.Event | None = None) -> str:
        """启动全部地址，返回可直接展示的汇总文案（不抛异常）。

        只在服务工作线程调用；本方法内部同步调用 stop()，不做跨线程并发控制。
        取消信号会穿透端口探测、等待就绪与降级重试；取消时清理本轮已拉起进程。
        """
        self.stop()
        if cancel is not None and cancel.is_set():
            self.last_summary = CANCELED_SUMMARY
            return self.last_summary
        labels = labels or {}
        plans = list(plans)
        self.states = [
            InstanceState(
                bind=plan.bind,
                label=labels.get(plan.bind, plan.bind),
                url=plan.url,
                port=plan.port,
                plan=plan,
            )
            for plan in plans
        ]
        if self._job is None and os.name == "nt":
            self._job = _WinJob()

        pending: list[InstanceState] = []
        for st in self.states:
            if cancel is not None and cancel.is_set():
                return self._abort_start()
            if not st.plan:
                st.status, st.detail = InstanceStatus.FAILED, "缺少启动计划"
                continue
            if probe(st.port, st.plan.host_check):
                # 只影响该地址：不启动这一项，其他地址继续
                st.status, st.detail = InstanceStatus.FAILED, f"端口 {st.port} 已被占用"
                st.retry_skin = False      # 换皮肤解决不了端口冲突
                self.bus.emit(Log(f"[{st.display}] 端口 {st.port} 已被占用，跳过"))
                continue
            if self._spawn(st, binary):
                pending.append(st)

        if not self._wait_all(pending, wait, cancel):
            return self._abort_start()

        # 皮肤导致启动失败时，对失败项统一降级重试一次（不写盘、不影响其他实例）。
        # 端口冲突不在其列：不是皮肤造成的，重试只会撞上同一个占用者。
        retry = [s for s in self.states if s.status is InstanceStatus.FAILED and s.plan
                 and s.plan.fallback_args and s.retry_skin]
        if retry and not self._retry_without_skin_batch(retry, binary, wait, cancel):
            return self._abort_start()

        results = [(s.bind, s.status is InstanceStatus.RUNNING, s.detail)
                   for s in self.states]
        self.last_summary = summarize_start_results(results)
        # 汇总文案只由界面层记一次（_on_start_done）：这里再记一遍会让部分失败时
        # 同一句汇总在运行日志里出现两行，用户会以为启动了两次。
        return self.last_summary

    def _abort_start(self) -> str:
        self.stop()
        self.last_summary = CANCELED_SUMMARY
        return self.last_summary

    def _spawn(self, st: InstanceState, binary: str | os.PathLike,
               args: tuple[str, ...] | None = None) -> bool:
        assert st.plan is not None
        st.process = DufsProcess(
            self.bus, job=self._job,
            prefix=f"[{st.display}] ", tag=st.bind)
        try:
            st.process.start(binary, list(args or st.plan.args))
        except Exception as e:  # noqa: BLE001
            st.status, st.detail = InstanceStatus.FAILED, f"启动失败：{e}"
            # 进程根本没起来（exe 缺失/无执行权限/路径非法）：换皮肤救不了，不要重试
            st.retry_skin = False
            self.bus.emit(Log(f"[{st.display}] 启动失败：{e}"))
            return False
        st.status, st.detail = InstanceStatus.STARTING, ""
        return True

    def _wait_all(self, pending: list[InstanceState], wait: float,
                  cancel: threading.Event | None = None) -> bool:
        """并行等待就绪；取消时返回 False，任务都在一个共享 deadline 内收敛。"""
        if cancel is not None and cancel.is_set():
            return False
        pending = [st for st in pending if st.plan is not None and st.process is not None]
        if not pending:
            return True
        deadline = time.monotonic() + max(0.0, float(wait))
        futures = {}
        # 所有地址同时开始等待：任务只是轮询/睡眠（I/O bound），限制成 8 会让
        # 第 9 个以后的地址在队列里耗掉共享 deadline，被误判超时。
        with ThreadPoolExecutor(max_workers=len(pending)) as pool:
            for st in pending:
                plan = st.plan
                futures[pool.submit(st.process.wait_ready, st.port,
                                    plan.host_check, wait, cancel=cancel,
                                    deadline=deadline)] = st
            cancelled = False
            for fut, st in futures.items():
                try:
                    ready = fut.result()
                except Exception:  # noqa: BLE001
                    ready = False
                if ready is None:
                    cancelled = True
                    continue
                if ready:
                    st.status, st.detail = InstanceStatus.RUNNING, ""
                else:
                    st.status = InstanceStatus.FAILED
                    st.detail = self._failure_reason(st)
        if cancel is not None and cancel.is_set():
            return False
        return not cancelled

    def _failure_reason(self, st: InstanceState) -> str:
        if st.process is None:
            return "进程未启动"
        out = st.process.recent_output(6)
        if out:
            return out.replace("\n", " / ")[-300:]
        return f"端口 {st.port} 未就绪（进程可能已退出）"

    def _retry_without_skin_batch(self, retry: list[InstanceState],
                                  binary: str | os.PathLike, wait: float,
                                  cancel: threading.Event | None = None) -> bool:
        """失败项统一清理旧进程后并行重试；返回 False 表示被取消。"""
        if cancel is not None and cancel.is_set():
            return False
        old = [st.process for st in retry if st.process is not None]
        self._stop_processes(old)
        for st in retry:
            st.process = None
        pending: list[InstanceState] = []
        for st in retry:
            if cancel is not None and cancel.is_set():
                return False
            assert st.plan is not None
            self.bus.emit(Log(
                f"[{st.display}] 首次启动未就绪，尝试不带网页皮肤重试…"))
            if self._spawn(st, binary, st.plan.fallback_args):
                pending.append(st)
        if cancel is not None and cancel.is_set():
            return False
        if not self._wait_all(pending, wait, cancel):
            return False
        for st in pending:
            if st.status is InstanceStatus.RUNNING:
                st.degraded = True
                st.detail = "已降级：本次未使用自定义网页皮肤"
                self.bus.emit(Log(
                    f"[{st.display}] 已不带皮肤启动成功（本次临时降级）"))
        return True

    def add_binds(self, binary: str | os.PathLike,
                  plans: list[LaunchPlan] | tuple[LaunchPlan, ...],
                  labels: dict[str, str] | None = None,
                  wait: float = DEFAULT_WAIT,
                  probe: Callable[[int, str], bool] = port_in_use,
                  cancel: threading.Event | None = None) -> str:
        """运行中增量新增地址：只启动新增项，不影响其他地址的现有进程。

        返回本次新增项的汇总文案（不抛异常）；取消时只清理本轮新增的进程。
        """
        labels = labels or {}
        plans = list(plans)
        if self._job is None and os.name == "nt":
            self._job = _WinJob()
        new_states = [
            InstanceState(
                bind=plan.bind,
                label=labels.get(plan.bind, plan.bind),
                url=plan.url,
                port=plan.port,
                plan=plan,
            )
            for plan in plans
        ]
        self.states.extend(new_states)
        pending: list[InstanceState] = []
        for st in new_states:
            if cancel is not None and cancel.is_set():
                return self._abort_add(new_states)
            if not st.plan:
                st.status, st.detail = InstanceStatus.FAILED, "缺少启动计划"
                continue
            if probe(st.port, st.plan.host_check):
                st.status, st.detail = InstanceStatus.FAILED, f"端口 {st.port} 已被占用"
                st.retry_skin = False
                self.bus.emit(Log(f"[{st.display}] 端口 {st.port} 已被占用，跳过"))
                continue
            if self._spawn(st, binary):
                pending.append(st)
        if not self._wait_all(pending, wait, cancel):
            return self._abort_add(new_states)
        retry = [s for s in new_states if s.status is InstanceStatus.FAILED
                 and s.plan and s.plan.fallback_args and s.retry_skin]
        if retry and not self._retry_without_skin_batch(retry, binary, wait, cancel):
            return self._abort_add(new_states)
        results = [(s.bind, s.status is InstanceStatus.RUNNING, s.detail)
                   for s in new_states]
        self.last_summary = summarize_start_results(results)
        return self.last_summary

    def _abort_add(self, added: list[InstanceState]) -> str:
        """取消增量新增：只停新增项并剔除它们的状态，保留原有地址。"""
        procs = [s.process for s in added if s.process is not None]
        self._stop_processes(procs)
        for st in added:
            st.process = None
        self.states = [s for s in self.states if all(s is not x for x in added)]
        self.last_summary = CANCELED_SUMMARY
        return self.last_summary

    def remove_binds(self, binds: set[str] | list[str] | tuple[str, ...],
                     timeout: float = STOP_TIMEOUT) -> list[InstanceState]:
        """运行中增量移除地址：只停止被移除项并删掉它们的状态。"""
        wanted = set(binds)
        removed = [s for s in self.states if s.bind in wanted]
        if not removed:
            return []
        procs = [s.process for s in removed if s.process is not None]
        self._stop_processes(procs, timeout=timeout)
        for st in removed:
            st.process = None
            st.status = InstanceStatus.STOPPED
            st.detail = ""
        self.states = [s for s in self.states if s.bind not in wanted]
        return removed

    def _stop_processes(self, processes: list[DufsProcess],
                        timeout: float = STOP_TIMEOUT) -> None:
        """向全部进程统一发信号，再共享一个 deadline 等待，避免 N×timeout。"""
        if not processes:
            return
        deadline = time.monotonic() + timeout
        for p in processes:
            try:
                p.signal_terminate()
            except Exception:  # noqa: BLE001
                pass
        for p in processes:
            try:
                p.finish_stop(deadline)
            except Exception:  # noqa: BLE001
                pass

    def stop(self, timeout: float = STOP_TIMEOUT) -> None:
        """同步停止全部实例（只由服务工作线程调用）。"""
        job, self._job = self._job, None
        if job is not None:
            # 先关闭共享 Job：即使个别 terminate 失败，内核也会结束作业内所有进程
            job.close()
        procs = [st.process for st in self.states if st.process is not None]
        self._stop_processes(procs, timeout=timeout)
        for st in self.states:
            st.process = None
            # 主动停止即结束本轮状态：失败项也归「已停止」，否则界面会一直
            # 挂着上一轮的失败详情，看起来像当前仍出错。
            if st.status is not InstanceStatus.IDLE:
                st.status = InstanceStatus.STOPPED
            st.detail = ""
