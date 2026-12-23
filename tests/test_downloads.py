"""下载/上传完成日志解析测试（dufs 访问日志 -> 友好完成事件）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.config import ServerConfig
from core.downloads import DownloadTracker


def _line(request: str, *, ip: str = "192.168.1.5", status: int = 200,
          level: str = "INFO", prefix: str = "") -> str:
    return (f'{prefix}2026-12-23T15:55:17+08:00 {level} - {ip} '
            f'"{request}" {status}')


class DownloadTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "a.txt").write_text("hello", encoding="utf-8")
        (self.root / "中文 文件.txt").write_text("hi", encoding="utf-8")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "b.bin").write_bytes(b"x")

    def tracker(self, **kw) -> DownloadTracker:
        tracker = DownloadTracker()
        tracker.set_config(ServerConfig(share_path=str(self.root), **kw))
        return tracker

    def test_single_download_completion_log(self):
        tracker = self.tracker()
        out = tracker.process_lines([
            _line("GET /a.txt", prefix="[仅本机] "),
            "普通诊断日志",
        ])
        self.assertEqual(out[0],
                         "下载完成：a.txt（来自 192.168.1.5） · 当前无下载")
        self.assertEqual(out[1], "普通诊断日志")

    def test_concurrent_batch_reports_remaining_count(self):
        tracker = self.tracker()
        out = tracker.process_lines([
            _line("GET /a.txt HTTP/1.1", ip="10.0.0.2"),
            _line("GET /docs/b.bin", ip="10.0.0.3", status=206),
        ])
        self.assertEqual(out, [
            "下载完成：a.txt（来自 10.0.0.2） · 还有 1 个在下载",
            "下载完成：docs/b.bin（来自 10.0.0.3） · 当前无下载",
        ])

    def test_prefix_unicode_and_zip_archive(self):
        tracker = self.tracker(path_prefix="files")
        out = tracker.process_lines([
            _line("GET /files/%E4%B8%AD%E6%96%87%20%E6%96%87%E4%BB%B6.txt"),
            _line("GET /files/docs?zip", ip="10.0.0.9"),
            _line("GET /files/?zip", ip="10.0.0.10"),
        ])
        self.assertEqual(out[0],
                         "下载完成：中文 文件.txt（来自 192.168.1.5） · 还有 2 个在下载")
        self.assertEqual(out[1],
                         "打包下载完成：docs/（zip 打包）（来自 10.0.0.9） · 还有 1 个在下载")
        self.assertEqual(out[2],
                         "打包下载完成：整个共享目录（zip 打包）（来自 10.0.0.10） · 当前无下载")

    def test_non_downloads_and_failures_keep_original_lines(self):
        tracker = self.tracker(path_prefix="files")
        cases = [
            _line("GET /files/missing.txt", status=404),
            _line("GET /files/a.txt", status=304),
            _line("HEAD /files/a.txt"),
            _line("MKCOL /files/newdir", status=201),
            _line("PUT /files/docs/", status=201),
            _line("PUT /files", status=201),
            _line("PUT /other/new.txt", status=201),
            _line("PUT /files/new.txt", status=500),
            _line("PATCH /files/a.txt", status=400),
            _line("DELETE /files/a.txt", status=200),
            _line("GET /other/a.txt", status=404),
            _line("GET /files/a.txt", level="WARN", status=500),
        ]
        out = tracker.process_lines(cases)
        self.assertEqual(out, cases)
        self.assertEqual(tracker.process_lines(["nothing"]), ["nothing"])
        tracker.set_config(None)
        self.assertEqual(tracker.process_lines([_line("GET /files/a.txt")]),
                         [_line("GET /files/a.txt")])

    def test_successful_page_and_asset_gets_are_hidden(self):
        tracker = self.tracker(path_prefix="files")
        lines = [
            _line("GET /files/", prefix="[仅本机] "),
            _line("GET /files/docs", prefix="[仅本机] "),
            _line("GET /files/a.txt?hash"),
            _line("GET /files/a.txt?search=x"),
            _line("GET /other/a.txt"),
            _line("GET /files/a.txt", status=404),
            "普通诊断日志",
        ]
        self.assertEqual(tracker.process_lines(lines), [lines[5], "普通诊断日志"])

    def test_upload_put_and_patch_completion_log(self):
        tracker = self.tracker(path_prefix="files")
        out = tracker.process_lines([
            _line("PUT /files/new.txt", status=201, ip="10.0.0.2"),
            _line("PATCH /files/a.txt", status=204, ip="10.0.0.3"),
            _line("PUT /files/sub/c.txt", status=201, ip="10.0.0.4"),
        ])
        self.assertEqual(out, [
            "上传完成：new.txt（来自 10.0.0.2） · 还有 2 个在上传",
            "上传完成：a.txt（来自 10.0.0.3） · 还有 1 个在上传",
            "上传完成：sub/c.txt（来自 10.0.0.4） · 当前无上传",
        ])

    def test_mixed_batch_tracks_download_and_upload_separately(self):
        tracker = self.tracker()
        out = tracker.process_lines([
            _line("GET /a.txt", ip="10.0.0.2"),
            _line("PUT /new.txt", status=201, ip="10.0.0.3"),
            _line("GET /docs/b.bin", ip="10.0.0.4"),
        ])
        self.assertEqual(out, [
            "下载完成：a.txt（来自 10.0.0.2） · 还有 1 个在下载",
            "上传完成：new.txt（来自 10.0.0.3） · 当前无上传",
            "下载完成：docs/b.bin（来自 10.0.0.4） · 当前无下载",
        ])
        self.assertEqual(tracker.process_lines([
            _line("PUT /new.txt", status=201),
        ]), ["上传完成：new.txt（来自 192.168.1.5） · 当前无上传"])

    def test_single_file_share(self):
        tracker = DownloadTracker()
        tracker.set_config(ServerConfig(share_path=str(self.root / "a.txt")))
        self.assertEqual(tracker.process_lines([_line("GET /")]),
                         ["下载完成：a.txt（来自 192.168.1.5） · 当前无下载"])
        self.assertEqual(tracker.process_lines([_line("GET /a.txt")]),
                         ["下载完成：a.txt（来自 192.168.1.5） · 当前无下载"])
        self.assertEqual(tracker.process_lines([_line("GET /other.txt")]), [])
        self.assertEqual(tracker.process_lines([_line("GET /other.txt", status=404)]),
                         [_line("GET /other.txt", status=404)])
        self.assertEqual(tracker.process_lines([
            _line("PUT /a.txt", status=201)]), [_line("PUT /a.txt", status=201)])


if __name__ == "__main__":
    unittest.main()
