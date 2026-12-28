"""Tcl/Tk 数据文件裁剪规则：只保留本应用实际需要的最小集合。

背景：PyInstaller 6.x 会把整套 Tcl/Tk 脚本库（约 930 个文件、4 MB）打进产物，
其中时区数据、非中英文消息目录与大量非核心编码在桌面 GUI 中不会用到。
onedir 发布包 1003 个文件里约 926 个是这些数据文件，裁剪后可显著减少
文件数量与体积，降低解压/拷贝/杀毒扫描成本。

保留集合的依据：
- `_tcl_data` / `_tk_data` 根目录脚本（init.tcl、tk.tcl、文件对话框等）全部保留；
- `encoding` 只保留 ascii、iso8859-1、cp1252 与中日韩 Windows 代码页
  （Windows 默认系统编码 cp936 / cp950 / cp932 / cp949 及西文兜底）；
- `msgs` 只保留 en 与中文消息目录（界面为中文，其余语言回退英文）；
- `tzdata`（609 个文件，仅 `clock format -timezone` 等少数场景使用）不随包分发；
- `tcl8` 只去掉 8.4 兼容包与测试包 tcltest，保留 msgcat 与 http 等模块。
"""

from __future__ import annotations

import os

#: `_tcl_data/encoding` 保留的编码表
KEEP_ENCODINGS = frozenset({
    "ascii.enc", "iso8859-1.enc", "cp1252.enc",
    "cp936.enc", "cp950.enc", "cp932.enc", "cp949.enc",
})

#: `_tcl_data/msgs` 保留的消息目录
KEEP_TCL_MSGS = frozenset({
    "en.msg", "zh.msg", "zh_cn.msg", "zh_hk.msg", "zh_sg.msg", "zh_tw.msg",
})

#: `_tk_data/msgs` 保留的消息目录
KEEP_TK_MSGS = frozenset({"en.msg", "zh_cn.msg"})


def keep_tcl_tk_data(dest: str) -> bool:
    """判断 PyInstaller 数据项的目标路径是否保留（`dest` 可为 / 或 \\ 分隔）。"""
    path = str(dest).replace("\\", "/").lstrip("./")
    parts = path.split("/")
    if not parts:
        return True
    root = parts[0]
    if root == "_tcl_data":
        if len(parts) >= 3 and parts[1] == "tzdata":
            return False
        if len(parts) == 3 and parts[1] == "encoding":
            return parts[2] in KEEP_ENCODINGS
        if len(parts) == 3 and parts[1] == "msgs":
            return parts[2] in KEEP_TCL_MSGS
        return True
    if root == "_tk_data":
        if len(parts) == 3 and parts[1] == "msgs":
            return parts[2] in KEEP_TK_MSGS
        return True
    if root == "tcl8":
        if len(parts) >= 2 and parts[1] == "8.4":
            return False
        if len(parts) >= 3 and parts[1] == "8.5" and parts[2].startswith("tcltest-"):
            return False
        return True
    return True


def trim_datas(datas):
    """过滤 PyInstaller TOC 数据项，返回 (保留项, 移除数量, 移除字节数)。"""
    kept = []
    removed = 0
    removed_bytes = 0
    for item in datas:
        dest, src = item[0], item[1]
        if keep_tcl_tk_data(dest):
            kept.append(item)
        else:
            removed += 1
            try:
                removed_bytes += os.path.getsize(src)
            except OSError:
                pass
    return kept, removed, removed_bytes
