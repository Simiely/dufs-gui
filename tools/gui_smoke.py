"""真机自检：用真实 tkinter 渲染最朴素主界面，验证单测覆盖不到的部分。

检查三件事：
1. 真实布局：窗口与日志区能正常映射、无控件被裁到屏外；
2. 真实进程：用 bin/dufs.exe 真起一次服务，HTTP 取文件、停止后端口释放；
3. 真实交互：失败详情展示、地址复制、日志裁剪与上翻不被打断。

用法：
    python tools/gui_smoke.py                  # 只跑检查
    python tools/gui_smoke.py --shots out/     # 顺便截图（需要 Pillow）

前置：解释器必须带 tkinter；bin/dufs.exe 缺失时自动跳过启动相关检查。
退出码：0 全部通过，1 有失败，2 环境不满足。
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import tempfile
import time
import urllib.request
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def need_tkinter() -> None:
    try:
        import tkinter

        tkinter.TkVersion  # 真引用一次，避免"导入即未使用"
    except Exception as e:  # noqa: BLE001
        print(f"[SKIP] 当前解释器没有 tkinter：{e}")
        print("       请换 python.org 官方 CPython 3.12+ 再跑本工具。")
        raise SystemExit(2)


class Checker:
    def __init__(self) -> None:
        self.rows: list[tuple[str, bool, str]] = []

    def __call__(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append((name, bool(ok), detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" :: {detail}" if detail else ""))
        return bool(ok)

    def summary(self) -> int:
        bad = [r for r in self.rows if not r[1]]
        print(f"\n{len(self.rows) - len(bad)}/{len(self.rows)} 通过")
        for name, _, detail in bad:
            print(f"  - {name} :: {detail}")
        return 0 if not bad else 1


def pump(gui, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            gui.update()
        except Exception:  # noqa: BLE001
            return
        time.sleep(0.02)


def pump_until(gui, predicate, timeout: float = 5.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            gui.update()
        except Exception:  # noqa: BLE001
            return predicate()
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


def start_and_wait(gui, timeout: float = 25.0) -> tuple[float, tuple]:
    t0 = time.time()
    gui._start()
    gui.update()
    snap = (gui.service.snapshot().starting or gui._pending_start,
            gui.v_status.get(), str(gui.btn_start.cget("state")))
    while (gui.service.snapshot().starting or gui._pending_start) \
            and time.time() - t0 < timeout:
        gui.update()
        time.sleep(0.03)
    return time.time() - t0, snap


def main() -> int:
    parser = argparse.ArgumentParser(description="dufs-gui 真机自检")
    parser.add_argument("--shots", default="", help="截图输出目录（需要 Pillow）")
    args = parser.parse_args()

    need_tkinter()
    tmp_home = tempfile.mkdtemp(prefix="dufsgui-smoke-")
    os.environ["APPDATA"] = tmp_home
    os.environ["LOCALAPPDATA"] = tmp_home

    import app as appmod  # noqa: E402
    from core.instances import InstanceStatus, InstanceView  # noqa: E402
    from core.netutil import find_free_port  # noqa: E402
    from core.service import Level, ServiceStatus  # noqa: E402

    shot_dir = Path(args.shots).resolve() if args.shots else None
    grab = None
    if shot_dir:
        from PIL import ImageGrab  # 只有截图才需要，缺了不挡检查

        shot_dir.mkdir(parents=True, exist_ok=True)
        grab = ImageGrab

    def shot(widget, name: str) -> None:
        if grab is None:
            return
        widget.update_idletasks()
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        w, h = widget.winfo_width(), widget.winfo_height()
        grab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(shot_dir / f"{name}.png")
        print(f"[shot] {name} {w}x{h}")

    check = Checker()
    share = Path(tempfile.mkdtemp(prefix="dufsgui-share-"))
    (share / "hello.txt").write_text("dufs-gui smoke\n", encoding="utf-8")
    has_dufs = (REPO / "bin" / "dufs.exe").exists()
    port = find_free_port(5300)

    gui = appmod.PlainGui()
    try:
        gui.attributes("-topmost", True)
        pump(gui, 0.6)
        pump_until(gui, lambda: gui.service.snapshot().runtime_checked, 5.0)
        pump(gui, 0.1)
        shot(gui, "01-idle")
        check("界面可构建", gui.v_status.get() == "未启动", gui.v_status.get())
        check("主界面控件已映射",
              gui.winfo_ismapped() and gui.log_text.winfo_ismapped()
              and gui.lb_urls.winfo_ismapped(),
              f"root={gui.winfo_width()}x{gui.winfo_height()}")
        check("空闲态按钮状态",
              str(gui.btn_start.cget("state")) == "normal"
              and str(gui.btn_stop.cget("state")) == "disabled",
              f"{gui.btn_start.cget('state')}/{gui.btn_stop.cget('state')}")

        if has_dufs and any(item.address == "127.0.0.1" and item.bindable
                            for item in gui._bind_items):
            gui.v_path.set(str(share))
            gui.v_port.set(str(port))
            gui._set_bind_selection(["127.0.0.1"])
            gui._refresh_preview()
            pump(gui, 0.3)
            check("地址预览已生成", len(gui._url_rows) == 1,
                  str(gui._url_rows))
            elapsed, starting = start_and_wait(gui)
            pump(gui, 0.6)
            shot(gui, "02-running")
            check("启动期间状态与按钮锁定",
                  starting == (True, "启动中…", "disabled"), repr(starting))
            check("启动不阻塞主线程（<5s）", elapsed < 5, f"{elapsed:.2f}s")
            check("运行态状态与按钮",
                  gui.v_status.get() == "运行中"
                  and str(gui.btn_stop.cget("state")) == "normal",
                  gui.v_status.get())
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/hello.txt", timeout=3) as r:
                    ok = r.status == 200
            except Exception as e:  # noqa: BLE001
                ok = False
                print("   HTTP 取文件失败：", e)
            check("HTTP 能取到共享文件", ok, f"127.0.0.1:{port}")

            gui.lb_urls.selection_set(0)
            gui._copy_url()
            pump(gui, 0.2)
            try:
                clip = gui.clipboard_get()
            except Exception:  # noqa: BLE001
                clip = ""
            check("复制按钮复制选中地址",
                  clip == f"http://127.0.0.1:{port}/", clip)

            gui._stop()
            pump_until(
                gui,
                lambda: gui.service.snapshot().status is ServiceStatus.IDLE
                and str(gui.btn_start.cget("state")) == "normal",
                4.0)
            pump(gui, 0.1)
            with socket.socket() as s:
                s.settimeout(0.4)
                released = s.connect_ex(("127.0.0.1", port)) != 0
            check("停止后端口释放", released, f"127.0.0.1:{port}")
            check("停止后按钮复位",
                  str(gui.btn_start.cget("state")) == "normal"
                  and str(gui.btn_stop.cget("state")) == "disabled",
                  f"{gui.btn_start.cget('state')}/{gui.btn_stop.cget('state')}")
        else:
            print("[SKIP] 缺少 bin/dufs.exe 或 127.0.0.1 网卡，跳过启动/停止检查")

        # 失败详情：用一份只读失败快照驱动渲染（工作线程拥有真实状态，这里只做展示验证）
        original_snap = gui.service.snapshot()
        failed_view = InstanceView(
            bind="127.0.0.1", label="仅本机",
            url=f"http://127.0.0.1:{port}/", port=port,
            status=InstanceStatus.FAILED, status_text="失败",
            detail="端口已被占用", degraded=False)
        gui.service._snapshot = replace(
            original_snap, status=ServiceStatus.FAILED, status_text="启动失败",
            level=Level.ERR, starting=False, stopping=False, running=False,
            busy=False, states=(failed_view,),
            failures_text="仅本机：端口已被占用", running_urls=())
        gui._render()
        pump(gui, 0.4)
        shot(gui, "03-failure-detail")
        shown = gui.detail_text.get("1.0", "end").strip()
        check("失败详情可见", "端口已被占用" in shown, shown)
        gui.service._snapshot = original_snap
        gui._render()
        pump(gui, 0.2)
        check("清除失败后详情为空",
              gui.detail_text.get("1.0", "end").strip() == "")

        # 日志：上限、上翻不被拽回
        gui._clear_log()
        gui._append_logs([f"smoke {i}" for i in range(2300)])
        pump(gui, 0.3)
        lines = int(gui.log_text.index("end-1c").split(".")[0])
        check("日志行数被裁剪", 0 < lines <= 2100, f"{lines} 行")
        gui.log_text.yview_moveto(0.0)
        pump(gui, 0.2)
        before = gui.log_text.yview()[0]
        gui._log("上翻时不应被拽回底部")
        pump(gui, 0.2)
        check("上翻时不被拽到底部", abs(gui.log_text.yview()[0] - before) < 0.02,
              f"{before:.3f} -> {gui.log_text.yview()[0]:.3f}")
        shot(gui, "04-log")
    finally:
        try:
            gui.on_close()
        except Exception:  # noqa: BLE001
            pass
        import shutil

        shutil.rmtree(share, ignore_errors=True)
        shutil.rmtree(tmp_home, ignore_errors=True)

    return check.summary()


if __name__ == "__main__":
    raise SystemExit(main())
