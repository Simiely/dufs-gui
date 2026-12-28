"""在线更新单元测试：清单解析、下载校验、zip 安全解压与替换脚本生成。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from core import updater

SHA = "a" * 64


class _FakeResponse:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            n = len(self._data) - self._pos
        chunk = self._data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ManifestAndVersionTest(unittest.TestCase):
    def test_version_compare_and_human_size(self):
        self.assertEqual(updater.version_parts("v1.8.14"), (1, 8, 14))
        self.assertIsNone(updater.version_parts("1.8-beta"))
        self.assertTrue(updater.is_newer("v1.10.0", "1.9.9"))
        self.assertFalse(updater.is_newer("1.8.14", "v1.8.14"))
        self.assertFalse(updater.is_newer("bad", "1.0"))
        self.assertEqual(updater.human_size(1536), "2 KB")
        self.assertEqual(updater.human_size(2 * 1024 * 1024), "2.0 MB")

    def test_parse_manifest_schema2(self):
        data = {
            "schema": 2, "app": "dufs-gui", "version": "1.8.14",
            "notes": "修复", "pub_date": "2026-12-23T12:00:00+08:00",
            "platforms": {"windows-x86_64": {
                "url": "https://github.com/Simiely/dufs-gui/releases/download/v1.8.14/x.zip",
                "size": 123, "sha256": "sha256:" + SHA.upper()}},
        }
        info = updater.parse_manifest(data)
        self.assertEqual(info["version"], "1.8.14")
        self.assertEqual(info["size"], 123)
        self.assertEqual(info["sha256"], SHA)
        self.assertEqual(info["notes"], "修复")

    def test_parse_manifest_rejects_bad_values(self):
        base = {"schema": 2, "version": "1.8.14",
                "platforms": {"windows-x86_64": {
                    "url": "https://example.com/a.zip", "size": 10,
                    "sha256": SHA}}}
        cases = [
            [], {"schema": 3},
            {**base, "version": "bad"},
            {**base, "platforms": {}},
            {**base, "platforms": {"windows-x86_64": {
                "url": "http://example.com/a.zip", "size": 10, "sha256": SHA}}},
            {**base, "platforms": {"windows-x86_64": {
                "url": "https://example.com/a.zip", "size": 0, "sha256": SHA}}},
            {**base, "platforms": {"windows-x86_64": {
                "url": "https://example.com/a.zip", "size": 10, "sha256": "x"}}},
        ]
        for data in cases:
            with self.subTest(data=data):
                with self.assertRaises(updater.UpdateError):
                    updater.parse_manifest(data)

    def test_fetch_manifest_uses_cache_buster(self):
        payload = json.dumps({"schema": 2, "version": "1.8.14",
                              "platforms": {"windows-x86_64": {
                                  "url": "https://e/x.zip", "size": 10,
                                  "sha256": SHA}}}).encode("utf-8")
        seen = []

        def fake_open(url, timeout):
            seen.append((url, timeout))
            return _FakeResponse(payload)

        with mock.patch.object(updater, "_open", side_effect=fake_open):
            info = updater.fetch_manifest("https://e/latest.json")
        self.assertEqual(info["version"], "1.8.14")
        self.assertIn("?t=", seen[0][0])
        with mock.patch.object(updater, "_open", side_effect=OSError("down")):
            with self.assertRaises(updater.UpdateError):
                updater.fetch_manifest()
        with mock.patch.object(updater, "_open",
                               return_value=_FakeResponse(b"not-json")):
            with self.assertRaises(updater.UpdateError):
                updater.fetch_manifest()


class DownloadAndStagingTest(unittest.TestCase):
    def test_download_verifies_size_sha_and_reports_progress(self):
        data = b"update-payload"
        info = {"url": "https://e/x.zip", "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}
        progress = []
        with tempfile.TemporaryDirectory() as td:
            dest = os.path.join(td, "u.zip")
            with mock.patch.object(updater, "_open",
                                   return_value=_FakeResponse(data)):
                updater.download(info, dest, progress=lambda d, t: progress.append((d, t)))
            self.assertEqual(Path(dest).read_bytes(), data)
            self.assertEqual(progress[-1], (len(data), len(data)))
            with mock.patch.object(updater, "_open",
                                   return_value=_FakeResponse(b"bad")):
                with self.assertRaises(updater.UpdateError):
                    updater.download(info, dest)

    def test_download_cancel_and_incomplete(self):
        info = {"url": "https://e/x.zip", "size": 4, "sha256": SHA}
        with tempfile.TemporaryDirectory() as td:
            dest = os.path.join(td, "u.zip")
            with mock.patch.object(updater, "_open",
                                   return_value=_FakeResponse(b"abcd")):
                with self.assertRaises(updater.UpdateCancelled):
                    updater.download(info, dest, cancelled=lambda: True)
                with self.assertRaises(updater.UpdateError):
                    updater.download(info, dest)  # sha mismatch

    def test_extract_zip_and_find_staging_root(self):
        with tempfile.TemporaryDirectory() as td:
            zip_path = os.path.join(td, "u.zip")
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("DufsGui-v1.8.14.exe", b"exe")
                zf.writestr("_internal/data.txt", b"data")
            workdir = os.path.join(td, "work")
            os.makedirs(workdir)
            root = updater.prepare_staging(zip_path, workdir)
            self.assertEqual(os.path.basename(root), "staging")
            self.assertEqual(updater.find_staging_exe(root),
                             os.path.join(root, "DufsGui-v1.8.14.exe"))
            # 多包一层目录也能定位
            nested = os.path.join(td, "nested")
            os.makedirs(os.path.join(nested, "pkg"))
            Path(os.path.join(nested, "pkg", "DufsGui.exe")).write_bytes(b"x")
            self.assertEqual(updater.find_staging_root(nested),
                             os.path.join(nested, "pkg"))
            Path(os.path.join(nested, "pkg", "DufsGui-debug.exe")).write_bytes(b"x")
            bad = os.path.join(td, "bad")
            os.makedirs(bad)
            Path(os.path.join(bad, "DufsGui-debug.exe")).write_bytes(b"x")
            with self.assertRaises(updater.UpdateError):
                updater.find_staging_exe(bad)

    def test_extract_zip_blocks_zip_slip(self):
        with tempfile.TemporaryDirectory() as td:
            for bad in ("../evil.txt", "/abs.txt", "C:/win.txt",
                        "a/../../evil.txt"):
                zip_path = os.path.join(td, "bad.zip")
                with zipfile.ZipFile(zip_path, "w") as zf:
                    zf.writestr(bad, b"x")
                with self.assertRaises(updater.UpdateError):
                    updater.extract_zip(zip_path, os.path.join(td, "out"))
            bad_zip = os.path.join(td, "notzip.zip")
            Path(bad_zip).write_bytes(b"junk")
            with self.assertRaises(updater.UpdateError):
                updater.extract_zip(bad_zip, os.path.join(td, "out"))

    def test_ensure_update_dir_and_running_state(self):
        with tempfile.TemporaryDirectory() as td:
            work = updater.ensure_update_dir(td)
            self.assertEqual(work, os.path.join(td, "update"))
            self.assertTrue(os.path.isdir(work))
            blocker = os.path.join(td, "file")
            Path(blocker).write_text("x", encoding="utf-8")
            with self.assertRaises(updater.UpdateError):
                updater.ensure_update_dir(blocker)
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", "C:/tmp", create=True):
            self.assertTrue(updater.running_from_install())
        self.assertFalse(updater.running_from_install())


class ApplyAndReleaseTest(unittest.TestCase):
    def test_build_apply_script_and_apply_writes_bom(self):
        with tempfile.TemporaryDirectory() as td:
            staging = os.path.join(td, "staging")
            os.makedirs(staging)
            exe_stage = os.path.join(staging, "DufsGui-v1.8.15.exe")
            Path(exe_stage).write_bytes(b"new")
            app_dir = os.path.join(td, "app")
            os.makedirs(app_dir)
            exe_current = os.path.join(app_dir, "DufsGui-v1.8.14.exe")
            Path(exe_current).write_bytes(b"old")
            script = updater.build_apply_script(
                app_dir, staging, 4321, "1.8.15", exe_path=exe_current,
                staging_exe=exe_stage)
            self.assertNotIn("__OLD_PID__", script)
            self.assertNotIn("__STAGING_EXE__", script)
            self.assertIn("4321", script)
            self.assertIn("1.8.15", script)

    def test_build_apply_script_targets_staged_exe_name(self):
        with tempfile.TemporaryDirectory() as td:
            staging = os.path.join(td, "staging")
            os.makedirs(staging)
            exe_stage = os.path.join(staging, "DufsGui.exe")
            Path(exe_stage).write_bytes(b"new")
            app_dir = os.path.join(td, "app")
            os.makedirs(app_dir)
            exe_current = os.path.join(app_dir, "DufsGui-v1.8.16.exe")
            Path(exe_current).write_bytes(b"old")
            script = updater.build_apply_script(
                app_dir, staging, 123, "1.8.17", exe_path=exe_current,
                staging_exe=exe_stage)
            target = os.path.join(app_dir, "DufsGui.exe")
            self.assertNotIn("__OLD_EXE__", script)
            self.assertIn(f"$Exe = '{target}'", script)
            self.assertIn(f"$OldExe = '{exe_current}'", script)
            self.assertIn("Rename-Item -LiteralPath $OldExe -NewName $ExeOldName",
                          script)

    def test_apply_script_replaces_pid_and_launches_hidden(self):
        with tempfile.TemporaryDirectory() as td:
            staging = os.path.join(td, "staging")
            os.makedirs(staging)
            exe_stage = os.path.join(staging, "DufsGui.exe")
            Path(exe_stage).write_bytes(b"new")
            app_dir = os.path.join(td, "app dir")
            os.makedirs(app_dir)
            exe_current = os.path.join(app_dir, "DufsGui.exe")
            Path(exe_current).write_bytes(b"old")
            captured = {}

            def fake_popen(args, **kwargs):
                captured["args"] = args
                captured["kwargs"] = kwargs
                return object()

            with mock.patch.object(updater.subprocess, "Popen",
                                   side_effect=fake_popen):
                script = updater.apply(app_dir, staging, 9876, "1.8.15",
                                       exe_path=exe_current)
            text = Path(script).read_text(encoding="utf-8-sig")
            for placeholder in ("__APP_DIR__", "__EXE__", "__STAGING__",
                                "__STAGING_EXE__", "__VERSION__", "__OLD_PID__"):
                self.assertNotIn(placeholder, text)
            self.assertIn("9876", text)
            self.assertIn(exe_current.replace("'", "''"), text)
            self.assertIn("_internal", text)
            self.assertEqual(Path(script).read_bytes()[:3], b"\xef\xbb\xbf")
            self.assertEqual(captured["args"][0], "powershell")
            self.assertIn("-File", captured["args"])
            if os.name == "nt" and hasattr(os, "CREATE_NO_WINDOW"):
                self.assertEqual(captured["kwargs"]["creationflags"],
                                 subprocess_create_no_window())

    def test_make_manifest_and_cli(self):
        with tempfile.TemporaryDirectory() as td:
            zp = Path(td) / "DufsGui-1.8.15-win-x64.zip"
            zp.write_bytes(b"zip-bytes")
            info = updater.make_manifest(
                "1.8.15", str(zp), notes="说明",
                pub_date="2026-12-23T12:00:00+08:00")
            self.assertEqual(info["schema"], 2)
            self.assertEqual(info["app"], "dufs-gui")
            self.assertEqual(info["version"], "1.8.15")
            self.assertEqual(info["platforms"]["windows-x86_64"]["size"], 9)
            self.assertEqual(info["platforms"]["windows-x86_64"]["sha256"],
                             hashlib.sha256(b"zip-bytes").hexdigest())
            self.assertTrue(info["platforms"]["windows-x86_64"]["url"].startswith(
                "https://github.com/Simiely/dufs-gui/releases/download/v1.8.15/"))
            with self.assertRaises(updater.UpdateError):
                updater.make_manifest("bad", str(zp))
            with self.assertRaises(updater.UpdateError):
                updater.make_manifest("1.8.15", str(Path(td) / "missing.zip"))

        lines = []

        def out(x):
            lines.append(x)

        older = {"version": "1.8.13", "size": 10, "url": "https://e",
                 "notes": "", "sha256": SHA}
        newer = {"version": "1.8.15", "size": 10, "url": "https://e/x.zip",
                 "notes": "改进", "sha256": SHA}
        self.assertEqual(updater.check_update_cli("1.8.13", lambda: older, out), 0)
        lines.clear()
        self.assertEqual(updater.check_update_cli("1.8.13", lambda: newer, out), 3)
        self.assertTrue(any("发现新版本" in x for x in lines))
        notes = " ".join(lines)
        self.assertIn("改进", notes)
        lines.clear()
        self.assertEqual(updater.check_update_cli(
            "1.8.13", lambda: (_ for _ in ()).throw(updater.UpdateError("断网")), out), 1)
        self.assertTrue(any("检查更新失败" in x for x in lines))


def subprocess_create_no_window():
    flags = updater.subprocess.__dict__.get("CREATE_NO_WINDOW", None)
    if flags is None:
        return getattr(os, "CREATE_NO_WINDOW", 0)
    return flags


if __name__ == "__main__":
    unittest.main()
