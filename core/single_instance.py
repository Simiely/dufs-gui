"""Windows 单实例：同一用户会话只允许一个 Dufs GUI 进程。

第二个实例启动时直接退出，不加载配置、不生成皮肤副本、不碰共享文件。
非 Windows 平台不启用（返回未占用）。
"""

from __future__ import annotations

import os

MUTEX_NAME = "Local\\DufsGui"
ERROR_ALREADY_EXISTS = 183


class SingleInstance:
    """持有命名互斥量；对象存活期间互斥量有效。"""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self.already_running = False
        self._handle = None
        self._kernel32 = None
        if os.name != "nt":
            return
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                          ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            # 拿不到互斥量时不阻断启动
            return
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            self.already_running = True
            return
        self._handle = handle
        self._kernel32 = kernel32

    def close(self) -> None:
        if self._handle is not None and self._kernel32 is not None:
            try:
                self._kernel32.CloseHandle(self._handle)
            except Exception:  # noqa: BLE001
                pass
        self._handle = None
        self._kernel32 = None
