# AGENTS.md · dufs-gui 项目规则

> 📌 **文档基线**：2026-12-28 —— 程序名去版本、标题栏显示版本、在线更新文件名迁移（v1.8.17）
> 更新文档/代码后请更新此行（日期 + 新 commit hash），并在 CHANGELOG 追加版本
>
> 本文件由 `tools/repo-kit/generate.py` 从 [`schema/agents.template.md`](schema/agents.template.md)
> 生成，**不要直接改这里**；改规则请改模板后跑 `python tools/repo-kit/generate.py --root . --write`。

本仓库是 **Dufs GUI**：给命令行工具 dufs 套一个 Windows 桌面外壳。回答相关问题前先读这份，
再读 [docs/index.md](docs/index.md)。

## 技术栈

- Python **3.9+**（打包推荐官方 CPython **3.12.x**；本机验证 **3.14.6**），仅标准库：tkinter（经典 tk 控件，不使用 ttk）
- 打包：PyInstaller **6.22.3**（钉在 `requirements.txt`，不要自动升级）
- 被封装对象：**dufs**（Rust 单文件服务器，以子进程方式拉起），版本固定 `v0.47.0`
- 网卡枚举：ctypes 调 Windows `GetAdaptersAddresses`，零第三方依赖，不解析本地化 `ipconfig`
- 网页皮肤：dufs 官方 assets v0.47.0 + CSS 覆盖层，零框架零 CDN

## 关键坑（改代码前必读）

1. **spec 里没有 `OS` 全局变量**。PyInstaller 只注入 `DISTPATH / HOMEPATH / SPEC / SPECPATH /
   specnm / workpath / WARNFILE`；判断系统必须 `import os` 后用 `os.name`。
   → [详情](docs/问题记录/问题：spec文件里OS变量未定义导致打包中断.md)
2. **`.bat` 必须存 GBK 或纯 ASCII**。中文 cmd 按 GBK 读批处理，UTF-8 中文会被当命令执行。
   → [详情](docs/问题记录/问题：UTF-8编码的中文bat被cmd当成命令执行.md)
3. **`--assets` 目录必须含 `index.html`**。dufs `sanitize_assets_path` 会 `bail!`；缺 css/js 可回退，缺 html 不行。
   → [详情](docs/问题记录/问题：dufs因assets目录缺少index.html拒绝启动.md)
4. **Windows 上必须清理子进程的 DLL 搜索路径**。bootloader 的 `SetDllDirectoryW` 会被子进程继承；
   `Popen` 前调 `SetDllDirectoryW(None)` 并从 PATH 剔除 `_MEIPASS`。
   → [详情](docs/问题记录/问题：子进程继承DLL搜索路径导致dufs无法启动.md)
5. **主界面固定用经典 tk + 自绘平面控件，不要引入 ttk / 系统 messagebox**。主题与控件在
   `ui/theme.py`（`DARK/SPACE/fonts()`）与 `ui/widgets.py`（`FlatButton/FlatCheckbutton/FlatScrollbar`）；
   自绘 PhotoImage 必须长期持有引用。→ 历史坑：
   [ttk 深色问题](docs/问题记录/问题：ttk下拉列表与复选框在深色下不可见.md)（该实现已废弃）。
6. **模态弹窗只能有一个关闭清理入口，动态行控件创建即登记**。底部按钮与标题栏协议都走 `on_close`，
   否则 `adv_win` 残留、`config_widgets` 每次开关 +7；网卡列表 `set_items()` 必须把行字典 append 到
   `_rows`，否则刷新不销毁旧行。→ [详情](docs/问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md)
7. **网页皮肤必须用官方 assets，不要自造前端**。手写 html/js 等于猜 dufs 内部契约，结果是全功能失效且不报错。
   升级 dufs 后跑 `python tools/fetch_skin.py <版本>`。
8. **长文本宽度按真实字体测量，不要按字符数估算**。`ui/theme.py` 的 `font_object/ellipsize_with`
   用于网卡弹窗标题与行省略；超长名称省略后悬停 `_RowTip` 显示完整值。
9. **网卡多选不要改回下拉单选**。UI 定稿是「查看网卡」模态弹窗（`ui/bindlist.py` 紧凑模式），
   ≤20 行一次显示、超出滚动；滚轮必须绑到行/复选框/标签（Canvas create_window 的行事件不冒泡到 Canvas），
   方向键在可绑定行间移动焦点并滚动高亮，空格勾选、Tab 进出；点击行/复选框同步焦点；刷新保留仍存在勾选并显示新增/移除计数。
   事件泵轮询必须 `finally` 自续订、单事件异常隔离（见 [队列轮询异常坑](docs/问题记录/问题：队列轮询里的异常让界面永久停摆.md)）；
   列表行级事件绑定见 [滚轮/方向键坑](docs/问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md)。
10. **不要把多地址改回单进程 `-b a,b`**。任一地址端口被占会让整进程失败；现方案是每地址一个进程 +
    同一 Job Object，实现单地址失败隔离。运行中调整网卡走 `Service.request_rebind` 增量增删差异地址
    （`InstanceManager.add_binds` / `remove_binds`），不要退化成全量停止再启动，避免中断未变化地址的连接。
11. **网卡排序只改 `core/netif.py`**。顺序：物理 IPv4（有线优先、私有网段优先）→ 其他 IPv4 →
    IPv6 → 不可用 → `0.0.0.0` → 回环（永远最后）。
12. **网页标题/favicon 只能改运行时副本**。`assets/` 由 `tools/fetch_skin.py` 覆盖生成，直接改会被冲掉；
    启动时复制到 `%APPDATA%\DufsGui\webui` 再注入（`core/webtweak.py`）。GUI 窗口标题固定「Dufs GUI」。
13. **网页顶栏是满宽 sticky bar，不要加 `max-width`**。要与 `.main` 的 1280px 容器共用左边线，
    只能改 `.head` 的左右 padding；≤640px 必须显式补 12px。
14. **主窗默认尺寸 = `minsize` 960×720**，两栏 5:6、五卡片，先 `minsize` 后 `geometry`。
    高级弹窗保持 16px 内外边距与固定底栏；界面已移除二维码、圆角卡片、配置方案以及「文件与渲染」「运行日志」高级设置，不要在文档/素材中复活。
15. **下载/上传完成日志按 dufs 访问日志生成，不要冒充字节级完成检测**。dufs 0.47 只在开始响应时写一行访问日志，
    不提供字节数/完成事件/实时连接数；`core/downloads.py` 从成功的 GET 文件/`?zip` 与 PUT/PATCH 文件访问日志分别生成
    「下载完成 / 上传完成：路径（来自 IP） · 当前无下载/上传 / 还有 N 个在下载/上传」，并在文档中如实注明限制。
    日志配色由 `ui/layout.py` 的 `download`（`DARK["accent"]`）/`upload`（`DARK["ok"]`）标签与 `app.py::_log_line_tag` 控制。
    未转成下载提示的成功 GET 原始访问行（目录页/静态资源/hash/search）应隐藏，避免刷屏；失败请求（4xx/5xx）保留。
- **在线更新**（`core/updater.py`、`app.py`、`.github/workflows/release.yml`、`tools/make_manifest.py`）：清单只读
  app-releases 的 `dufs-gui/latest.json`（schema 2），资产放本仓库 Release；启动不自动联网，后台线程完成拉取/校验/
  下载，PowerShell 等旧进程退出后替换当前 exe 与 `_internal`，失败回滚；UI 线程禁止网络/文件 I/O。
- **发布兜底**：CI 的 build-check 与 release 固定 Python 3.12（Tk 8.6）；`--selftest` 在冻结态缺 `_tcl_data`/`_tk_data`
  必须输出 `SELFTEST-FAIL` 并非零退出，禁止只打印「缺失」仍返回 `SELFTEST-OK` 把无法启动的残包发出去。
- **Tcl/Tk 数据裁剪**：规则唯一来源是 `tools/tk_trim.py`（`DufsGui.spec` 在 `Analysis` 后调用），去掉 tzdata、
  非中英文消息目录、非核心编码与 tcltest；改规则必须同步单测，并用裁剪后的 `_tcl_data`/`_tk_data` 做隐藏 Tk 冒烟
  （中文读写、`cp936` 文件往返、文件对话框脚本），不能只看 `--selftest`。

## 约定

- UI 文案、代码注释、docstring 一律中文
- 界面**固定深色**（`ui/theme.py`），不新增浅色分支或主题开关；原生 tk 控件必须显式配色
- 视觉按 `DARK` / `SPACE` / `fonts()` token：8pt 栅格、控件高约 32px、平面 1px 描边；
  **`core/` 保持零 Tk 依赖；UI 线程零文件 I/O、零网络查询、零长阻塞**
- **不引入第三方 UI 库，不用 emoji 当图标**
- 无口令共享是**合法路径且完全静默**：不弹窗、不写状态栏、不打警告；只在文档里说明
- 除 PyInstaller 外**不引入第三方运行时依赖**
- `bin/dufs.exe` 不入库，用 `tools/fetch_dufs.py` 获取
- `console=False` 时异常会静默消失，任何崩溃都要被 `core/crashlog.py` 捕获落盘
- 改 `core/__init__.py` 的 `APP_VERSION` 时，**同一个 PR** 要带上 README / 本文件 / 使用指南的版本表述

## 版本管理

版本号**唯一定义在 `core/__init__.py` 的 `APP_VERSION`**，窗口标题（`Dufs GUI v<版本>`）、
Windows 文件版本资源与构建信息从它派生。**改版本只改这一处**；文档里不要写死具体版本号
（统一用 `v<版本>` 占位，当前值只放 README「版本」一节）。
**程序名固定 `DufsGui.exe`，不带版本号**（onedir 为 `dist\DufsGui\DufsGui.exe` + `_internal`，
调试版 `DufsGui-debug.exe`），版本只在窗口最上方标题栏与文件版本资源里展示。

## 常用命令

```bat
python -m pip install -r requirements.txt   :: 构建依赖（PyInstaller 6.22.3）
build.bat              :: 打正式单文件 exe（dist\DufsGui.exe）
build_debug.bat        :: 诊断版：环境体检 + 控制台 + 抓输出
run_debug.bat          :: 只运行已有 exe 并抓取全部输出
python main.py         :: 源码直接跑
python -m unittest discover -s tests   :: 跑全部测试（桩环境，无 tkinter 也能跑）
python tools/gui_smoke.py              :: 真机自检（需 tkinter；--shots DIR 顺便截图，需 Pillow）
```

文档检查（与 CI 同一套）：

```bash
python tools/repo-kit/check_repo.py --root .
python tools/repo-kit/generate.py --root . --check
pwsh tools/update-repo-kit.ps1 -Check
```

打包开关（环境变量）：`DUFS_GUI_MODE=onefile|onedir`、`DUFS_GUI_CONSOLE=1`、`DUFS_GUI_COLLECT_TK=1`。

## 当前规模

- 页面：34（critical=0）
- 按 type：explanation=29, how-to=3, reference=2
- 词表版本：2.10.0

## 边界

- 机器层只保结构、链接、生成物与真源联动；**语义真假靠人审**。
- 单实例只能挂一个共享目录（dufs 限制）；多网卡共享时每地址一个进程。
- **GUI 的视觉观感与网页皮肤的实际效果必须在真实 Windows 桌面上确认**，涉及视觉的判断以实机为准。
