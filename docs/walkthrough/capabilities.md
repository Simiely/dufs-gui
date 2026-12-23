---
id: report.walkthrough-capabilities
title: 场景走查 · 能力清单（走查基线）
summary: 按代码实盘点 Dufs GUI 的真实能力，作为走查素材的唯一事实来源（C-ID）。
type: explanation
kind: report
status: active
owner: "@simiely"
topics: [development]
source_type: doc
source: CHANGELOG.md
last_reviewed: 2026-12-23
related: []
---

# 能力清单（C-ID）

> 走查素材（scenarios.md）只能引用本清单里的能力；素材里出现清单外功能 = 素材错误。
> 本版按 v1.8.4 固定深色经典 tk 重构后的代码实盘；已删除的圆角卡片、二维码、ttk 主题不再列为能力。

| C-ID | 能力 | 事实来源 | 关键约束 |
|---|---|---|---|
| C-01 | 单实例互斥与启动兜底 | `main.py`、`core/single_instance.py`、`core/crashlog.py` | 第二实例直接退出；未捕获回调异常写崩溃报告 |
| C-02 | 共享目录选择与打开 | `app.py`、`ui/layout.py` | 输入框/浏览按钮/打开目录；路径为空校验拦截 |
| C-03 | 网卡枚举与主窗口选择模型 | `core/netif.py`、`ui/bindlist.py`、`app.py` | 默认回环或首个可绑定；主窗口用 headless 模型 |
| C-04 | 网卡勾选弹窗 | `ui/dialogs.py`、`ui/bindlist.py` | 打开即刷新；新增/移除计数；空态不可确定；>20 行或超高才滚动；长文本按实测字体省略并悬停提示；滚轮覆盖行/复选框/标签，方向键跳过不可绑定行移动焦点并滚动+高亮，空格勾选、Tab 进出 |
| C-05 | 通配地址互斥 | `ui/bindlist.py` | 选 0.0.0.0 清其他，选其他清 0.0.0.0 |
| C-06 | 端口校验与空闲检测 | `core/config.py`、`app.py` | 1–65535；检测端口占用并建议可用端口 |
| C-07 | 地址预览与行内动作 | `ui/addrlist.py`、`app.py` | 最多显示 3 行 + 溢出提示；打开/复制；未运行打开提示先开启；运行中失败地址打开提示该地址未运行并查失败详情 |
| C-08 | 配置读写、迁移与坏文件备份 | `core/config.py` | 默认值/旧版迁移/过高版本拒绝；坏 JSON 备份后回默认；历史 profiles/current 字段移除并清理，缺 current_config 时迁出当前选中方案 |
| C-09 | 当前配置自动保存 | `app.py`、`core/config.py`、`ui/layout.py` | 启动成功或退出时保存当前表单到 current_config；界面无方案列表/保存/删除 |
| C-10 | 高级设置弹窗骨架 | `ui/advanced.py` | 16px 外边距、卡片分组、可滚动、固定深色、统一关闭清理 |
| C-11 | 网页外观（标题 / 图标） | `app.py`、`ui/advanced.py` | 标题最长 48 字符；只改网页标签不改窗口标题；图标限 .ico/留空默认 |
| C-12 | 网页端能力 | `core/config.py`、`ui/advanced.py` | 上传/删除/搜索/打包/符号链接/CORS/美化界面；隐藏规则/渲染模式已移除 |
| C-13 | 下载/上传完成日志 | `core/downloads.py`、`core/service.py`、`app.py`、`ui/layout.py` | 解析成功的 GET 文件/`?zip` 与 PUT/PATCH 上传日志，分别输出下载/上传完成、当前无下载/上传、还有 N 个在下载/上传；下载蓝色、上传绿色；成功目录页/静态资源/hash/search GET 原始行隐藏，失败请求保留；非字节级完成校验 |
| C-14 | HTTPS 与访问口令 | `core/config.py`、`ui/advanced.py` | 证书/私钥同时有效才启用 HTTPS；口令参数日志脱敏 |
| C-15 | 网页皮肤与 dufs 程序 | `app.py`、`core/dufsbin.py`、`core/webtweak.py`、`core/service.py`、`core/launch.py` | 校验 assets 与文件校验和；dufs 路径选择同步/异步接管 |
| C-16 | 启动前纯校验与提交 | `core/config.py`、`app.py` | UI 线程只做内存校验与提交命令，不做网络/磁盘重活 |
| C-17 | 启停状态机与协作取消 | `core/service.py`、`app.py` | 启动/停止/重试可协作取消；单调时钟截止；UI 展示 pending |
| C-18 | 多地址并行启动与健康检查 | `core/service.py`、`core/launch.py` | 多地址并行、逐地址状态、部分失败降级/失败详情 |
| C-19 | 服务状态卡与失败详情 | `ui/layout.py`、`app.py`、`core/service.py` | 状态灯/文字/失败摘要；详情 3–6 行可展开收起 |
| C-20 | 运行日志区 | `ui/layout.py`、`app.py` | 批处理追加、含下载完成提示、最多 2000 行、向上翻不强制滚底、复制/清空/导出 |
| C-21 | 关闭与收尾 | `app.py`、`core/service.py` | 运行中确认；优雅关闭服务并落盘；销毁取消 Tk 回调 |
| C-22 | 固定深色主题与自绘控件 | `ui/theme.py`、`ui/widgets.py` | 禁止 ttk/系统 messagebox；FlatButton/Checkbutton/Scrollbar 全深色 |
| C-23 | 自绘深色对话框 | `ui/dialogs.py` | 输入/确认/提示/警告/错误；Esc 取消/Return 确认；主按钮加粗 |
| C-24 | 主界面布局 | `ui/layout.py` | 960×720、两栏 5:6、五卡片（配置方案卡已移除）、内边距与旧版一致；路径卡窄宽自适应文案 |
| C-25 | 口令脱敏与本地边界 | `core/config.py`、`core/service.py` | 命令行日志隐藏口令；默认仅本机回环预览 |
| C-26 | 服务层故障隔离与终态 | `core/service.py` | 单工作线程所有权；事件级/外层异常隔离；致命错误进入明确终态 |
| C-27 | 真实进程测试与打包自检 | `tests/test_real_dufs.py`、`DufsGui.spec`、`tools/gui_selftest.py` | 真实 dufs 启停/健康；exe `--selftest` 验证内置资源 |
| C-28 | 保存/导出/资源错误提示 | `app.py`、`ui/dialogs.py` | 保存失败、导出失败、目录缺失、皮肤/图标无效等给出可读提示 |
| C-29 | 界面事件泵异常隔离与自续订 | `app.py` | 控制/日志双通道；单条事件或刷新异常写日志与崩溃报告，轮询必续订 |
| C-30 | 弹窗与窗口生命周期清理 | `ui/advanced.py`、`app.py`、`ui/dialogs.py` | 关闭按钮走统一清理，移除配置控件引用，取消 after/after_idle 回调 |
| C-31 | 在线更新 | `core/updater.py`、`app.py`、`main.py`、`ui/layout.py`、`tools/make_manifest.py`、`.github/workflows/release.yml` | 主界面「检查更新」后台读 app-releases schema 2 清单、校验 sha256/大小、安全解压，PowerShell 等旧 PID 退出后替换当前 exe 与 `_internal` 并重启，失败回滚；启动不联网；源码运行不支持；`--check-update` 只读检查 |
