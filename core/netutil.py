"""网络工具：本机地址枚举、端口占用检测。"""

from __future__ import annotations

import errno
import socket
import threading
import time

#: 本机地址枚举含 UDP 探测 + getaddrinfo；短期缓存避免预览/启动反复系统调用
LOCAL_IPS_TTL = 5.0
_local_ips_lock = threading.Lock()
_local_ips_cache: tuple[float, list[str]] | None = None


def _normalize_host(host: str) -> str:
    """去掉 IPv6 方括号，空值回落到回环地址。"""
    h = (host or "127.0.0.1").strip()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    return h


def _family(host: str) -> int:
    return socket.AF_INET6 if ":" in host else socket.AF_INET


def clear_local_ips_cache() -> None:
    """主动失效缓存（刷新网卡列表后调用）。"""
    global _local_ips_cache
    with _local_ips_lock:
        _local_ips_cache = None


def local_ips() -> list[str]:
    """枚举本机可用于局域网访问的非回环 IPv4 地址（5s TTL 缓存）。"""
    global _local_ips_cache
    now = time.monotonic()
    with _local_ips_lock:
        cached = _local_ips_cache
        if cached is not None and now - cached[0] < LOCAL_IPS_TTL:
            return list(cached[1])

    ips: set[str] = set()

    # 通过 UDP connect 探测默认出口网卡（最可靠，不需要真的发包）
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.settimeout(0.2)
            s.connect(("223.5.5.5", 80))
            ips.add(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass

    ips.discard("127.0.0.1")
    ips.discard("0.0.0.0")
    result = sorted(ips, key=lambda x: tuple(int(p) for p in x.split(".")))
    with _local_ips_lock:
        _local_ips_cache = (time.monotonic(), list(result))
    return result


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    """端口是否已被占用。

    用 bind 探测而不是 connect：
    - Windows 上 connect_ex 第一次成功后，紧接着第二次会返回失败，
      导致 find_free_port() 把刚判定“被占用”的端口又推荐回来；
    - bind 的行为与 dufs 真正启动时一致，连续调用结果稳定。
    """
    host = _normalize_host(host)
    try:
        with socket.socket(_family(host), socket.SOCK_STREAM) as s:
            s.bind((host, int(port)))
        return False
    except OSError as e:
        # EADDRINUSE / EACCES 表示当前用户无法在该地址监听；
        # Windows 的 errno 本身是 10048/10013，winerror 兜底兼容。
        if e.errno in (errno.EADDRINUSE, errno.EACCES) or \
                getattr(e, "winerror", None) in (10048, 10013):
            return True
        return False


def find_free_port(start: int, host: str = "127.0.0.1", max_try: int = 300) -> int:
    """从 start 开始找第一个未被占用的端口。"""
    port = start
    for _ in range(max_try):
        if not port_in_use(port, host):
            return port
        port += 1
        if port > 65535:
            port = 1024
    return start


def normalize_prefix(prefix: str) -> str:
    """把用户填写的路径前缀规范成 dufs 期望的形式：/xxx（无尾斜杠）。"""
    p = (prefix or "").strip()
    if not p:
        return ""
    if not p.startswith("/"):
        p = "/" + p
    while p.endswith("/"):
        p = p[:-1]
    return p
