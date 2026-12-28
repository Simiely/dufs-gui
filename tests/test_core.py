"""核心逻辑单测（不依赖 tkinter / dufs 二进制）。

运行：python -m unittest discover -s tests
"""

from __future__ import annotations

import os
import socket
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys_path = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(sys_path))

REPO = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(REPO))

UI_SOURCES = [REPO / "app.py"]


def ui_source() -> str:
    """界面源码，用于源码级回归断言。"""
    return "\n".join(p.read_text(encoding="utf-8") for p in UI_SOURCES)


def png_pixels(data: bytes):
    """解析本项目自写的 PNG（全部 filter=0），返回 (w, h, 每行 RGBA 字节)。"""
    w = h = 0
    idat = b""
    pos = 8
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif tag == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = w * 4
    rows = []
    for y in range(h):
        assert raw[y * (stride + 1)] == 0, "只支持 filter=0"
        rows.append(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
    return w, h, rows


import core as core_pkg  # noqa: E402
from core import crashlog, dufsbin, server, webtweak  # noqa: E402
from core.events import EventBus  # noqa: E402
from core.dufsbin import verify_assets_dir, webui_dir  # noqa: E402
from core.config import (CONFIG_VERSION, AppConfig, ServerConfig,
                         is_loopback_bind, load_config, normalize_prefix,
                         save_config)
from core.netutil import find_free_port, port_in_use  # noqa: E402
from core.launch import build_launch_plan  # noqa: E402


class PrefixTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_prefix("files"), "/files")
        self.assertEqual(normalize_prefix("/files/"), "/files")
        self.assertEqual(normalize_prefix(""), "")
        self.assertEqual(normalize_prefix("  a/b "), "/a/b")


class UiRegressionTest(unittest.TestCase):
    """源码级回归：防止已修的显示 bug 再回来。"""

    def test_no_hardcoded_wraplength(self):
        """写死 wraplength 会让等效命令换行错乱（曾被截成 `--e`）。"""
        src = ui_source()
        self.assertNotIn("wraplength=760", src)
        self.assertNotIn("wraplength=", src.replace("wraplength=max", ""),
                         "命令预览标签不得写死 wraplength")

    def test_plain_ui_has_no_theme_dependency(self):
        """界面使用经典 tk 平面深色：不再依赖已删除的自绘圆角/PNG 主题模块。"""
        src = ui_source()
        for name in ("core.theme", "ui.roundrect", "ui.dialog", "core.raster"):
            self.assertNotIn(name, src)
        self.assertIn("from core.service import", src)


class BatEncodingTest(unittest.TestCase):
    """.bat 必须纯 ASCII：Windows 中文 cmd 按 GBK 读，UTF-8 中文会被当命令执行。

    这条不是理论风险——它真实发生过两次，其中一次就是我在修 bug 时
    顺手写了中文 rem 注释又踩了一遍。必须有测试拦着。
    """

    def test_all_bat_are_ascii(self):
        bats = list(REPO.glob("*.bat"))
        self.assertTrue(bats, "没找到任何 bat 文件")
        for f in bats:
            data = f.read_bytes()
            bad = [b for b in data if b >= 128]
            self.assertFalse(bad, f"{f.name} 含 {len(bad)} 个非 ASCII 字节")


class VersionTest(unittest.TestCase):
    """版本号必须单一真源，且被 CHANGELOG 记录。"""

    def test_version_is_semver(self):
        self.assertRegex(core_pkg.APP_VERSION, r"^\d+\.\d+\.\d+$",
                         "版本号应为 主.次.修订 形式")

    def test_changelog_has_current_version(self):
        txt = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"[{core_pkg.APP_VERSION}]", txt,
                      f"CHANGELOG 缺少 {core_pkg.APP_VERSION} 的版本节")

    def test_app_uses_shared_version(self):
        """app.py 不得自己写死版本号，必须引用 core.APP_VERSION。"""
        src = (REPO / "app.py").read_text(encoding="utf-8")
        self.assertIn("from core import APP_VERSION", src)
        self.assertNotIn('APP_VERSION = "', src,
                        "app.py 里仍有字面量版本号，应改为引用 core")

    def test_spec_reads_version_from_core(self):
        spec = (REPO / "DufsGui.spec").read_text(encoding="utf-8")
        self.assertIn("_read_version", spec, "spec 应从 core 读版本号")
        self.assertIn("VS_VERSION", spec, "spec 应写入 Windows 版本资源")

    def test_docs_mention_current_version(self):
        """README「版本」一节必须跟着 APP_VERSION 走；程序名固定 DufsGui.exe 不带版本。

        当前版本号只在 README 版本一节出现；窗口标题栏显示版本，程序名不拼版本。
        """
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"v{core_pkg.APP_VERSION}", readme,
                      f"README 版本一节缺少当前版本 v{core_pkg.APP_VERSION}")
        self.assertIn("DufsGui.exe", readme,
                      "README 的产物名应为不带版本的 DufsGui.exe")
        self.assertNotIn("DufsGui-v<版本>", readme,
                         "程序名不应再带版本占位")


class ConfigTest(unittest.TestCase):
    def test_args_and_roundtrip(self):
        cfg = ServerConfig(share_path="D:/share", port=8080, path_prefix="files",
                           allow_delete=True, allow_upload=True)
        args = cfg.to_args()
        self.assertIn("--path-prefix", args)
        self.assertIn("/files", args)
        self.assertIn("--allow-delete", args)
        self.assertTrue(args[0].endswith("share"))

        back = ServerConfig.from_dict(cfg.to_dict())
        self.assertEqual(back.to_args(), args)

    def test_removed_render_and_log_fields_are_ignored(self):
        cfg = ServerConfig.from_dict({
            "share_path": "D:/share", "hidden": ".git",
            "render_mode": "单页应用 SPA", "save_log": True,
            "log_path": "D:/access.log"})
        for name in ("hidden", "render_mode", "save_log", "log_path"):
            self.assertFalse(hasattr(cfg, name))
            self.assertNotIn(name, cfg.to_dict())
        args = cfg.to_args()
        self.assertNotIn("--hidden", args)
        self.assertNotIn("--render-index", args)
        self.assertNotIn("--log-file", args)

    def test_readonly_by_default(self):
        cfg = ServerConfig(share_path="/tmp", allow_upload=False, allow_search=False,
                           allow_archive=False)
        args = cfg.to_args()
        self.assertNotIn("--allow-delete", args)
        self.assertNotIn("--allow-upload", args)
        self.assertNotIn("--allow-search", args)

    def test_validate(self):
        self.assertTrue(ServerConfig().validate())
        cfg = ServerConfig(share_path="/tmp", tls_cert="/nope.crt")
        self.assertTrue(any("私钥" in e or "证书" in e for e in cfg.validate()))
        cfg2 = ServerConfig(share_path="/tmp", port=70000)
        self.assertTrue(any("端口" in e for e in cfg2.validate()))

    def test_url_and_command(self):
        cfg = ServerConfig(share_path="/tmp", bind="192.168.1.9", port=5000,
                           path_prefix="files")
        self.assertEqual(cfg.url(), "http://192.168.1.9:5000/files/")
        self.assertIn("--path-prefix", cfg.command_line())

    def test_ipv6_url_is_bracketed(self):
        """IPv6 字面量在 URL 里必须带方括号，否则生成非法地址。"""
        cfg = ServerConfig(share_path="/tmp", bind="::1", port=5000)
        self.assertEqual(cfg.url(), "http://[::1]:5000/")
        cfg.bind = "[::1]"
        self.assertEqual(cfg.url(), "http://[::1]:5000/")

    def test_health_url_uses_loopback_and_prefix(self):
        cfg = ServerConfig(share_path="/tmp", bind="0.0.0.0", port=5000,
                           path_prefix="files")
        self.assertEqual(cfg.health_url(),
                         "http://127.0.0.1:5000/files/__dufs__/health")
        cfg.bind = "::"
        self.assertEqual(cfg.health_url(),
                         "http://[::1]:5000/files/__dufs__/health")
        cfg.bind = "::1"
        cfg.path_prefix = ""
        self.assertEqual(cfg.health_url(),
                         "http://[::1]:5000/__dufs__/health")

    def test_persist(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = AppConfig(current_config={"port": 1})
            save_config(cfg, p)
            back = load_config(p)
            self.assertEqual(back.current_config["port"], 1)
            self.assertNotIn("recent_paths", p.read_text(encoding="utf-8"))
            self.assertNotIn("profiles", p.read_text(encoding="utf-8"))

    def test_legacy_profiles_removed_and_selected_profile_salvaged(self):
        cfg = AppConfig.from_dict({
            "profiles": {"工作": {"port": 6001}},
            "current": "工作",
            "current_config": {},
        })
        self.assertFalse(hasattr(cfg, "profiles"))
        self.assertFalse(hasattr(cfg, "current"))
        self.assertEqual(cfg.current_config["port"], 6001)
        self.assertIn("配置方案", cfg.notice)
        self.assertNotIn("profiles", cfg.to_dict())
        self.assertNotIn("current", cfg.to_dict())
        raw = AppConfig.from_dict({
            "profiles": {"工作": {"port": 6001}},
            "current": "工作",
            "current_config": {"port": 7000},
        })
        self.assertEqual(raw.current_config["port"], 7000,
                         "已有 current_config 时优先保留当前配置")

    def test_web_title_validation(self):
        """网页标题做清洗与长度限制；空值表示使用 dufs 官方标题。"""
        self.assertEqual(webtweak.sanitize_title("   "), "")
        self.assertEqual(webtweak.sanitize_title("  实验室  "), "实验室")
        self.assertEqual(webtweak.sanitize_title("bad\x00title"), "badtitle")
        ok, msg = webtweak.check_title("x" * (webtweak.MAX_TITLE_LEN + 1))
        self.assertFalse(ok)
        self.assertIn(str(webtweak.MAX_TITLE_LEN), msg)
        self.assertTrue(webtweak.check_title("x" * webtweak.MAX_TITLE_LEN)[0])

    def test_web_title_roundtrip_keeps_schema(self):
        """新增的网页外观字段是可选字段，不需要升 schema。"""
        cfg = ServerConfig(share_path="/tmp", web_title="实验室共享")
        back = ServerConfig.from_dict(cfg.to_dict())
        self.assertEqual(back.web_title, "实验室共享")
        self.assertEqual(CONFIG_VERSION, 2, "新增可选字段不应升 schema")

    def test_old_config_without_web_fields(self):
        cfg = ServerConfig.from_dict({"share_path": "/tmp"})
        self.assertEqual(cfg.web_title, "")
        self.assertEqual(cfg.favicon_path, "")

    def test_invalid_web_title_rejected(self):
        cfg = ServerConfig(share_path="/tmp",
                           web_title="x" * (webtweak.MAX_TITLE_LEN + 1))
        self.assertTrue(any("网页标题" in e for e in cfg.validate()))

    def test_patch_index_js_only_when_official_layout(self):
        """官方 3 条标题语句齐全才改写；自定义标题优先、空值回落官方标题。"""
        js = "\n".join(webtweak._OFFICIAL_TITLES.values())
        patched, _msg = webtweak.patch_index_js(js, "实验室共享")
        self.assertIsNotNone(patched)
        self.assertIn('const __DUFS_GUI_TITLE = "实验室共享";', patched)
        self.assertIn("document.title = __DUFS_GUI_TITLE || `Index of", patched)
        self.assertEqual(patched.count("document.title = __DUFS_GUI_TITLE ?"),
                         2)
        self.assertIn("· 编辑", patched)
        self.assertIn("· 预览", patched)
        bad, msg = webtweak.patch_index_js("nothing here - Dufs`", "t")
        self.assertIsNone(bad)
        self.assertIn("结构已变化", msg)

    def test_index_download_label_only_when_anchor_unique(self):
        """顶栏下载文案补丁：锚点不唯一时跳过，避免误改文件页文案。"""
        bad, msg = webtweak.patch_index_download_label("const x = 1;")
        self.assertIsNone(bad)
        self.assertIn("跳过", msg)
        patched, _msg = webtweak.patch_index_download_label(
            webtweak._INDEX_DOWNLOAD_LABEL_ANCHOR)
        self.assertIsNotNone(patched)
        self.assertIn('$dlText.textContent = "下载目录";', patched)
        self.assertIn('$download.setAttribute("aria-label", "下载目录");', patched)

    def test_overlay_writes_copy_not_source(self):
        """覆盖只写到目标副本；皮肤源目录（fetch 产物）必须保持原样。"""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "skin"
            src.mkdir()
            (src / "index.html").write_text("<html>__ASSETS_PREFIX__</html>",
                                            encoding="utf-8")
            js = "\n".join(webtweak._OFFICIAL_TITLES.values())
            (src / "index.js").write_text(js, encoding="utf-8")
            original_icon = b"\x00\x00\x01\x00" + b"\x01" * 10
            (src / "favicon.ico").write_bytes(original_icon)
            icon = Path(td) / "my.ico"
            icon.write_bytes(b"\x00\x00\x01\x00" + b"\x02" * 10)
            dest = Path(td) / "out"
            res = webtweak.prepare_overlay(str(src), "实验室共享", str(icon),
                                           dest_dir=dest)
            self.assertTrue(res.applied)
            self.assertIn("__DUFS_GUI_TITLE",
                          (dest / "index.js").read_text(encoding="utf-8"))
            self.assertEqual((dest / "favicon.ico").read_bytes(), icon.read_bytes())
            self.assertNotIn("__DUFS_GUI_TITLE",
                             (src / "index.js").read_text(encoding="utf-8"))
            self.assertEqual((src / "favicon.ico").read_bytes(), original_icon)

    def test_overlay_without_settings_still_copies(self):
        """没有自定义标题/图标时也要生成副本（汉化与去彩条依赖副本注入）。"""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "skin"
            src.mkdir()
            (src / "index.html").write_text("<html></html>", encoding="utf-8")
            dest = Path(td) / "out"
            res = webtweak.prepare_overlay(str(src), "", "", dest_dir=dest)
            self.assertEqual(res.assets_dir, str(dest))
            self.assertTrue(dest.is_dir())
            self.assertFalse(res.applied)   # 无可替换锚点，但副本仍然生成

    def test_localize_real_skin_and_remove_top_bar(self):
        """仓库官方皮肤：文案全量汉化、顶部彩条覆盖，且源目录不被改写。"""
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out"
            res = webtweak.prepare_overlay(str(root / "assets"), "实验室共享",
                                           "", dest_dir=dest)
            self.assertTrue(res.applied)
            js = (dest / "index.js").read_text(encoding="utf-8")
            html = (dest / "index.html").read_text(encoding="utf-8")
            css = (dest / "index.css").read_text(encoding="utf-8")
            self.assertIn('const __DUFS_GUI_TITLE = "实验室共享";', js)
            self.assertIn("`目录 ${DATA.href} · Dufs`", js)
            self.assertIn("`确定删除「${name}」吗？删除后无法恢复。`", js)
            self.assertIn('text: "修改时间",', js)
            self.assertNotIn('<th class="cell-actions">Actions</th>', js)
            self.assertNotIn('title="Download file"', js)
            # 移动/重命名拆成两个按钮，操作按钮带文字与 aria-label
            self.assertNotIn('title="移动 / 重命名"', js)
            self.assertIn('id="renameBtn${index}"', js)
            self.assertIn("async function renamePath", js)
            self.assertIn('aria-label="重命名"', js)
            self.assertIn('class="act-text">下载', js)
            self.assertEqual(js.count('class="act-text"'), 7)
            # 顶栏按钮：桌面态文字 + 窄屏只留图标的样式
            for cls, label in [
                ("download", "下载文件"), ("upload-file", "上传"),
                ("move-file", "移动"), ("delete-file", "删除"),
                ("new-folder", "新建文件夹"), ("new-file", "新建文件"),
            ]:
                self.assertIn(f'class="control {cls} hidden has-text"', html)
                self.assertIn(f'aria-label="{label}"', html)
                self.assertIn(f'<span class="act-text">{label}</span>', html)
            for cls, label in [("login-btn", "登录"), ("save-btn", "保存")]:
                self.assertIn(f'class="{cls} hidden has-text"', html)
                self.assertIn(f'aria-label="{label}"', html)
                self.assertIn(f'<span class="act-text">{label}</span>', html)
            self.assertEqual(html.count('aria-label="下载文件"'), 1)
            self.assertEqual(html.count('aria-label="下载"'), 0)
            # 索引页顶栏下载实际打包目录 → 文案/aria 改为「下载目录」，href 逻辑不变
            self.assertIn('$download.title = "下载目录";', js)
            self.assertIn('$dlText.textContent = "下载目录";', js)
            self.assertIn('$download.setAttribute("aria-label", "下载目录");', js)
            self.assertIn('$download.href = baseUrl() + "?zip";', js)
            self.assertIn(".toolbox .control.has-text,", css)
            self.assertIn(".toolbox-right .has-text", css)
            self.assertIn(".toolbox .control.has-text .act-text,", css)
            self.assertIn("  .toolbox-right .has-text { width: 30px; padding: 0; gap: 0; }", css)
            # 上传完成汇总：不再打勾，全部结束后统一弹窗
            self.assertIn("window.__dgShowUploadResult", js)
            self.assertIn("__dgUploadDone(this.name)", js)
            self.assertIn("__dgUploadFail(this.name, reason)", js)
            self.assertIn('this.$status.textContent = "完成";', js)
            self.assertNotIn('this.$status.textContent = "✓";', js)
            self.assertIn(".dg-count", css)
            # 成功窗加「确认」主按钮；Esc/Enter 同样立即刷新
            self.assertIn('refreshBtn.textContent = "确认";', js)
            self.assertIn("panel.insertBefore(countdown, actions);", js)
            self.assertIn("finish(!failed.length);", js)
            self.assertIn('okBtn.textContent = "知道了";', js)
            self.assertNotIn('okBtn.textContent = "确认";', js)
            self.assertIn("display: inline-flex;", css)
            # 站点图标改为内联 SVG（与 assets/app.svg 同一份图形），不再引用 favicon.ico
            self.assertIn("data:image/svg+xml", html)
            self.assertIn('type="image/svg+xml"', html)
            self.assertNotIn("favicon.ico", html)
            from urllib.parse import quote
            svg = (root / "assets" / "app.svg").read_text(encoding="utf-8").strip()
            self.assertIn("data:image/svg+xml," + quote(svg, safe=""), html)
            # 原生 confirm/prompt/alert 全部换成自绘 Promise 弹窗
            self.assertIn("window.askConfirm = function", js)
            self.assertIn("window.askPrompt = function", js)
            self.assertIn("window.toastAlert = function", js)
            self.assertEqual(js.count("alert("), 0)
            self.assertEqual(js.count("prompt("), 0)
            self.assertEqual(js.count("confirm("), 0)
            self.assertIn('$newFolder.addEventListener("click", async () => {', js)
            self.assertIn("const okDelete = await askConfirm({", js)
            self.assertIn(".dg-mask", css)
            self.assertIn(".dg-modal", css)
            self.assertIn(".dg-input", css)
            self.assertIn("background: rgba(0, 0, 0, .55);", css)
            self.assertIn('lang="zh-CN"', html)
            self.assertIn('<th class="cell-name" colspan="2">上传任务</th>', html)
            self.assertNotIn('title="Delete"', html)
            # dufs 对资源返回 immutable 缓存，引用必须带内容版本才会重新拉取
            self.assertRegex(html, r"__ASSETS_PREFIX__index\.css\?v=[0-9a-f]{10}")
            self.assertRegex(html, r"__ASSETS_PREFIX__index\.js\?v=[0-9a-f]{10}")
            self.assertIn("DufsGui 运行时覆盖", css)
            self.assertIn("display: none !important;", css)
            self.assertIn(".paths-table .cell-actions .action-btn", css)
            self.assertIn("border-radius: 8px;", css)
            source_js = (root / "assets" / "index.js").read_text(encoding="utf-8")
            self.assertIn('<th class="cell-actions">Actions</th>', source_js)
            self.assertNotIn("DufsGui 运行时覆盖",
                             (root / "assets" / "index.css").read_text(encoding="utf-8"))

    def test_localize_refuses_partial_translation(self):
        """官方结构变动时整文件跳过，不产出中英混杂页面。"""
        only_one = '<th class="cell-actions">Actions</th>'
        out, msg = webtweak.localize_index_js(only_one)
        self.assertIsNone(out)
        self.assertIn("结构已变化", msg)
        self.assertIn("未汉化", msg)

    def test_top_bar_override_is_idempotent(self):
        css = "body { margin: 0; }"
        once, _ = webtweak.patch_index_css(css)
        twice, msg = webtweak.patch_index_css(once)
        self.assertEqual(once, twice)
        self.assertIn("已存在", msg)


class AuthConfigTest(unittest.TestCase):
    """P0-2 访问口令：参数生成、脱敏、非回环默认拒绝。"""

    @classmethod
    def setUpClass(cls):
        # 断言"校验无错误"的用例必须给真实存在的共享目录。
        # 不能写死 "/tmp"：Windows 上它解析成 <当前盘>:\tmp，开发机恰好有这个目录
        # 所以本地全绿，CI 上没有，于是"目录不存在"混进错误列表把断言顶掉。
        cls._share_tmp = tempfile.TemporaryDirectory(prefix="dufsgui-share-")
        cls.share = cls._share_tmp.name

    @classmethod
    def tearDownClass(cls):
        cls._share_tmp.cleanup()

    def test_args_include_auth_and_command_line_redacts(self):
        cfg = ServerConfig(share_path="/tmp", auth_user="alice",
                           auth_pass="s3cret:with:colon")
        args = cfg.to_args()
        i = args.index("-a")
        # dufs 0.47 要求 user:pass@/path；裸 user:pass 会被拒绝启动
        self.assertEqual(args[i + 1], "alice:s3cret:with:colon@/:rw")
        line = cfg.command_line()
        self.assertIn("-a", line)
        self.assertIn("alice:***@/:rw", line)
        self.assertNotIn("s3cret", line, "命令预览不得泄露口令")

    def test_validate_rejects_at_slash_in_credentials(self):
        """口令里出现 "@/"" 会破坏 dufs 的 user:pass@/path 解析，必须拒绝。"""
        for user, pwd in (("alice@/x", "pw"), ("alice", "pw@/x")):
            cfg = ServerConfig(share_path="/tmp", auth_user=user, auth_pass=pwd)
            self.assertTrue(any("@/" in e for e in cfg.validate()), (user, pwd))

    def test_auth_roundtrip(self):
        cfg = ServerConfig(share_path="/tmp", auth_user="alice", auth_pass="pw")
        back = ServerConfig.from_dict(cfg.to_dict())
        self.assertEqual(back.to_args(), cfg.to_args())
        self.assertNotIn("pw", back.command_line())

    def test_validate_requires_both_parts(self):
        errs = ServerConfig(share_path="/tmp", auth_user="alice").validate()
        self.assertTrue(any("同时" in e for e in errs), errs)
        errs = ServerConfig(share_path="/tmp", auth_pass="pw").validate()
        self.assertTrue(any("同时" in e for e in errs), errs)

    def test_validate_rejects_colon_in_username(self):
        errs = ServerConfig(share_path="/tmp", auth_user="a:b",
                            auth_pass="pw").validate()
        self.assertTrue(any("冒号" in e for e in errs), errs)

    def test_validate_rejects_newline_in_credentials(self):
        cases = (("auth_user", "ali\nce", "pw"),
                 ("auth_pass", "alice", "p\nw"))
        for field, user, pwd in cases:
            cfg = ServerConfig(share_path="/tmp", auth_user=user, auth_pass=pwd)
            self.assertTrue(any("换行" in e for e in cfg.validate()), field)

    def test_non_loopback_without_auth_is_allowed(self):
        """匿名共享是允许的：不报错、不产生运行时提示，参数里也没有 -a。"""
        cfg = ServerConfig(share_path=self.share, bind="0.0.0.0")
        self.assertEqual(cfg.validate(), [])
        self.assertNotIn("-a", cfg.to_args())
        plan = build_launch_plan(cfg, diagnose_skin=False)
        self.assertEqual(plan.errors, ())
        self.assertEqual(plan.auth_log, "", "无口令时不得有任何提示输出")

    def test_non_loopback_with_auth_is_allowed(self):
        cfg = ServerConfig(share_path="/tmp", bind="0.0.0.0",
                           auth_user="alice", auth_pass="pw")
        self.assertFalse(any("回环" in e for e in cfg.validate()))

    def test_loopback_aliases_allow_no_auth(self):
        for bind in ("127.0.0.1", "localhost", "::1", "[::1]", "127.0.0.2"):
            with self.subTest(bind=bind):
                cfg = ServerConfig(share_path="/tmp", bind=bind)
                self.assertFalse(any("回环" in e for e in cfg.validate()), bind)

    def test_unknown_hostname_is_treated_as_non_loopback(self):
        """无法解析的主机名仍算非回环；但它不再阻塞匿名共享。"""
        self.assertFalse(is_loopback_bind("intranet-host"))
        cfg = ServerConfig(share_path=self.share, bind="intranet-host")
        self.assertEqual(cfg.validate(), [])
        self.assertEqual(cfg.check_host(), "intranet-host")

    def test_empty_bind_is_rejected(self):
        errs = ServerConfig(share_path="/tmp", bind="").validate()
        self.assertTrue(any("不能为空" in e for e in errs), errs)

    def test_redaction_survives_share_path_named_dash_a(self):
        """共享目录名恰好是 "-a" 时，也不能漏掉真正的口令。"""
        cfg = ServerConfig(share_path="-a", bind="127.0.0.1",
                           auth_user="alice", auth_pass="topsecret")
        line = cfg.command_line()
        self.assertNotIn("topsecret", line)
        self.assertIn("alice:***", line)


class PortTest(unittest.TestCase):
    def test_in_use_and_free(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            self.assertTrue(port_in_use(port))
            # 连续探测必须稳定：Windows 上 connect_ex 第二次会失效，
            # 导致 find_free_port() 又把同一个端口推荐回来。
            self.assertTrue(port_in_use(port), "连续探测结果应稳定")
            self.assertNotEqual(find_free_port(port), port)
        finally:
            srv.close()

    def test_ipv6_in_use_and_free(self):
        try:
            srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            srv.bind(("::1", 0))
            srv.listen(1)
        except OSError:
            self.skipTest("本机不支持 IPv6")
        port = srv.getsockname()[1]
        try:
            self.assertTrue(port_in_use(port, "::1"))
            self.assertTrue(port_in_use(port, "[::1]"), "应兼容方括号写法")
            self.assertNotEqual(find_free_port(port, "::1"), port)
        finally:
            srv.close()


class TclTkReportTest(unittest.TestCase):
    """selftest 的 Tcl/Tk 目录判断：兼容 PyInstaller 新/旧布局与源码运行。"""

    def _frozen_report(self, root: Path) -> str:
        with mock.patch.object(sys, "_MEIPASS", str(root), create=True), \
                mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.dict(os.environ, {"TCL_LIBRARY": "", "TK_LIBRARY": ""}):
            return crashlog.tcl_tk_report()

    def test_pyinstaller6_layout_is_reported_present(self):
        """PyInstaller 6.x 使用 _tcl_data / _tk_data，旧逻辑会误报缺失。"""
        with tempfile.TemporaryDirectory() as td:
            tcl = Path(td) / "_tcl_data"
            tk = Path(td) / "_tk_data"
            tcl.mkdir()
            tk.mkdir()
            (tcl / "init.tcl").write_text("# fake", encoding="utf-8")
            (tk / "tk.tcl").write_text("# fake", encoding="utf-8")

            report = self._frozen_report(Path(td))
            self.assertIn("tcl/tk 模式  : 打包运行", report)
            self.assertIn("tcl        : 存在", report)
            self.assertIn("tk         : 存在", report)
            self.assertNotIn("缺失", report)

    def test_legacy_layout_is_reported_present(self):
        """旧版本可能用 _MEIPASS/tcl、_MEIPASS/tk，也要能识别。"""
        with tempfile.TemporaryDirectory() as td:
            tcl = Path(td) / "tcl"
            tk = Path(td) / "tk"
            tcl.mkdir()
            tk.mkdir()
            (tcl / "init.tcl").write_text("# fake", encoding="utf-8")
            (tk / "tk.tcl").write_text("# fake", encoding="utf-8")

            report = self._frozen_report(Path(td))
            self.assertIn("tcl        : 存在", report)
            self.assertIn("tk         : 存在", report)

    def test_missing_marker_is_still_reported(self):
        """目录存在但缺 init.tcl / tk.tcl 时仍必须报缺失，不能一律显示 OK。"""
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "_tcl_data").mkdir()
            (Path(td) / "_tk_data").mkdir()

            report = self._frozen_report(Path(td))
            self.assertEqual(report.count("缺失"), 2, report)

    def test_source_mode_does_not_claim_frozen(self):
        """源码运行没有 _MEIPASS，不能按打包目录结构判断。"""
        with mock.patch.object(sys, "frozen", False, create=True), \
                mock.patch.dict(os.environ, {"TCL_LIBRARY": "", "TK_LIBRARY": ""}):
            report = crashlog.tcl_tk_report()
        self.assertIn("源码运行", report)
        self.assertNotIn("打包运行", report)

    def test_selftest_problems_fail_when_tcl_tk_missing(self):
        """冻结包缺 _tcl_data/_tk_data 时必须返回问题，不能放行残包。"""
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "_tcl_data").mkdir()
            (Path(td) / "_tk_data").mkdir()
            with mock.patch.object(sys, "_MEIPASS", td, create=True), \
                    mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.dict(os.environ, {"TCL_LIBRARY": "", "TK_LIBRARY": ""}):
                problems = crashlog.selftest_problems()
        self.assertTrue(any(p.startswith("tcl") for p in problems), problems)
        self.assertTrue(any(p.startswith("tk") for p in problems), problems)

    def test_selftest_problems_pass_when_data_present_and_source(self):
        with tempfile.TemporaryDirectory() as td:
            tcl = Path(td) / "_tcl_data"
            tk = Path(td) / "_tk_data"
            tcl.mkdir()
            tk.mkdir()
            (tcl / "init.tcl").write_text("# fake", encoding="utf-8")
            (tk / "tk.tcl").write_text("# fake", encoding="utf-8")
            with mock.patch.object(sys, "_MEIPASS", td, create=True), \
                    mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.dict(os.environ, {"TCL_LIBRARY": "", "TK_LIBRARY": ""}):
                self.assertEqual(crashlog.selftest_problems(), [])
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(crashlog.selftest_problems(), [])


class CrashLogRotationTest(unittest.TestCase):
    """W-06：crash.log 不能无限增长——超限轮转成 crash.log.1，只留一份。"""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patcher = mock.patch.dict(os.environ, {"DUFS_GUI_HOME": home.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.home = Path(home.name)
        self.log = self.home / "crash.log"
        self.backup = self.home / "crash.log.1"

    def test_small_log_is_appended_without_rotation(self):
        crashlog.write_report("第一条", "boom-1")
        crashlog.write_report("第二条", "boom-2")
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("boom-1", text)
        self.assertIn("boom-2", text)
        self.assertFalse(self.backup.exists(), "未超限不该轮转")

    def test_oversized_log_rotates_to_backup(self):
        # 先用旧内容把文件撑到上限之上，再写一条：旧内容应整体挪进 .1
        self.log.write_text("OLD" * (crashlog.MAX_BYTES // 3 + 10), encoding="utf-8")
        crashlog.write_report("新一条", "boom-new")
        self.assertTrue(self.backup.exists(), "超限应轮转出 crash.log.1")
        self.assertIn("OLD", self.backup.read_text(encoding="utf-8"))
        current = self.log.read_text(encoding="utf-8")
        self.assertIn("boom-new", current)
        self.assertNotIn("OLD", current, "轮转后当前日志只留新记录")

    def test_rotation_keeps_only_one_backup(self):
        self.log.write_text("x" * crashlog.MAX_BYTES, encoding="utf-8")
        crashlog.write_report("第一轮", "first")
        self.log.write_text("y" * crashlog.MAX_BYTES, encoding="utf-8")
        crashlog.write_report("第二轮", "second")
        names = sorted(p.name for p in self.home.iterdir() if p.is_file())
        self.assertEqual(names, ["crash.log", "crash.log.1"],
                         "多次轮转不应堆积 crash.log.2/3")


class Utf8StdioTest(unittest.TestCase):
    """自检输出必须在任何代码页下都不炸：CI runner 的 stdout 是 cp1252。"""

    def test_reconfigures_both_streams_to_utf8(self):
        calls = []

        class Fake:
            def reconfigure(self, **kw):
                calls.append(kw)

        with mock.patch.object(sys, "stdout", Fake()), \
                mock.patch.object(sys, "stderr", Fake()):
            crashlog.ensure_utf8_stdio()
        self.assertEqual(len(calls), 2, "stdout 与 stderr 都要处理")
        self.assertEqual(calls[0]["encoding"], "utf-8")
        self.assertEqual(calls[0]["errors"], "replace", "宁可降级字符也不能抛异常")

    def test_streams_without_reconfigure_are_ignored(self):
        """被替换成 StringIO/None 时不能抛（打包环境里见过各种流）。"""
        class NoReconfigure:
            pass

        with mock.patch.object(sys, "stdout", NoReconfigure()), \
                mock.patch.object(sys, "stderr", None):
            crashlog.ensure_utf8_stdio()      # 不应抛异常

    def test_chinese_survives_cp1252_after_reconfigure(self):
        """复现 CI 的崩溃：cp1252 下 print 中文会 UnicodeEncodeError。"""
        import io

        buf = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        with self.assertRaises(UnicodeEncodeError):
            buf.write("验证结果")
        # 换成 utf-8 + replace 后同样内容不再抛
        buf = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="replace")
        buf.write("验证结果")
        buf.flush()


class DufsBinTest(unittest.TestCase):
    """验证内置 dufs 的查找与释放逻辑（onefile 打包后的核心机制）。"""

    def test_ensure_lands_in_appdata_executable(self):
        """无论 dufs 来自内置还是手工安装，ensure_dufs 都落到数据目录且可执行。"""
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as src:
            fake = Path(src) / ("dufs.exe" if os.name == "nt" else "dufs")
            fake.write_bytes(b"#!/bin/sh\nexit 0\n")
            fake.chmod(0o755)
            old = os.environ.get("DUFS_GUI_HOME")
            os.environ["DUFS_GUI_HOME"] = home
            try:
                installed = dufsbin.install_custom(fake)
                self.assertEqual(installed, Path(home) / "bin" /
                                 ("dufs.exe" if os.name == "nt" else "dufs"))
                self.assertTrue(dufsbin.is_executable(installed))

                ensured = dufsbin.ensure_dufs()
                self.assertEqual(ensured, installed)
                self.assertTrue(dufsbin.is_executable(ensured))
            finally:
                if old is None:
                    os.environ.pop("DUFS_GUI_HOME", None)
                else:
                    os.environ["DUFS_GUI_HOME"] = old

    def test_builtin_takes_precedence(self):
        """内置 dufs 优先于已落盘副本，这样升级 GUI 能覆盖旧版本。

        不依赖仓库里是否真有 bin/dufs.exe：用临时目录模拟内置资源，
        这样 Windows / Linux 都能稳定跑，也允许把伪造的 bin/dufs 移出 Git。
        """
        with tempfile.TemporaryDirectory() as home, \
                tempfile.TemporaryDirectory() as res:
            builtin = Path(res) / "bin" / dufsbin.BINARY_NAME
            builtin.parent.mkdir(parents=True, exist_ok=True)
            builtin.write_bytes(b"builtin")
            builtin.chmod(0o755)

            stale = Path(home) / "bin" / dufsbin.BINARY_NAME
            stale.parent.mkdir(parents=True, exist_ok=True)
            stale.write_bytes(b"stale")
            stale.chmod(0o755)

            old_home = os.environ.get("DUFS_GUI_HOME")
            old_bin = os.environ.get("DUFS_BIN")
            os.environ["DUFS_GUI_HOME"] = home
            os.environ.pop("DUFS_BIN", None)
            try:
                with mock.patch.object(dufsbin, "resource_dir", return_value=Path(res)):
                    found = dufsbin.find_dufs()
                self.assertEqual(found, builtin, "应优先返回临时目录里的内置 dufs")
            finally:
                if old_home is None:
                    os.environ.pop("DUFS_GUI_HOME", None)
                else:
                    os.environ["DUFS_GUI_HOME"] = old_home
                if old_bin is None:
                    os.environ.pop("DUFS_BIN", None)
                else:
                    os.environ["DUFS_BIN"] = old_bin

    def test_embedded_fallback(self):
        """无内置二进制时，从 base64 内嵌数据释放（tools/embed_dufs.py 的产物）。"""
        with tempfile.TemporaryDirectory() as home:
            import base64
            payload = base64.b64encode(b"\x7fELF-fake").decode()
            mod = sys_path / "core" / "dufs_embedded.py"
            created = not mod.exists()
            if created:
                mod.write_text(f'NAME = "dufs"\nSIZE = 9\nDATA = ("{payload}",)\n',
                               encoding="utf-8")
            try:
                old = os.environ.get("DUFS_GUI_HOME")
                os.environ["DUFS_GUI_HOME"] = home
                try:
                    out = dufsbin._extract_embedded()
                    self.assertIsNotNone(out)
                    self.assertTrue(out.exists())
                    self.assertEqual(out.read_bytes(), b"\x7fELF-fake")
                finally:
                    if old is None:
                        os.environ.pop("DUFS_GUI_HOME", None)
                    else:
                        os.environ["DUFS_GUI_HOME"] = old
            finally:
                if created:
                    mod.unlink(missing_ok=True)


class AssetsDirTest(unittest.TestCase):
    """--assets 目录必须含 index.html，否则 dufs 启动即 bail。

    源码依据（dufs src/args.rs）：
        fn sanitize_assets_path(path) -> Result {
            let path = Self::sanitize_path(path)?;
            if !path.join("index.html").exists() {
                bail!("Path {} doesn't contains index.html", path.display());
            }
            Ok(path)
        }
    """

    def test_missing_index_html_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.css").write_text("body{}", encoding="utf-8")
            ok, msg = dufsbin.validate_assets_dir(d)
            self.assertFalse(ok)
            self.assertIn("index.html", msg)

    def test_with_index_html_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.html").write_text("<html></html>", encoding="utf-8")
            ok, _ = dufsbin.validate_assets_dir(d)
            self.assertTrue(ok)

    def test_empty_is_ok(self):
        ok, msg = dufsbin.validate_assets_dir("")
        self.assertTrue(ok)
        self.assertEqual(msg, "")

    def test_nonexistent_rejected(self):
        ok, msg = dufsbin.validate_assets_dir("/no/such/dir/xyz")
        self.assertFalse(ok)
        self.assertIn("不存在", msg)

    def test_builtin_skin_has_index_html(self):
        """dufs 启动硬性要求 --assets 目录含 index.html。"""
        d = dufsbin.webui_dir()
        if d is None:
            self.skipTest("未找到内置皮肤目录")
        self.assertTrue((d / "index.html").is_file())

    def test_skin_is_official_structure(self):
        """皮肤必须是 dufs 官方 assets 的副本，不能自造前端。

        曾自造过一整套 index.html/index.js，等于猜测 dufs 的内部契约
        （数据节点写法、IndexData 字段、DOM class、权限判定），
        结果是上传 / 下载 / 预览全部失效，且 dufs 端不报错、极难定位。

        官方方案（README "Customize UI"）：copy dufs's assets directory
        and modify it accordingly —— 完整搬运，只改 index.css 的变量。
        """
        html = (REPO / "assets" / "index.html").read_text(encoding="utf-8")
        # 官方用 <template id="index-data">，不是 div
        self.assertIn('<template id="index-data">', html)
        # 官方引用内置 JS/CSS/favicon
        self.assertIn("__ASSETS_PREFIX__index.js", html)
        self.assertIn("__ASSETS_PREFIX__index.css", html)
        # 占位符唯一
        self.assertEqual(html.count("__INDEX_DATA__"), 1)

    def test_skin_ships_official_js_and_css(self):
        """index.html 与 index.js 必须同版本随包提供。

        官方 assets 里 index.css / index.js / favicon.ico 缺失会回退内置版本，
        但 index.html 必须存在；若只提供自己版本的 HTML 而让 JS 回退内置，
        HTML 与 JS 版本可能不一致，DOM 对不上同样会功能失效。
        """
        a = REPO / "assets"
        for f in ("index.html", "index.css", "index.js", "favicon.ico",
                  "ASSETS_VERSION"):
            self.assertTrue((a / f).is_file(), f"缺少 {f}")
        css = (a / "index.css").read_text(encoding="utf-8")
        # 深色皮肤只覆盖官方变量，不改动结构
        self.assertIn("--bg-primary", css)
        self.assertIn("DufsGui 深色皮肤", css)
        # 必须有视觉改造，否则"加载了皮肤"和"官方默认界面"看起来毫无区别，
        # 用户会合理地认为皮肤没生效
        self.assertIn("DufsGui 视觉增强", css)

    def test_skin_visual_enhancement_is_real(self):
        """视觉增强要真的改变观感，不能只是换几个颜色变量。

        判据：存在卡片化表格、圆角、渐变顶条这类结构性样式，
        而不是仅有一组 :root 变量覆盖。
        """
        css = (REPO / "assets" / "index.css").read_text(encoding="utf-8")
        for feat in ["border-collapse: separate", "border-radius",
                     "linear-gradient", "backdrop-filter"]:
            self.assertIn(feat, css, f"视觉增强缺少 {feat}")

    def test_skin_keeps_official_js_untouched(self):
        """官方 index.js 必须原样保留 —— 交互逻辑全靠它，改坏就全功能失效。"""
        js = (REPO / "assets" / "index.js").read_text(encoding="utf-8")
        self.assertIn("document.getElementById('index-data')", js)
        self.assertIn('XMLHttpRequest', js)
        self.assertNotIn("DufsGui", js, "不应改动官方 JS")

    def test_args_omitted_when_no_index_html(self):
        """即使勾选了美化，目录不含 index.html 时也不能传 --assets。"""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.css").write_text("body{}", encoding="utf-8")
            cfg = ServerConfig(share_path="/tmp", custom_ui=True, assets_dir=d)
            self.assertNotIn("--assets", cfg.to_args())

    def test_args_present_when_valid(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.html").write_text("<html></html>", encoding="utf-8")
            cfg = ServerConfig(share_path="/tmp", custom_ui=True, assets_dir=d)
            self.assertIn("--assets", cfg.to_args())

    def test_default_is_on(self):
        """默认启用皮肤：index.html 自包含且必然存在，不会拖垮启动。"""
        self.assertTrue(ServerConfig().custom_ui)

    def test_packaged_skin_resolves_under_meipass(self):
        """打包后（frozen + _MEIPASS）皮肤必须能定位到。

        这是 v1.2.1 的关键回归：若 PyInstaller 把 assets 打成别的目录名
        （如 webui/），resource_dir()/'assets'/index.html 就找不到，
        --assets 静默失效，网页退回 dufs 默认样式。
        用 monkeypatch 模拟 PyInstaller 的 frozen 环境。
        """
        mei = Path(tempfile.mkdtemp(prefix="meipass_sim_"))
        try:
            assets = mei / "assets"
            assets.mkdir()
            (assets / "index.html").write_text("<html></html>", encoding="utf-8")

            saved_frozen = getattr(sys, "frozen", None)
            saved_meipass = getattr(sys, "_MEIPASS", None)
            sys.frozen = True
            sys._MEIPASS = str(mei)  # type: ignore[attr-defined]
            try:
                # 清掉模块级缓存，迫使 resource_dir() 重读 _MEIPASS
                for _m in ("core.dufsbin", "core.config"):
                    sys.modules.pop(_m, None)
                from core import dufsbin as db  # type: ignore[import-not-at-top]
                found = db.webui_dir()
                self.assertIsNotNone(found, "打包后未能定位内置皮肤目录")
                self.assertEqual(found, assets, "皮肤目录应为 _MEIPASS/assets")
                self.assertTrue((found / "index.html").is_file(),
                                "打包后 index.html 必须存在，否则 --assets 不生效")
            finally:
                if saved_frozen is None:
                    del sys.frozen
                else:
                    sys.frozen = saved_frozen
                if saved_meipass is None:
                    del sys._MEIPASS
                else:
                    sys._MEIPASS = saved_meipass
                sys.modules.pop("core.dufsbin", None)
                sys.modules.pop("core.config", None)
        finally:
            import shutil as _sh
            _sh.rmtree(mei, ignore_errors=True)


class ResourceDirTest(unittest.TestCase):
    """打包资源目录的定位。

    onefile 用 sys._MEIPASS；onedir 没有 _MEIPASS，资源在 exe 所在目录。
    原实现在 frozen 为真但无 _MEIPASS 时回退到**源码目录**，onedir 下必然找不到皮肤。
    """

    def _sim(self, frozen, meipass, exe_dir):
        saved = {k: getattr(sys, k, None) for k in ("frozen", "_MEIPASS")}
        saved_exe = sys.executable
        sys.modules.pop("core.dufsbin", None)
        try:
            if frozen:
                sys.frozen = True
            else:
                sys.__dict__.pop("frozen", None)
            if meipass is None:
                sys.__dict__.pop("_MEIPASS", None)
            else:
                sys._MEIPASS = meipass
            sys.executable = exe_dir
            from core import dufsbin as db
            return db.resource_dir()
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.__dict__.pop(k, None)
                else:
                    setattr(sys, k, v)
            sys.executable = saved_exe
            sys.modules.pop("core.dufsbin", None)

    def test_onedir_falls_back_to_exe_dir(self):
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "DufsGui.exe")
            Path(exe).write_text("x", encoding="utf-8")
            got = self._sim(True, None, exe)   # frozen 但无 _MEIPASS = onedir
            self.assertEqual(got, Path(d), f"onedir 应回退到 exe 目录，实际 {got}")

    def test_onefile_uses_meipass(self):
        with tempfile.TemporaryDirectory() as d:
            got = self._sim(True, d, os.path.join(d, "x.exe"))
            self.assertEqual(got, Path(d))

    def test_dev_uses_project_root(self):
        got = self._sim(False, None, "/nowhere/x")
        self.assertTrue((got / "core").is_dir(), f"开发模式应回退项目根，实际 {got}")


class AssetsVerifyTest(unittest.TestCase):
    """verify_assets_dir 必须把"缺 index.html"说清楚，不能静默。"""

    def test_ok(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.html").write_text("<html>", encoding="utf-8")
            ok, msg = verify_assets_dir(d)
            self.assertTrue(ok)
            self.assertIn("index.html", msg)

    def test_missing_html_is_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.css").write_text("a{}", encoding="utf-8")
            ok, msg = verify_assets_dir(d)
            self.assertFalse(ok)
            self.assertIn("index.html", msg)
            self.assertIn("index.css", msg)   # 把现有文件列出来便于排查

    def test_none(self):
        ok, msg = verify_assets_dir(None)
        self.assertFalse(ok)
        self.assertIn("未找到", msg)

    def test_builtin_passes(self):
        ok, msg = verify_assets_dir(webui_dir())
        self.assertTrue(ok, f"内置皮肤核验失败：{msg}")


class SkinConfigTest(unittest.TestCase):
    """皮肤开关的持久化行为。

    曾出现的真实 bug：启动失败时"自动降级"把 custom_ui=false 写进 config.json，
    之后即使代码修好、打包修好，启动时仍从配置读回 false，--assets 永远不加。
    一次失败 = 永久关闭。
    """

    def test_polluted_false_is_healed_on_load(self):
        """历史污染的 false 载入时被自愈为 True。

        v1.2.1 的"降级写盘"把 custom_ui=false 存进了 config.json，
        之后即使代码与打包都修好，每次启动仍读回 false、--assets 永远不加，
        表现就是"目录核验通过但皮肤不生效"。
        """
        cfg = ServerConfig.from_dict({"custom_ui": False})
        self.assertTrue(cfg.custom_ui, "历史污染应被自愈为 True")
        self.assertTrue(ServerConfig().custom_ui)

    def test_user_disabled_is_respected(self):
        """用户主动取消勾选（带 _user_set_custom_ui 标记）时不得被自愈覆盖。"""
        cfg = ServerConfig.from_dict(
            {"custom_ui": False, "_user_set_custom_ui": True})
        self.assertFalse(cfg.custom_ui, "用户主动关闭必须尊重")

    def test_disabling_writes_marker(self):
        """主动关闭时要写标记，否则下次启动会被自愈改回，用户的选择丢失。"""
        d = ServerConfig(custom_ui=False).to_dict()
        self.assertTrue(d.get("_user_set_custom_ui"))
        self.assertFalse(ServerConfig.from_dict(d).custom_ui)
        # 重新勾选后标记消失
        self.assertNotIn("_user_set_custom_ui",
                         ServerConfig(custom_ui=True).to_dict())

    def test_assets_arg_follows_custom_ui(self):
        """--assets 只在 custom_ui 为真时入参 —— 这是"核验通过却不生效"的关键分界。

        目录核验只说明"文件在不在"；真正决定生效与否的是参数有没有进命令行。
        """
        self.assertIn("--assets", ServerConfig(share_path=".", custom_ui=True).to_args())
        self.assertNotIn("--assets", ServerConfig(share_path=".", custom_ui=False).to_args())

    def test_downgrade_must_not_touch_form_value(self):
        """自动降级只能改本次启动的临时参数，不能改界面变量或写盘。

        多实例改造后降级逻辑在 core/instances.py；它只替换本次进程的参数，
        不碰界面变量，也不调用配置保存。
        """
        src = (REPO / "core" / "instances.py").read_text(encoding="utf-8")
        i = src.find("尝试不带网页皮肤重试")
        self.assertGreater(i, 0, "未找到自动降级代码段")
        seg = src[i:i + 1200]
        code = "\n".join(l for l in seg.splitlines()
                          if not l.strip().startswith("#"))
        self.assertNotIn("v_custom_ui", code,
                        "自动降级不得修改界面变量，否则会被末尾 _save() 持久化")
        self.assertNotIn("save_config", code, "自动降级段内不得写盘")
        self.assertNotIn("_save(", code, "自动降级段内不得调用 _save()")

    def test_webui_dir_only_looks_at_assets(self):
        """webui_dir 只认 assets/，不再有 webui/ 死分支。"""
        src = (REPO / "core" / "dufsbin.py").read_text(encoding="utf-8")
        # 只禁真实表达式，注释里提到 webui 没关系
        self.assertNotIn('resource_dir() / "webui"', src)
        self.assertIn('resource_dir() / "assets"', src)


class WaitReadyTest(unittest.TestCase):
    """启动探测：进程死了要立刻返回 False，不能白等超时。"""

    def test_exited_process_returns_false_fast(self):
        import time

        proc = server.DufsProcess(EventBus())

        class Dead:
            def poll(self):
                return 1      # 已退出

        proc.proc = Dead()
        t0 = time.time()
        self.assertFalse(proc.wait_ready(59999, "127.0.0.1", timeout=8))
        self.assertLess(time.time() - t0, 2, "进程已退出却仍在空等超时")

    def test_wait_ready_returns_none_on_cancel_promptly(self):
        import threading
        import time

        proc = server.DufsProcess(EventBus())

        class Live:
            def poll(self):
                return None

        proc.proc = Live()
        cancel = threading.Event()
        timer = threading.Timer(0.03, cancel.set)
        timer.start()
        t0 = time.monotonic()
        result = proc.wait_ready(59999, "127.0.0.1", timeout=8,
                                 cancel=cancel)
        elapsed = time.monotonic() - t0
        timer.cancel()
        self.assertIsNone(result, "取消应返回 None，而不是失败/就绪")
        self.assertLess(elapsed, 0.5, "取消等待应立即生效，不空等 8s")

    def test_recent_output_captured(self):
        proc = server.DufsProcess(EventBus())
        proc.recent.append("line1")
        proc.recent.append("line2")
        self.assertIn("line2", proc.recent_output())
        self.assertIn("line1", proc.recent_output())

    def test_health_probe_lines_not_forwarded(self):
        """健康检查每 2 秒一次，dufs 会打一行 INFO；不能刷进日志区。"""
        import io

        bus = EventBus()
        proc = server.DufsProcess(bus, prefix="[x] ", tag="127.0.0.1")
        proc._pump(io.StringIO(
            'INFO - 127.0.0.1 "HEAD /__dufs__/health" 200\n'
            'INFO - 127.0.0.1 "GET /" 200\n'))
        logs = []
        while True:
            line = bus.get_log_nowait()
            if line is None:
                break
            logs.append(line)
        self.assertTrue(any('GET /' in line for line in logs))
        self.assertFalse(any("health" in line for line in logs))
        self.assertFalse(any("health" in line for line in proc.recent))


class LocalIpsCacheTest(unittest.TestCase):
    def test_local_ips_cached_and_invalidated(self):
        from core import netutil
        from core.config import ServerConfig

        class FakeSock:
            def settimeout(self, _t):
                pass

            def connect(self, _addr):
                pass

            def getsockname(self):
                return ("10.1.2.3", 12345)

            def close(self):
                pass

        netutil.clear_local_ips_cache()
        self.addCleanup(netutil.clear_local_ips_cache)
        with mock.patch.object(netutil.socket, "socket",
                               return_value=FakeSock()) as sock_cls, \
                mock.patch.object(
                    netutil.socket, "getaddrinfo",
                    return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                                   ("10.1.2.4", 0))]) as gai:
            cfg = ServerConfig(bind="0.0.0.0", port=5000)
            urls = [cfg.url() for _ in range(20)]
            self.assertEqual(len(set(urls)), 1)
            self.assertTrue(urls[0].startswith("http://10.1.2.3:5000/"))
            self.assertEqual(sock_cls.call_count, 1)
            self.assertEqual(gai.call_count, 1)
            netutil.clear_local_ips_cache()
            cfg.url()
            self.assertEqual(sock_cls.call_count, 2)
            self.assertEqual(gai.call_count, 2)


class ValidatePureTest(unittest.TestCase):
    def test_validate_pure_never_touches_filesystem(self):
        from core.config import ServerConfig

        cfg = ServerConfig(share_path=r"C:\__nope__", bind="127.0.0.1",
                           custom_ui=True, assets_dir=r"C:\__nope_skin__")
        with mock.patch("core.config.os.path.exists",
                        side_effect=AssertionError("pure 校验不得访问文件系统")):
            self.assertEqual(cfg.validate_pure(), [])
        with mock.patch("core.config.os.path.exists", return_value=False):
            errs = cfg.validate()
            self.assertTrue(any("目录不存在" in e for e in errs))


class VersionCancelTest(unittest.TestCase):
    def test_version_cancel_kills_probe_promptly(self):
        import subprocess
        import threading
        import time

        from core import dufsbin
        from core.cancel import Cancelled

        class FakePopen:
            def __init__(self):
                self.returncode = None
                self.killed = False

            def communicate(self, timeout=None):
                time.sleep(min(0.05, timeout or 0.05))
                if self.killed:
                    self.returncode = -9
                    return ("", "")
                raise subprocess.TimeoutExpired(cmd="dufs", timeout=timeout or 0)

            def kill(self):
                self.killed = True

            def wait(self, timeout=None):
                self.returncode = -9
                return 0

            def poll(self):
                return self.returncode

        with tempfile.TemporaryDirectory() as td:
            binary = Path(td) / "dufs"
            binary.write_bytes(b"fake")
            fake = FakePopen()
            cancel = threading.Event()
            timer = threading.Timer(0.05, cancel.set)
            timer.start()
            try:
                with mock.patch.object(dufsbin, "_cached_version",
                                       return_value=None), \
                        mock.patch.object(dufsbin.subprocess, "Popen",
                                          return_value=fake):
                    t0 = time.monotonic()
                    with self.assertRaises(Cancelled):
                        dufsbin.version(binary, cancel=cancel)
                    elapsed = time.monotonic() - t0
            finally:
                timer.cancel()
        self.assertTrue(fake.killed)
        self.assertLess(elapsed, 0.5)


class ChildEnvTest(unittest.TestCase):
    """PyInstaller 冻结后用 subprocess 启动外部程序，必须清理库搜索路径。

    官方 "Common Issues and Pitfalls → Launching External Programs"：
    Windows bootloader 用 SetDllDirectoryW 把搜索路径指向 _MEIPASS，
    该设置会被子进程继承，外部程序可能加载到不兼容的 DLL。
    """

    def setUp(self):
        self._frozen = getattr(sys, "frozen", False)
        self._meipass = getattr(sys, "_MEIPASS", None)
        self._path = os.environ.get("PATH")

    def tearDown(self):
        if self._frozen:
            sys.frozen = self._frozen
        else:
            try:
                del sys.frozen
            except AttributeError:
                pass
        if self._meipass is not None:
            sys._MEIPASS = self._meipass
        if self._path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = self._path

    def test_unfrozen_is_noop(self):
        """开发态不应改变任何东西。"""
        try:
            del sys.frozen
        except AttributeError:
            pass
        self.assertIsNone(server._clean_child_env())
        self.assertIsNone(server._unset_dll_directory())

    def test_frozen_strips_meipass_from_path(self):
        sys.frozen = True
        sys._MEIPASS = os.path.join(tempfile.gettempdir(), "_MEI_test")
        os.environ["PATH"] = os.pathsep.join([
            os.path.join(sys._MEIPASS, "bin"), "/usr/bin", sys._MEIPASS,
        ])
        env = server._clean_child_env()
        self.assertIsNotNone(env)
        for entry in env["PATH"].split(os.pathsep):
            self.assertNotIn("_MEI_test", entry, f"子进程 PATH 仍含 _MEIPASS：{entry}")
        self.assertIn("/usr/bin", env["PATH"])
        # 主进程环境不能被改坏
        self.assertIn("_MEI_test", os.environ["PATH"])

    @unittest.skipUnless(os.name == "nt", "SetDllDirectoryW 仅存在于 Windows")
    def test_dll_directory_reset(self):
        sys.frozen = True
        sys._MEIPASS = "C:\\Temp\\_MEI_test"
        prev = server._unset_dll_directory()
        self.assertEqual(prev, "C:\\Temp\\_MEI_test")
        server._restore_dll_directory(prev)


class ShareDirActionTest(unittest.TestCase):
    """「打开目录」的前置判断：空、缺失、目录、文件、中文+空格、UNC。"""

    @staticmethod
    def _action(raw):
        import app
        return app.share_dir_action(raw)

    def test_empty(self):
        for raw in ("", "   ", None):
            action, path, note = self._action(raw)
            self.assertEqual(action, "empty")
            self.assertIsNone(path)
            self.assertTrue(note, "空配置必须有提示文案")

    def test_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "不存在 的目录"
            action, path, note = self._action(str(missing))
            self.assertEqual(action, "missing")
            self.assertEqual(path, missing)
            self.assertIn(str(missing), note)

    def test_dir_with_unicode_and_space(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "共享 目录"
            target.mkdir()
            action, path, _ = self._action(str(target))
            self.assertEqual(action, "dir")
            self.assertEqual(path, target)

    def test_file_returns_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "共享 文件.txt"
            target.write_text("x", encoding="utf-8")
            action, path, _ = self._action(str(target))
            self.assertEqual(action, "file")
            self.assertEqual(path, target)

    def test_tilde_expanded(self):
        action, path, _ = self._action("~")
        self.assertEqual(action, "dir")
        self.assertTrue(path.is_absolute())

    def test_unc_path_kept(self):
        unc = r"\\server\share\共享 目录"
        with mock.patch("pathlib.Path.exists", return_value=True), \
                mock.patch("pathlib.Path.is_file", return_value=False):
            action, path, _ = self._action(unc)
        self.assertEqual(action, "dir")
        self.assertEqual(str(path), unc, "UNC 路径不得被 resolve 成盘符")


if __name__ == "__main__":
    unittest.main(verbosity=2)
