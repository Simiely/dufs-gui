"""把 dufs 访问日志里的文件下载/上传转成友好的完成日志。

dufs 0.47 只在开始响应时写一行访问日志（没有字节数/完成事件），所以这里以
成功的 GET 文件访问日志作为下载事件、成功的 PUT/PATCH 文件访问日志作为上传事件，
并在同一批日志内分别提示剩余数量，例如：
下载完成：a.txt（来自 192.168.1.5） · 还有 1 个在下载
上传完成：b.txt（来自 192.168.1.5） · 当前无上传
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .config import ServerConfig
from .netutil import normalize_prefix

# 例：2026-12-23T15:55:17+08:00 INFO - 127.0.0.1 "GET /a.txt" 200
# 也兼容自定义格式里带 HTTP 版本 / User-Agent 的行。
_ACCESS_RE = re.compile(
    r'\b(?:INFO|WARN|ERROR)\b\s+-\s+(?P<ip>\S+)\s+'
    r'"(?P<method>[A-Za-z]+)\s+(?P<target>\S+?)(?:\s+HTTP/[0-9.]+)?"\s+'
    r'(?P<status>\d{3})\b'
)
_IGNORED_QUERY = {"hash", "search", "simple"}


def _is_noise_access(line: str) -> bool:
    """未转成下载/上传提示的成功 GET 原始访问行（目录页/页面资源等）不显示。"""
    match = _ACCESS_RE.search(line)
    if not match:
        return False
    if match.group("method").upper() != "GET":
        return False
    return int(match.group("status")) in (200, 206)


@dataclass(frozen=True)
class TransferEvent:
    kind: str
    ip: str
    display: str
    archive: bool = False


class DownloadTracker:
    """按当前共享配置识别下载/上传请求；无活动配置时原样返回日志。"""

    def __init__(self) -> None:
        self._cfg: ServerConfig | None = None

    def set_config(self, cfg: ServerConfig | None) -> None:
        self._cfg = cfg

    def process_lines(self, lines: list[str]) -> list[str]:
        cfg = self._cfg
        if cfg is None or not lines:
            return list(lines)
        parsed: list[tuple[str, TransferEvent | None]] = [
            (line, self.parse_line(line, cfg)) for line in lines
        ]
        totals = {"download": 0, "upload": 0}
        for _, event in parsed:
            if event is not None:
                totals[event.kind] += 1
        seen = {"download": 0, "upload": 0}
        out: list[str] = []
        for line, event in parsed:
            if event is None:
                # 成功的目录页/静态资源/探测 GET 已不产生有效信息，直接隐藏；
                # 失败请求（4xx/5xx 等）仍保留原始访问日志便于排查。
                if _is_noise_access(line):
                    continue
                out.append(line)
                continue
            seen[event.kind] += 1
            remain = totals[event.kind] - seen[event.kind]
            if event.kind == "download":
                word = "下载"
                kind = "打包下载完成" if event.archive else "下载完成"
            else:
                word = "上传"
                kind = "上传完成"
            suffix = (f"还有 {remain} 个在{word}" if remain > 0
                      else f"当前无{word}")
            out.append(f"{kind}：{event.display}（来自 {event.ip}） · {suffix}")
        return out

    def parse_line(self, line: str,
                   cfg: ServerConfig) -> TransferEvent | None:
        match = _ACCESS_RE.search(line)
        if not match:
            return None
        method = match.group("method").upper()
        status = int(match.group("status"))
        ip = match.group("ip")
        target = match.group("target")
        if method == "GET" and status in (200, 206):
            return self._parse_download(ip, target, cfg)
        if method in ("PUT", "PATCH") and status in (200, 201, 204, 206):
            return self._parse_upload(ip, target, cfg)
        return None

    def _resolve(self, target: str, cfg: ServerConfig):
        parts = urlsplit(target)
        raw_path = unquote(parts.path or "/")
        prefix = normalize_prefix(cfg.path_prefix)
        if prefix:
            if raw_path == prefix:
                rel_url = "/"
            elif raw_path.startswith(prefix + "/"):
                rel_url = raw_path[len(prefix):]
            else:
                return None
        else:
            rel_url = raw_path
        rel = posixpath.normpath("/" + rel_url).lstrip("/")
        if rel.startswith("../"):
            return None
        query = parse_qs(parts.query, keep_blank_values=True)
        if any(key in query for key in _IGNORED_QUERY):
            return None
        return raw_path, rel, query

    def _parse_download(self, ip: str, target: str,
                        cfg: ServerConfig) -> TransferEvent | None:
        resolved = self._resolve(target, cfg)
        if resolved is None:
            return None
        _raw_path, rel, query = resolved
        is_zip = "zip" in query
        root = Path(cfg.share_path.strip())
        if not root.exists():
            return None
        if root.is_file():
            if rel in ("", ".") or rel == root.name:
                return TransferEvent("download", ip, root.name)
            return None
        if not root.is_dir():
            return None
        if rel in ("", "."):
            if is_zip:
                return TransferEvent("download", ip,
                                     "整个共享目录（zip 打包）", archive=True)
            return None
        target_path = root / rel
        if target_path.is_file() and not is_zip:
            return TransferEvent("download", ip, rel)
        if is_zip and target_path.is_dir():
            return TransferEvent("download", ip, f"{rel}/（zip 打包）",
                                 archive=True)
        if is_zip and target_path.is_file():
            return TransferEvent("download", ip, f"{rel}（zip）", archive=True)
        return None

    def _parse_upload(self, ip: str, target: str,
                      cfg: ServerConfig) -> TransferEvent | None:
        resolved = self._resolve(target, cfg)
        if resolved is None:
            return None
        raw_path, rel, _query = resolved
        if raw_path.endswith("/") or rel in ("", "."):
            return None
        root = Path(cfg.share_path.strip())
        if not root.is_dir():
            return None
        if (root / rel).is_dir():
            return None
        return TransferEvent("upload", ip, rel)
