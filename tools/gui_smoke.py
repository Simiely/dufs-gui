"""真机自检：用真实 tkinter 渲染一遍主界面，检查桩测试覆盖不到的部分。

为什么需要它：`tests/` 跑在 `tk_stub.py` 上，桩没有真实几何，`winfo_width/height`
是常量，所以「卡片装不装得下内容」这类问题在单测里永远是绿的（v1.7.0 的
「状态卡片裁掉按钮与失败详情」就是这样漏到真机的）。本工具补三件事：

1. **真实几何**：容器高度必须 >= 内容请求高度，动态增删行后还要能缩回去；
2. **真实进程**：用 `bin/dufs.exe` 真起一次服务，HTTP 取文件、停止后端口释放；
3. **真实交互**：网卡弹窗刷新到空态后「确定」必须置灰。

用法：
    python tools/gui_smoke.py                  # 只跑检查
    python tools/gui_smoke.py --shots out/     # 顺便截图（需要 Pillow）

前置：解释器必须带 tkinter（python.org 官方包有，conda/嵌入式版常缺）；
`bin/dufs.exe` 缺失时自动跳过启动相关检查，只跑布局与弹窗部分。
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
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def need_tkinter() -> None:
    try:
        import tkinter  # noqa: F401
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


def start_and_wait(gui, timeout: float = 25.0) -> tuple[float, tuple]:
    """点「开启共享」并等启动收口；返回 (耗时, 启动瞬间的快照)。"""
    t0 = time.time()
    gui._start()
    gui.update()                      # 让「启动中…」这一帧真正画出来
    snap = (gui._starting, gui.v_status.get(), gui.btn_start._state)
    while gui._starting and time.time() - t0 < timeout:
        gui.update()
        time.sleep(0.03)
    return time.time() - t0, snap


def main() -> int:
    parser = argparse.ArgumentParser(description="dufs-gui 真机自检")
    parser.add_argument("--shots", default="", help="截图输出目录（需要 Pillow）")
    args = parser.parse_args()

    need_tkinter()
    # 配置与缓存都落到临时目录，不碰用户 %APPDATA%
    tmp_home = tempfile.mkdtemp(prefix="dufsgui-smoke-")
    os.environ["APPDATA"] = tmp_home
    os.environ["LOCALAPPDATA"] = tmp_home

    import app as appmod  # noqa: E402
    from core.instances import InstanceState  # noqa: E402
    from core.netutil import find_free_port  # noqa: E402
    from ui.roundrect import RoundPanel  # noqa: E402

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

    gui = appmod.DufsGui()
    try:
        gui.attributes("-topmost", True)
        pump(gui, 0.6)
        shot(gui, "01-idle")
        check("界面可构建", gui.v_status.get() == "未启动", gui.v_status.get())

        # 1) 自适应卡片：内容请求高度 <= 面板高度（v1.7.0 的裁切回归）
        panel = gui.status_rows_host.master.master
        check("空闲态状态卡片不欠高",
              panel.winfo_height() >= gui.status_rows_host.master.winfo_reqheight(),
              f"panel={panel.winfo_height()} req={gui.status_rows_host.master.winfo_reqheight()}")

        # 2) 真实启动链路
        if has_dufs:
            gui.v_path.set(str(share))
            gui.v_port.set(str(port))
            gui._refresh_preview()
            gui.bindlist.set_selection(["127.0.0.1"])
            pump(gui, 0.3)
            elapsed, starting = start_and_wait(gui)
            pump(gui, 0.6)
            shot(gui, "02-running")
            check("启动期间状态与按钮锁定",
                  starting == (True, "启动中…", "disabled"), repr(starting))
            check("启动不阻塞主线程（<5s）", elapsed < 5, f"{elapsed:.2f}s")
            check("运行态状态与按钮",
                  gui.v_status.get() == "运行中" and gui.btn_stop._state == "normal",
                  gui.v_status.get())
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/hello.txt", timeout=3) as r:
                    ok = r.status == 200
            except Exception as e:  # noqa: BLE001
                ok = False
                print("   HTTP 取文件失败：", e)
            check("HTTP 能取到共享文件", ok, f"127.0.0.1:{port}")

            # 地址行自带动作：打开 / 复制 / 二维码，且不越出右边界
            al = gui.addr_list
            chips = list(al._pills[0]["chips"]) if al._pills else []
            order = [c["key"] for c in sorted(chips, key=lambda c: c["x0"])]
            check("地址行自带三个动作", order == ["open", "copy", "qr"], str(order))
            check("动作不越出列表右边界",
                  bool(chips) and max(c["x1"] for c in chips) <= al.winfo_width() - 1,
                  f'{max((c["x1"] for c in chips), default=0)} vs {al.winfo_width()}')
            if chips:
                row = al._pills[0]
                copy_chip = next(c for c in chips if c["key"] == "copy")
                al.event_generate("<Button-1>",
                                  x=int((copy_chip["x0"] + copy_chip["x1"]) / 2),
                                  y=int(row["y"] + 10))
                pump(gui, 0.2)
                try:
                    clip = gui.clipboard_get()
                except Exception:  # noqa: BLE001
                    clip = ""
                check("点「复制」只复制该行地址",
                      clip == f"http://127.0.0.1:{port}/", clip)

            gui._stop()
            pump(gui, 0.5)
            with socket.socket() as s:
                s.settimeout(0.4)
                released = s.connect_ex(("127.0.0.1", port)) != 0
            check("停止后端口释放", released, f"127.0.0.1:{port}")
            check("停止后按钮复位",
                  gui.btn_start._state == "normal" and gui.btn_stop._state == "disabled",
                  f"{gui.btn_start._state}/{gui.btn_stop._state}")
        else:
            print("[SKIP] bin/dufs.exe 不存在，跳过启动/停止检查（先跑 tools/fetch_dufs.py）")

        # 3) 多行状态 + 失败详情：卡片必须继续装得下（R-01 核心回归）
        gui.manager.states = [
            InstanceState(bind="192.168.1.10", label="以太网",
                          url="http://192.168.1.10:5000/", port=5000, status="运行中"),
            InstanceState(bind="127.0.0.1", label="仅本机",
                          url="http://127.0.0.1:5000/", port=5000,
                          status="失败", detail="端口 5000 已被占用"),
        ]
        gui.v_status.set("2 个中 1 个已启动 · 1 个失败")
        gui._render_status_rows()
        gui._update_detail_area(force_expand=True)
        pump(gui, 0.6)
        shot(gui, "03-failure-detail")
        body = gui.status_rows_host.master
        check("失败详情展开后卡片不欠高",
              panel.winfo_height() >= body.winfo_reqheight(),
              f"panel={panel.winfo_height()} req={body.winfo_reqheight()}")
        check("失败详情区可见", gui.detail_holder.winfo_ismapped() == 1,
              str(gui.detail_holder.winfo_ismapped()))
        tall = panel.winfo_height()

        gui.detail_expanded = False
        gui._render_detail_body()
        pump(gui, 0.5)
        check("收起详情后卡片随之缩回", panel.winfo_height() < tall,
              f"{tall} -> {panel.winfo_height()}")
        gui.manager.states = []
        gui._render_status_rows()
        gui._update_detail_area()
        pump(gui, 0.4)
        check("清空状态后卡片回到最小高度",
              panel.winfo_height() < tall, str(panel.winfo_height()))
        baseline = panel.winfo_height()

        # 3b) 地址很多：状态行封顶、详情可滚动、清空后能缩回基线
        gui.manager.states = [
            InstanceState(bind=f"10.0.0.{i}", label=f"网卡 {i}",
                          url=f"http://10.0.0.{i}:5000/", port=5000,
                          status="失败", detail="Error: Failed to bind 127.0.0.1:5000")
            for i in range(1, 11)
        ]
        gui.v_status.set("启动失败 · 10 个失败")
        gui._render_status_rows()
        gui._update_detail_area(force_expand=True)
        pump(gui, 0.7)
        shot(gui, "03b-many-failures")
        check("状态行封顶，不把日志挤没",
              gui._status_rows_count <= appmod.MAX_STATUS_ROWS
              and panel.winfo_height() >= body.winfo_reqheight(),
              f"rows={gui._status_rows_count} panel={panel.winfo_height()} "
              f"req={body.winfo_reqheight()}")
        check("失败详情按内容封顶并可滚动",
              int(gui.detail_text.cget("height")) == appmod.DETAIL_MAX_LINES
              and bool(gui.detail_vsb.winfo_ismapped()),
              f"height={gui.detail_text.cget('height')} vsb={gui.detail_vsb.winfo_ismapped()}")
        gui.manager.states = []
        gui._render_status_rows()
        gui._update_detail_area()
        pump(gui, 0.6)
        check("十条失败清空后回到基线高度",
              abs(panel.winfo_height() - baseline) <= 1,
              f"{panel.winfo_height()} vs {baseline}")

        # 4) 网卡弹窗：真实刷新到空态，「确定」必须置灰（R-03 回归）
        from ui import dialog as dialogs

        items = list(gui.bindlist.items)
        win = dialogs.build_bind_window(gui, items, ["127.0.0.1"],
                                        lister=lambda: [], refresh_on_open=True)
        w, h = win._binds_size
        win.geometry(f"{w}x{h}+200+120")   # 带尺寸：withdraw 状态下不映射就量不到宽高
        win.deiconify()
        win.update()
        pump(gui, 0.4)
        shot(win, "04-binds-empty")
        chosen = win.binds_list.selected()
        check("刷新到空态后无残留勾选", chosen == [], str(chosen))
        check("空态「确定」置灰", win.binds_ok_button._state == "disabled",
              win.binds_ok_button._state)
        win.destroy()
        pump(gui, 0.2)

        # 5) 日志：上限、上翻不被拽回
        gui._clear_log()
        gui.log_text.yview_moveto(1.0)
        for i in range(2300):
            gui._log(f"smoke {i}")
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
        shot(gui, "05-log")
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
