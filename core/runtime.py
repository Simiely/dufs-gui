"""dufs 运行时：二进制定位与版本探测的唯一入口。

进程启停不在这里：多地址场景由 ``InstanceManager`` 逐个地址管理
（见 core/instances.py）。这里只回答"用哪个 dufs、什么版本"，
避免再出现第二份"是否在运行"的状态。
"""

from __future__ import annotations

import threading
from pathlib import Path

from . import dufsbin


class DufsRuntime:
    """把"找二进制 → 读版本"收敛到一处；进程状态归 InstanceManager。"""

    def __init__(self) -> None:
        self.info: dufsbin.DufsInstall | None = None

    # ---------- 定位 / 版本 ----------
    def locate(self, cancel: threading.Event | None = None) -> dufsbin.DufsInstall | None:
        """只查找已存在的 dufs（不会复制到用户数据目录）。"""
        self.info = dufsbin.describe(dufsbin.find_dufs(cancel), cancel=cancel)
        return self.info

    def ensure(self, cancel: threading.Event | None = None) -> dufsbin.DufsInstall | None:
        """确保 dufs 已安装到用户数据目录（首次运行会复制内置副本）。"""
        self.info = dufsbin.describe(dufsbin.ensure_dufs(cancel), cancel=cancel)
        return self.info

    def adopt(self, path: str | Path,
              cancel: threading.Event | None = None) -> dufsbin.DufsInstall:
        """用户手动指定 dufs，复制到数据目录并刷新版本。"""
        target = dufsbin.install_custom(path, cancel=cancel)
        self.info = dufsbin.describe(target, cancel=cancel)
        return self.info

    @property
    def path(self) -> Path | None:
        return self.info.path if self.info else None

    @property
    def version(self) -> str:
        return self.info.version if self.info else ""

    @property
    def semver(self) -> str:
        return dufsbin.parse_version(self.version)
