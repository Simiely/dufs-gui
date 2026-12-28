"""在线更新：读 app-releases 清单 → 比版本 → 下载校验 → 解压 → 换文件脚本。

零第三方依赖：只用 urllib / zipfile / hashlib / subprocess。
- 清单只描述"最新版是哪个、包在哪、多大、sha256 多少"，服务端不维护状态。
- 安装包资源放在本仓库 Release，清单放在
  https://raw.githubusercontent.com/Simiely/app-releases/main/dufs-gui/latest.json。
- Windows 上正在运行的 exe 不能被覆盖：Worker 下载校验后拉起 PowerShell，
  等本进程退出后再替换 exe（以及 onedir 的 _internal）并重启，失败自动回滚。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from . import APP_VERSION

MANIFEST_URL = ("https://raw.githubusercontent.com/Simiely/app-releases/"
                "main/dufs-gui/latest.json")
RELEASES_URL = "https://github.com/Simiely/dufs-gui/releases"
PLATFORM = "windows-x86_64"
DEFAULT_ASSET = "DufsGui-{version}-win-x64.zip"
RELEASE_URL = ("https://github.com/Simiely/dufs-gui/releases/download/"
               "v{version}/{asset}")
MAX_ZIP_BYTES = 200 * 1024 * 1024
_CHUNK = 64 * 1024


class UpdateError(Exception):
    """可预期的更新失败；文案直接给用户看（不暴露栈）。"""


class UpdateCancelled(UpdateError):
    """用户取消或程序退出中止。"""


# ============================================================
# 一、版本比较与清单解析（纯函数，全部可单测）
# ============================================================
def version_parts(text: str) -> tuple[int, ...] | None:
    """'v1.8.14' → (1, 8, 14)；只认纯数字分段。"""
    match = re.match(r"^[vV]?(\d+(?:\.\d+)*)$", str(text or "").strip())
    if not match:
        return None
    return tuple(int(x) for x in match.group(1).split("."))


def is_newer(remote: str, local: str) -> bool:
    """远程版本是否比本地新；按数字分段比较（1.9 < 1.10）。"""
    a, b = version_parts(remote), version_parts(local)
    if not a or not b:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def human_size(n: int) -> str:
    n = float(n or 0)
    if n >= 1024 * 1024:
        return "%.1f MB" % (n / (1024 * 1024))
    if n >= 1024:
        return "%.0f KB" % (n / 1024)
    return "%d B" % int(n)


def _norm_sha(text: str) -> str:
    s = str(text or "").strip().lower()
    if s.startswith("sha256:"):
        s = s[len("sha256:"):]
    return s if re.fullmatch(r"[0-9a-f]{64}", s) else ""


def _pick_asset(data: dict, platform: str):
    platforms = data.get("platforms")
    if isinstance(platforms, dict) and isinstance(platforms.get(platform), dict):
        return platforms[platform]
    assets = data.get("assets")
    if isinstance(assets, list) and assets and isinstance(assets[0], dict):
        return assets[0]
    return None


def parse_manifest(data, platform: str = PLATFORM) -> dict:
    """校验 app-releases schema 2 清单并抽出下载所需字段。"""
    if not isinstance(data, dict):
        raise UpdateError("更新清单格式不对（不是 JSON 对象）")
    try:
        schema = int(data.get("schema") or 1)
    except (TypeError, ValueError):
        schema = 1
    if schema > 2:
        raise UpdateError("更新清单版本过新（schema %s），请手动下载" % schema)
    version = str(data.get("version") or "").strip()
    if not version_parts(version):
        raise UpdateError("更新清单缺少可识别的版本号")
    asset = _pick_asset(data, platform)
    if asset is None:
        raise UpdateError("更新清单里没有 %s 的下载地址" % platform)
    url = str(asset.get("url") or asset.get("browser_download_url") or "").strip()
    if not url.startswith("https://"):
        raise UpdateError("下载地址不是 https，已拒绝")
    try:
        size = int(asset.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0 or size > MAX_ZIP_BYTES:
        raise UpdateError("更新包大小异常：%s 字节" % asset.get("size"))
    sha = _norm_sha(asset.get("sha256") or asset.get("digest"))
    if not sha:
        raise UpdateError("更新清单缺少合法的 sha256，无法校验")
    return {"version": version, "notes": str(data.get("notes") or ""),
            "pub_date": str(data.get("pub_date") or ""), "url": url,
            "size": size, "sha256": sha}


# ============================================================
# 二、网络：清单与安装包
# ============================================================
def _open(url: str, timeout: int):
    """唯一的网络出口（测试 patch 这里，不碰真实网络）。"""
    req = urllib.request.Request(
        url, headers={"User-Agent": "DufsGui-updater",
                      "Cache-Control": "no-cache"})
    return urllib.request.urlopen(req, timeout=timeout)


def fetch_manifest(url: str = MANIFEST_URL, timeout: int = 15) -> dict:
    """拉清单；末尾附加时间戳绕开 CDN 缓存。"""
    sep = "&" if "?" in url else "?"
    target = "%s%st=%d" % (url, sep, int(time.time()))
    try:
        with _open(target, timeout) as resp:
            raw = resp.read(256 * 1024)
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("连不上更新服务器：%s" % exc) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("更新清单不是合法 JSON：%s" % exc) from exc
    return parse_manifest(data)


def download(info: dict, dest: str, progress=None,
             cancelled=None, timeout: int = 30) -> str:
    """边下边算 sha256，下完校验大小与摘要。"""
    total = int(info.get("size") or 0)
    try:
        resp = _open(info["url"], timeout)
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("下载失败：%s" % exc) from exc
    digest, done = hashlib.sha256(), 0
    try:
        with resp, open(dest, "wb") as out:
            while True:
                if cancelled is not None and cancelled():
                    raise UpdateCancelled("已取消下载")
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_ZIP_BYTES:
                    raise UpdateError("更新包超过大小上限，已中止")
                digest.update(chunk)
                out.write(chunk)
                if progress is not None:
                    progress(done, total)
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("下载中断：%s" % exc) from exc
    if done != total:
        raise UpdateError("下载不完整：%d/%d 字节" % (done, total))
    if digest.hexdigest() != info["sha256"]:
        raise UpdateError("校验失败：更新包与清单不一致，已丢弃")
    return dest


# ============================================================
# 三、解压（zip-slip 防护）、产物识别与暂存目录
# ============================================================
def _safe_parts(name: str) -> list[str]:
    """把 zip 成员名拆成安全分段；绝对路径 / 盘符 / .. 一律拒绝。"""
    text = str(name).replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise UpdateError("更新包里有非法路径：%s" % name)
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UpdateError("更新包里有非法路径：%s" % name)
    return parts


def extract_zip(zip_path: str, dest: str) -> str:
    """逐块解压到 dest（不用 extractall，它不做路径校验）。"""
    os.makedirs(dest, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for item in zf.infolist():
                parts = _safe_parts(item.filename)
                if not parts:
                    continue
                target = os.path.join(dest, *parts)
                if item.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(item) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, _CHUNK)
    except zipfile.BadZipFile as exc:
        raise UpdateError("更新包不是有效的 zip：%s" % exc) from exc
    return dest


def _is_app_exe(name: str) -> bool:
    low = name.lower()
    return low.startswith("dufsgui") and low.endswith(".exe") \
        and "-debug" not in low


def find_staging_exe(root: str) -> str:
    """在解压根找主程序 exe；允许 zip 多包一层目录。"""
    candidates = []
    for base in [root] + sorted(
            os.path.join(root, name) for name in os.listdir(root)):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            path = os.path.join(base, name)
            if os.path.isfile(path) and _is_app_exe(name):
                candidates.append(path)
    preferred = [p for p in candidates
                 if os.path.basename(p).lower() == "dufsgui.exe"]
    if preferred:
        return preferred[0]
    if candidates:
        return candidates[0]
    raise UpdateError("更新包里没有 DufsGui 可执行文件")


def find_staging_root(root: str) -> str:
    """返回 exe 所在目录（onedir 时该目录同时含 _internal）。"""
    exe = find_staging_exe(root)
    return os.path.dirname(exe)


def prepare_staging(zip_path: str, workdir: str) -> str:
    """解压到 workdir/staging 并返回 exe 所在目录。"""
    staging = os.path.join(workdir, "staging")
    if os.path.isdir(staging):
        shutil.rmtree(staging, ignore_errors=True)
    extract_zip(zip_path, staging)
    return find_staging_root(staging)


def ensure_update_dir(app_dir: str) -> str:
    """确认程序目录可写（要原地替换 exe），返回 update 工作目录。"""
    workdir = os.path.join(app_dir, "update")
    probe = os.path.join(workdir, ".write-probe")
    try:
        os.makedirs(workdir, exist_ok=True)
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("程序目录不可写（可能装在 Program Files）：%s" % exc) from exc
    return workdir


def running_from_install() -> bool:
    """是否打包运行态（有 exe 与 _MEIPASS）：源码运行不支持原地更新。"""
    return bool(getattr(sys, "frozen", False)) and bool(getattr(sys, "_MEIPASS", None))


def install_dir() -> str:
    """当前 exe 所在目录（打包更新只对安装目录原地替换）。"""
    return os.path.dirname(os.path.abspath(sys.executable))


# ============================================================
# 四、替换脚本（PowerShell：本进程退出后才动手）
# ============================================================
# 顺序：等旧进程退出 → 独占打开 exe 确认无人占用 → 备份旧 exe/_internal →
# 新文件就位 → 启动并观察 1.5s → 失败按相反顺序回滚并启动旧版。
_APPLY_SCRIPT = r"""# 由 DufsGui 生成（每次更新重写）
# 顺序：等旧进程退出 → 换 exe/_internal → 启动自检 → 失败回滚
$ErrorActionPreference = 'Stop'
$AppDir = __APP_DIR__
$Exe = __EXE__
$OldExe = __OLD_EXE__
$Staging = __STAGING__
$StagingExe = __STAGING_EXE__
$Version = __VERSION__
$Internal = Join-Path $AppDir '_internal'
$NewInternal = Join-Path $Staging '_internal'
$HasInternal = Test-Path -LiteralPath $NewInternal
$ExeOld = $OldExe + '.old'
$OldExeName = [System.IO.Path]::GetFileName($OldExe)
$InternalOld = Join-Path $AppDir '_internal.old'
$LogDir = Join-Path $AppDir 'update'
$LogFile = Join-Path $LogDir 'apply.log'

function Write-Log([string]$msg) {
    try {
        Add-Content -LiteralPath $LogFile -Encoding UTF8 -Value (
            "[{0}] {1}" -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $msg)
    } catch { }
}

function Clear-Temp {
    Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $LogDir 'update.zip') -Force -ErrorAction SilentlyContinue
}

function Restore-Old {
    if ($script:newExePlaced) {
        Remove-Item -LiteralPath $Exe -Force -ErrorAction SilentlyContinue
        $script:newExePlaced = $false
    }
    if ($script:newInternalPlaced) {
        if (Test-Path -LiteralPath $Internal) {
            Remove-Item -LiteralPath $Internal -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath $InternalOld) {
            Rename-Item -LiteralPath $InternalOld -NewName '_internal'
        }
        $script:newInternalPlaced = $false
    }
    if (Test-Path -LiteralPath $ExeOld) {
        if (Test-Path -LiteralPath $OldExe) {
            Remove-Item -LiteralPath $OldExe -Force -ErrorAction SilentlyContinue
        }
        Rename-Item -LiteralPath $ExeOld -NewName $OldExeName
    }
}

$script:newExePlaced = $false
$script:newInternalPlaced = $false
$mutex = New-Object System.Threading.Mutex($false, 'Local\DufsGui.UpdateApply')
$locked = $false
try { $locked = $mutex.WaitOne(30000) } catch [System.Threading.AbandonedMutexException] { $locked = $true }
if (-not $locked) { Write-Log '另一个更新进程还没结束，本次放弃（文件未改动）'; exit 2 }
Write-Log ("开始更新到 {0}：{1}" -f $Version, $AppDir)

# 1) 等旧进程退出：它加载着 exe / _internal 里的 DLL，不退出就没法换
$deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $deadline) {
    if (-not (Get-Process -Id __OLD_PID__ -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 200
}
if (Get-Process -Id __OLD_PID__ -ErrorAction SilentlyContinue) {
    Write-Log ('旧进程 {0} 没有退出，放弃（文件未改动）' -f __OLD_PID__)
    Clear-Temp
    exit 3
}

# 2) exe 能被独占打开 = 没有别的实例还占着它
$deadline = (Get-Date).AddSeconds(15)
while ($true) {
    try {
        $fs = [System.IO.File]::Open(
            $OldExe, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        $fs.Close()
        break
    } catch {
        if ((Get-Date) -gt $deadline) {
            Write-Log 'exe 仍被占用（可能还有另一份实例在跑），放弃（文件未改动）'
            Clear-Temp
            exit 4
        }
        Start-Sleep -Milliseconds 250
    }
}

# 3) 清掉上次中断留下的旧备份
if (Test-Path -LiteralPath $ExeOld) { Remove-Item -LiteralPath $ExeOld -Force }
if (Test-Path -LiteralPath $InternalOld) {
    Remove-Item -LiteralPath $InternalOld -Recurse -Force -ErrorAction SilentlyContinue
}

# 4) 备份旧文件、新文件就位（同一分区内 rename，不搬数据）
try {
    if ($HasInternal) {
        if (Test-Path -LiteralPath $Internal) {
            Rename-Item -LiteralPath $Internal -NewName '_internal.old'
        }
        Move-Item -LiteralPath $NewInternal -Destination $Internal
        $script:newInternalPlaced = $true
    }
    Rename-Item -LiteralPath $OldExe -NewName $ExeOldName
    Move-Item -LiteralPath $StagingExe -Destination $Exe
    $script:newExePlaced = $true
} catch {
    Write-Log ('换文件失败：{0}' -f $_.Exception.Message)
    Restore-Old
    Start-Process -FilePath $Exe -WorkingDirectory $AppDir -ErrorAction SilentlyContinue | Out-Null
    Clear-Temp
    exit 5
}

# 5) 启动并观察 1.5s：新版起不来就回滚，别让用户既没新版也没旧版
try {
    $proc = Start-Process -FilePath $Exe -WorkingDirectory $AppDir -PassThru
} catch {
    Write-Log ('新版本无法启动：{0}，回滚' -f $_.Exception.Message)
    Restore-Old
    Start-Process -FilePath $Exe -WorkingDirectory $AppDir -ErrorAction SilentlyContinue | Out-Null
    Clear-Temp
    exit 6
}
Start-Sleep -Milliseconds 1500
$proc.Refresh()
if ($proc.HasExited) {
    Write-Log ('新版本启动后立即退出（ExitCode={0}），回滚' -f $proc.ExitCode)
    Restore-Old
    Start-Process -FilePath $Exe -WorkingDirectory $AppDir -ErrorAction SilentlyContinue | Out-Null
    Clear-Temp
    exit 7
}

# 6) 成功：清掉旧文件、暂存目录与下载包
Remove-Item -LiteralPath $InternalOld -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $ExeOld -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $LogDir 'update.zip') -Force -ErrorAction SilentlyContinue
Write-Log ('更新完成：{0}，新进程 PID {1}' -f $Version, $proc.Id)
exit 0
"""


def _psq(text: str) -> str:
    """PowerShell 单引号字符串：内部单引号写两遍。"""
    return "'" + str(text).replace("'", "''") + "'"


def build_apply_script(app_dir: str, staging: str, pid: int,
                       version: str, exe_path: str | None = None,
                       staging_exe: str | None = None) -> str:
    """生成替换脚本正文（纯字符串，便于单测逐行断言）。"""
    old_exe = os.path.abspath(exe_path or sys.executable)
    stage_exe = staging_exe or find_staging_exe(staging)
    # 安装后的文件名跟随更新包内的 exe 名：老版本带版本的 exe 升级后自动收敛为 DufsGui.exe
    exe = os.path.join(app_dir, os.path.basename(stage_exe))
    text = _APPLY_SCRIPT.replace("__APP_DIR__", _psq(app_dir))
    text = text.replace("__EXE__", _psq(exe))
    text = text.replace("__OLD_EXE__", _psq(old_exe))
    text = text.replace("__STAGING__", _psq(staging))
    text = text.replace("__STAGING_EXE__", _psq(stage_exe))
    text = text.replace("__VERSION__", _psq(version))
    return text.replace("__OLD_PID__", str(int(pid)))


def apply(app_dir: str, staging: str, pid: int, version: str,
          exe_path: str | None = None) -> str:
    """写好替换脚本并拉起；返回脚本路径。调用方随后应立即退出本进程。

    脚本必须带 UTF-8 BOM 落盘：Windows PowerShell 5.1 读无 BOM 的 .ps1
    会按系统代码页解码，中文注释/日志直接变乱码甚至语法错误。
    只能用 CREATE_NO_WINDOW，不能用 DETACHED_PROCESS（后者下 powershell 可能
    退出码 0 却一行脚本都没执行）。
    """
    exe = exe_path or os.path.abspath(sys.executable)
    script = os.path.join(app_dir, "update", "apply.ps1")
    os.makedirs(os.path.dirname(script), exist_ok=True)
    with open(script, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(build_apply_script(app_dir, staging, pid, version, exe_path=exe))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-File", script],
        cwd=app_dir, creationflags=flags, close_fds=True)
    return script


# ============================================================
# 五、发布清单生成与 CLI 检查
# ============================================================
def make_manifest(version: str, zip_path: str, notes: str = "",
                  pub_date: str | None = None, url: str | None = None,
                  asset_name: str | None = None) -> dict:
    """生成 app-releases schema 2 的 latest.json 对象。"""
    if not version_parts(version):
        raise UpdateError("版本号格式非法：%r" % (version,))
    path = Path(zip_path)
    if not path.is_file():
        raise UpdateError("更新包不存在：%s" % zip_path)
    size = path.stat().st_size
    if size <= 0 or size > MAX_ZIP_BYTES:
        raise UpdateError("更新包大小异常：%d 字节" % size)
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            digest.update(chunk)
    asset = asset_name or DEFAULT_ASSET.format(version=version)
    download_url = url or RELEASE_URL.format(version=version, asset=asset)
    if not download_url.startswith("https://"):
        raise UpdateError("下载地址不是 https：%s" % download_url)
    when = pub_date or datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "schema": 2,
        "app": "dufs-gui",
        "version": version,
        "notes": notes,
        "pub_date": when,
        "platforms": {
            PLATFORM: {
                "url": download_url,
                "size": size,
                "sha256": digest.hexdigest(),
            },
        },
    }


def check_update_cli(current: str = APP_VERSION, fetch=None,
                     out=print) -> int:
    """只读检查更新：0=最新 3=有新版 1=失败（与现有应用约定一致）。"""
    if fetch is None:
        fetch = fetch_manifest
    try:
        info = fetch()
    except UpdateError as exc:
        out("检查更新失败：%s" % exc)
        out("可手动下载：%s" % RELEASES_URL)
        return 1
    except Exception as exc:  # noqa: BLE001
        out("检查更新失败：%s" % exc)
        out("可手动下载：%s" % RELEASES_URL)
        return 1
    out("Dufs GUI 当前 v%s，最新 v%s" % (current, info["version"]))
    if not is_newer(info["version"], current):
        out("已是最新版本。")
        return 0
    out("发现新版本 v%s（%s）" % (info["version"], human_size(info["size"])))
    notes = " ".join(str(info.get("notes") or "").split())
    if notes:
        out("更新说明：%s" % notes)
    out("下载地址：%s" % info["url"])
    return 3
