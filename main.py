"""Dufs GUI 入口。

崩溃兜底必须最先安装：打包后的 exe 用 --console=False，
未捕获异常会直接静默退出（表现为"双击闪退"），看不到任何报错。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import timing  # noqa: E402

timing.mark("script")

from core import crashlog  # noqa: E402


def _native_message(title: str, text: str) -> None:
    """无 tkinter 依赖的系统弹窗（仅 Windows，失败静默）。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
    except Exception:  # noqa: BLE001
        pass


# 自检是给机器读的：它不该弹窗。无桌面会话（CI / 服务账户）里 messagebox 会
# 一直等下去，表现为"程序卡死"——真实故障（如编码错误）反而被掩盖成超时。
crashlog.install(popup="--selftest" not in sys.argv, notifier=_native_message)
timing.mark("crashlog")

# 自检要在 import app（可能失败）之前，否则 tkinter 坏了就啥也看不到
if "--selftest" in sys.argv:
    # 必须先钉住编码：重定向时 stdout 可能是 cp1252，中文一 print 就抛异常
    crashlog.ensure_utf8_stdio()
    print(crashlog.env_report())
    # 顺带验证二维码模块已打进冻结产物（纯标准库，不依赖 PIL）
    try:
        from core.qr import matrix_for, png_bytes

        modules = matrix_for("http://127.0.0.1:5000/")
        print(f"qr          : {len(modules)}x{len(modules)}，"
              f"png {len(png_bytes(modules))} 字节")
    except Exception as e:  # noqa: BLE001
        print(f"qr          : 失败 -> {type(e).__name__}: {e}")
    # 纯 ASCII 的结束标记：上面的报告含中文，调用方的控制台编码一旦不对就会
    # 解成乱码——用这一行加上退出码，给机器一个不受代码页影响的判定依据。
    print("SELFTEST-OK")
    sys.exit(0)

# 单实例互斥要在加载配置/生成皮肤/定位 dufs 之前拿到：第二个实例直接退出，
# 不触碰任何共享文件。
from core.single_instance import SingleInstance  # noqa: E402

_instance = SingleInstance()
if _instance.already_running:
    _native_message("Dufs GUI", "Dufs GUI 已经在运行，请切换到已打开的窗口。")
    sys.exit(0)

from app import main  # noqa: E402

timing.mark("imports_done")

if __name__ == "__main__":
    main()
