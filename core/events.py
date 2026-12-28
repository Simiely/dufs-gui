"""跨线程事件模型与双通道事件总线。

控制事件走 SimpleQueue：永不阻塞、永不丢；
高频日志走有界 Queue：生产端 put_nowait，满则计数丢弃，由消费端补报。
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Union

#: 日志通道默认容量；达到上限说明消费端严重落后，直接丢弃诊断行
LOG_QUEUE_MAX = 4000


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


@dataclass(frozen=True)
class Stopped:
    reason: str = ""


@dataclass(frozen=True)
class ErrorOccurred:
    title: str
    message: str


ServiceEvent = Union[
    Log, StateChanged, HealthChanged, StartFinished, ProcessExited,
    Stopped, ErrorOccurred,
]


class EventBus:
    """控制通道永不阻塞、日志通道有界可丢；跨线程安全。"""

    def __init__(self, log_maxsize: int = LOG_QUEUE_MAX,
                 wakeup: threading.Event | None = None) -> None:
        self._control: queue.SimpleQueue = queue.SimpleQueue()
        self._logs: queue.Queue = queue.Queue(maxsize=max(1, int(log_maxsize)))
        self._wakeup = wakeup
        self._lock = threading.Lock()
        self._dropped = 0

    def emit(self, event) -> None:
        """投递控制事件：SimpleQueue 永不阻塞。"""
        self._control.put(event)
        if self._wakeup is not None:
            self._wakeup.set()

    def log(self, line: str) -> None:
        """投递一行高频日志：满了直接丢弃并计数，绝不阻塞；同时唤醒等待方。"""
        try:
            self._logs.put_nowait(line)
        except queue.Full:
            with self._lock:
                self._dropped += 1
        if self._wakeup is not None:
            self._wakeup.set()

    def get_control_nowait(self):
        try:
            return self._control.get_nowait()
        except queue.Empty:
            return None

    def get_log_nowait(self) -> str | None:
        try:
            return self._logs.get_nowait()
        except queue.Empty:
            return None

    def get_nowait(self):
        """控制事件优先，其次日志；无事件时返回 None。"""
        event = self.get_control_nowait()
        if event is not None:
            return event
        line = self.get_log_nowait()
        return Log(line) if line is not None else None

    def take_dropped(self) -> int:
        with self._lock:
            n = self._dropped
            self._dropped = 0
            return n
