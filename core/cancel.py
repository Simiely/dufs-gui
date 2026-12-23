"""协作取消的最小契约：一个 Event + 单调时钟截止时间。

Python 线程无法被外部强杀（见官方 threading 文档），所以所有长等待都必须
主动检查取消信号并尽快返回；这里只提供检查与可取消等待，不额外引入类。
"""

from __future__ import annotations

import threading
import time


class Cancelled(Exception):
    """当前操作已被协作取消。"""


def check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def wait(cancel: threading.Event | None, seconds: float) -> bool:
    """等待最多 seconds 秒；返回 True 表示期间收到取消。"""
    delay = max(0.0, float(seconds))
    if cancel is None:
        time.sleep(delay)
        return False
    return cancel.wait(delay)


def remaining(deadline: float | None) -> float | None:
    """距离单调截止时间还剩多少秒；未设置截止时间返回 None。"""
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())
