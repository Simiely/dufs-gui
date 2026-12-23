"""把 dufs 访问日志里的文件下载转成友好的下载完成日志。

dufs 0.47 只在开始响应时写一行访问日志（没有字节数/完成事件），所以这里以
成功的 GET 文件访问日志作为一次下载事件，并在同一批日志内提示剩余下载数，
例如：下载完成：a.txt（来自 192.168.1.5） · 还有 1 个在下载。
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


@dataclass(frozen=True)
class DownloadEvent:
    ip: str
    display: str
    archive: bool = False


class DownloadTracker:
    """按当前共享配置识别下载请求；无活动配置时原样返回日志。"""

    def __init__(self) -> None:
        self._cfg: ServerConfig | None = None

    def set_config(self, cfg: ServerConfig | None) -> None:
        self._cfg = cfg

    def process_lines(self, lines: list[str]) -> list[str]:
        cfg = self._cfg
        if cfg is None or not lines:
            return list(lines)
        parsed: list[tuple[str, DownloadEvent | None]] = [
            (line, self.parse_line(line, cfg)) for line in lines
        ]
        total = sum(1 for _, event in parsed if event is not None)
        if total == 0:
            return list(lines)
        out: list[str] = []
        seen = 0
        for line, event in parsed:
            if event is None:
                out.append(line)
                continue
            seen += 1
            remain = total - seen
            suffix = (f"还有 {remain} 个在下载" if remain > 0
                      else "当前无下载")
            kind = "打包下载完成" if event.archive else "下载完成"
            out.append(f"{kind}：{event.display}（来自 {event.ip}） · {suffix}")
        return out

    def parse_line(self, line: str,
                   cfg: ServerConfig) -> DownloadEvent | None:
        match = _ACCESS_RE.search(line)
        if not match:
            return None
        if match.group("method").upper() != "GET":
            return None
        if int(match.group("status")) not in (200, 206):
            return None
        parts = urlsplit(match.group("target"))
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
        is_zip = "zip" in query
        root = Path(cfg.share_path.strip())
        if not root.exists():
            return None
        if root.is_file():
            if rel in ("", ".") or rel == root.name:
                return DownloadEvent(ip=match.group("ip"),
                                     display=root.name)
            return None
        if not root.is_dir():
            return None
        if rel in ("", "."):
            if is_zip:
                return DownloadEvent(ip=match.group("ip"),
                                     display="整个共享目录（zip 打包）",
                                     archive=True)
            return None
        target = root / rel
        if target.is_file() and not is_zip:
            return DownloadEvent(ip=match.group("ip"), display=rel)
        if is_zip and target.is_dir():
            return DownloadEvent(ip=match.group("ip"),
                                 display=f"{rel}/（zip 打包）",
                                 archive=True)
        if is_zip and target.is_file():
            return DownloadEvent(ip=match.group("ip"),
                                 display=f"{rel}（zip）", archive=True)
        return None
