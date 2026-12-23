"""dufs 可执行文件的定位与释放（支持 PyInstaller 内置打包）。"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .cancel import Cancelled, check

#: 取消感知的复制块大小；大文件复制/释放时可在块间响应取消
COPY_CHUNK = 1024 * 1024
#: `dufs --version` 子进程的默认超时；取消时按短轮询提前结束
VERSION_TIMEOUT = 10.0

BINARY_NAME = "dufs.exe" if os.name == "nt" else "dufs"


def app_data_dir() -> Path:
    """用户数据目录：放置释放出来的 dufs 与配置文件。"""
    base = os.environ.get("DUFS_GUI_HOME")
    if base:
        return Path(base)
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return root / "DufsGui"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "DufsGui"
    return Path.home() / ".local" / "share" / "dufs-gui"


def resource_dir() -> Path:
    """打包后的资源目录，或开发模式下的项目根目录。

    两级回退（onefile 与 onedir 行为不同，不能只认 _MEIPASS）：
      - onefile：资源解压到临时目录 sys._MEIPASS
      - onedir ：没有 _MEIPASS，资源在 exe 所在目录（或 _internal）
      - 开发环境：回退到项目根目录
    原实现在 frozen 为真但无 _MEIPASS 时（onedir）会错误地回退到源码目录。
    """
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or os.path.dirname(sys.executable)
        return Path(base)
    return Path(__file__).resolve().parents[1]


def is_executable(path: Path) -> bool:
    return path.is_file() and (os.name == "nt" or os.access(path, os.X_OK))


def webui_dir() -> Path | None:
    """内置界面皮肤目录。

    关键：**必须含 index.html**。dufs 在启动时就硬性校验这一点：

        fn sanitize_assets_path(path) -> Result {
            let path = Self::sanitize_path(path)?;
            if !path.join("index.html").exists() {
                bail!("Path {} doesn't contains index.html", path.display());
            }
            Ok(path)
        }

    也就是说"缺的文件运行时回退内置"只对 index.css / index.js / favicon.ico 成立，
    index.html 不存在会直接 bail 退出——只放 CSS 是启动不了 dufs 的。
    """
    # 只认 "assets"：spec 里 datas 的目标目录名就是 assets。
    # （曾有个 "webui" 的 fallback 分支，但打包从未产出过该目录，属死代码）
    d = resource_dir() / "assets"
    return d if (d / "index.html").is_file() else None


def verify_assets_dir(path: str | os.PathLike | None) -> tuple[bool, str]:
    """启动前核验皮肤目录，返回 (可用, 说明)。

    为什么必须有这个函数：dufs 在 --assets 目录不含 index.html 时**不报错**，
    而是静默回退内置界面。用户看到的现象就是"皮肤没生效"，但日志里毫无线索。
    与其让 dufs 静默回退，不如我们在启动前自己核验并明说。
    """
    if not path:
        return False, "未找到内置皮肤目录"
    d = Path(path)
    if not d.is_dir():
        return False, f"皮肤目录不存在：{d}"
    if not (d / "index.html").is_file():
        names = sorted(f.name for f in d.iterdir() if f.is_file())
        return False, (f"{d} 缺少 index.html，皮肤将回退内置界面"
                       f"（目录内现有：{', '.join(names) or '空'}）")
    names = sorted(f.name for f in d.iterdir() if f.is_file())
    return True, f"{d}（{len(names)} 个文件：{', '.join(names)}）"


def validate_assets_dir(path: str) -> tuple[bool, str]:
    """检查外部皮肤目录能否安全用于 --assets，返回 (可用, 说明)。"""
    p = (path or "").strip()
    if not p:
        return True, ""
    d = Path(p)
    if not d.exists():
        return False, f"目录不存在：{p}"
    if not d.is_dir():
        return False, f"不是目录：{p}"
    if not (d / "index.html").is_file():
        return False, f"缺少 index.html（dufs 要求必须有）：{p}"
    return True, ""


def _copy_file(src: Path, dst: Path, cancel: threading.Event | None = None) -> None:
    """分块复制并保留元数据；取消时清理临时文件后抛 Cancelled。"""
    check(cancel)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        with open(src, "rb") as fsrc, open(tmp, "wb") as fdst:
            while True:
                check(cancel)
                chunk = fsrc.read(COPY_CHUNK)
                if not chunk:
                    break
                fdst.write(chunk)
        shutil.copystat(src, tmp)
        check(cancel)
        os.replace(tmp, dst)
    except Cancelled:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _extract_embedded(cancel: threading.Event | None = None) -> Path | None:
    """若 core/dufs_embedded.py 存在（由 tools/embed_dufs.py 生成），释放其中的二进制。"""
    target = app_data_dir() / "bin" / BINARY_NAME
    try:
        import importlib

        importlib.invalidate_caches()
        from . import dufs_embedded  # type: ignore[attr-defined]
    except ImportError:
        return None
    tmp = target.with_suffix(target.suffix + ".tmp")
    try:
        import base64

        check(cancel)
        data = base64.b64decode("".join(dufs_embedded.DATA))
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as f:
            for offset in range(0, len(data), COPY_CHUNK):
                check(cancel)
                f.write(data[offset:offset + COPY_CHUNK])
        if os.name != "nt":
            tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        check(cancel)
        os.replace(tmp, target)
        return target
    except Cancelled:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    except (OSError, ValueError, AttributeError):
        try:
            tmp.unlink()
        except OSError:
            pass
        return None


def find_dufs(cancel: threading.Event | None = None) -> Path | None:
    """按优先级查找可用的 dufs。

    顺序：环境变量显式覆盖 > 内置资源 > 已落盘的用户副本 > PATH > 内嵌数据。
    把内置资源放在已落盘副本之前，是为了让升级 GUI 后随包的新版 dufs 能覆盖旧副本。
    """
    candidates: list[Path] = []

    env_path = os.environ.get("DUFS_BIN")
    if env_path:
        candidates.append(Path(env_path))

    res = resource_dir()
    candidates += [res / "bin" / BINARY_NAME, res / BINARY_NAME]
    candidates.append(app_data_dir() / "bin" / BINARY_NAME)

    for c in candidates:
        check(cancel)
        if is_executable(c):
            return c

    which = shutil.which("dufs")
    if which:
        return Path(which)

    return _extract_embedded(cancel)


def ensure_dufs(cancel: threading.Event | None = None) -> Path | None:
    """把找到的 dufs 落到用户数据目录，避免每次启动都从临时目录解压。

    内置版本比已落盘版本更新时（大小或 mtime 不同）会覆盖，便于升级 GUI 后同步升级 dufs。
    """
    found = find_dufs(cancel)
    if found is None:
        return None
    target = app_data_dir() / "bin" / BINARY_NAME
    try:
        if found.resolve() == target.resolve():
            return found
    except OSError:
        pass

    if is_executable(target) and _same_version(found, target):
        return target

    try:
        _copy_file(found, target, cancel)
        if os.name != "nt":
            check(cancel)
            target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return target
    except Cancelled:
        raise
    except OSError:
        return found


def _same_version(a: Path, b: Path) -> bool:
    """简单判断两个 dufs 是否为同一份：大小一致且 mtime 相差不超过 2 秒。"""
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    return sa.st_size == sb.st_size and abs(sa.st_mtime - sb.st_mtime) < 2


def install_custom(path: str | os.PathLike,
                   cancel: threading.Event | None = None) -> Path:
    """用户手动指定 dufs.exe，复制到用户数据目录以便长期使用。"""
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(f"文件不存在：{src}")
    target = app_data_dir() / "bin" / BINARY_NAME
    _copy_file(src, target, cancel)
    if os.name != "nt":
        check(cancel)
        target.chmod(target.stat().st_mode | stat.S_IXUSR)
    return target


def _version_cache_file() -> Path:
    return app_data_dir() / "cache" / "dufs_version.json"


def _cache_key(binary: Path) -> str:
    st = binary.stat()
    return f"{binary.resolve()}|{st.st_size}|{int(st.st_mtime)}"


def _cached_version(key: str) -> str | None:
    try:
        obj = json.loads(_version_cache_file().read_text(encoding="utf-8"))
        if obj.get("key") == key:
            return str(obj.get("version") or "")
    except (OSError, ValueError):
        pass
    return None


def _store_version(key: str, text: str) -> None:
    try:
        f = _version_cache_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"key": key, "version": text}), encoding="utf-8")
    except OSError:
        pass


def version(binary: Path, cancel: threading.Event | None = None) -> str:
    """读取 dufs 版本号，失败时返回空串；支持协作取消。

    `dufs --version` 是一次子进程启动（本机约 20-30ms）；按「路径+大小+mtime」
    缓存结果，热启动直接读缓存，只有 dufs 换版本时才重新探测。
    取消时先结束子进程再抛 Cancelled，避免 10s 超时把关闭流程拖长。
    """
    p = Path(binary)
    try:
        key = _cache_key(p)
    except OSError:
        key = ""
    if key:
        hit = _cached_version(key)
        if hit is not None:
            return hit
    check(cancel)
    creationflags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     if os.name == "nt" else 0)
    proc = None
    try:
        proc = subprocess.Popen(
            [str(p), "--version"], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", creationflags=creationflags)
        deadline = time.monotonic() + VERSION_TIMEOUT
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
                raise Cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
                return ""
            try:
                out, _ = proc.communicate(timeout=min(0.1, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        raw = out or ""
        text = raw.strip().splitlines()[0] if proc.returncode == 0 and raw.strip() else ""
    except Cancelled:
        raise
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except Exception:  # noqa: BLE001
                pass
    if key and text:
        _store_version(key, text)
    return text


def parse_version(text: str) -> str:
    """从版本输出里取 主.次.修订；取不到返回空串。"""
    m = re.search(r"(\d+\.\d+\.\d+)", text or "")
    return m.group(1) if m else ""


def assets_version(directory: str | os.PathLike | None = None) -> str:
    """读取皮肤目录里的 ASSETS_VERSION；目录不存在或读失败时返回空串。"""
    d = Path(directory) if directory else webui_dir()
    if not d:
        return ""
    f = d / "ASSETS_VERSION"
    try:
        return f.read_text(encoding="utf-8").strip() if f.is_file() else ""
    except OSError:
        return ""


@dataclass(frozen=True)
class DufsInstall:
    """一份可用的 dufs：路径 + 原始版本输出。"""

    path: Path
    version: str = ""

    @property
    def semver(self) -> str:
        return parse_version(self.version)


def describe(path: Path | None,
             cancel: threading.Event | None = None) -> DufsInstall | None:
    """把路径与版本探测合并成一个结果；路径为空时返回 None。"""
    if path is None:
        return None
    p = Path(path)
    return DufsInstall(p, version(p, cancel=cancel))
