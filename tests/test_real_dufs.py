"""真实 dufs 端到端冒烟：仅在仓库/环境能找到 dufs 时执行，否则跳过。

CI 会先拉取固定版本 dufs 再跑全量测试；本机没有二进制时测试自动跳过，
继续由 tools/gui_smoke.py 承担手动真实链路验证。
"""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import dufsbin  # noqa: E402
from core.events import EventBus  # noqa: E402
from core.netutil import find_free_port, port_in_use  # noqa: E402
from core.server import DufsProcess  # noqa: E402

BINARY = dufsbin.find_dufs()


@unittest.skipIf(BINARY is None, "未找到 dufs 二进制，跳过真实链路测试")
class RealDufsSmokeTest(unittest.TestCase):
    def test_start_http_get_stop_and_release_port(self):
        with tempfile.TemporaryDirectory() as td:
            share = Path(td)
            (share / "hello.txt").write_text("dufs-e2e-ok", encoding="utf-8")
            port = find_free_port(5700, "127.0.0.1")
            bus = EventBus()
            proc = DufsProcess(bus, tag="127.0.0.1")
            try:
                proc.start(BINARY, [str(share), "-b", "127.0.0.1",
                                    "-p", str(port)])
                ready = proc.wait_ready(port, "127.0.0.1", timeout=8.0)
                self.assertTrue(ready, "真实 dufs 未在 8s 内就绪")
                url = f"http://127.0.0.1:{port}/hello.txt"
                with urllib.request.urlopen(url, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.read().decode("utf-8"), "dufs-e2e-ok")
            finally:
                proc.stop(timeout=3.0)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and \
                    port_in_use(port, "127.0.0.1"):
                time.sleep(0.05)
            self.assertFalse(port_in_use(port, "127.0.0.1"),
                             "dufs 停止后端口仍被占用")


if __name__ == "__main__":
    unittest.main()
