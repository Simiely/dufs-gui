---
id: howto.headless-gui-walkthrough
title: 技能：无可见 GUI 的桌面程序走查与验收
summary: 在不能启动可见窗口、操作鼠标键盘或截图的约束下，用静态读码、隐藏 Tk 自动化、单测、真实 dufs 探针、冷进程基准与冻结 exe 自检验证桌面程序。
type: how-to
kind: note
status: active
owner: "@simiely"
topics: [development]
source_type: doc
source: docs/walkthrough/report.md
last_reviewed: 2026-12-23
related: []
---

# 技能：无可见 GUI 的桌面程序走查与验收

**适用场景**：用户要求不启动可见程序、不操作鼠标键盘、不截图，但仍要确认桌面 GUI（本项目为 Python 经典 tk）的功能、交互、回归与打包产物。

## 步骤

1. **先定基线与范围**：读 `docs/walkthrough/capabilities.md`、`scenarios.md` 与 `report.md`，按 C-ID/S-ID 固定走查范围；任何素材里出现的能力必须在能力清单中，不凭印象加功能。
2. **静态读码取证**：逐个能力对着真源模块读代码，记下入口、状态字段、事件/快照流与关闭清理路径；用 `python -m pyflakes app.py ui core tests tools/gui_smoke.py` 和 AST 符号扫描（查未引用函数/类/常量）扫死代码；扫描结果必须人工确认测试入口与 Tk 钩子不是死代码。
3. **隐藏 Tk 自动化**：用 `tk.Tk()` 后 `withdraw()` 或在现有 `tests/test_app.py`/`tests/test_ui_theme.py` 的隐藏 Tk 用例中断言控件树、状态、清理、日志标签与焦点；不把真实像素观感写成已验证。
4. **核心逻辑单测优先**：`tests/test_core.py`、`test_service.py`、`test_downloads.py`、`test_config_migration.py` 等不依赖 Tk 的用例覆盖状态机、取消、事件总线、访问日志解析和旧配置兼容；先跑定向测试再跑 `python -m unittest discover -s tests`。
5. **真实外部链路探针**：涉及 dufs 时用 `bin/dufs.exe` 临时目录 + `Service` 或直连 `http.client` 发真实 `GET`/`PUT`/`PATCH`/`?zip`/目录页请求，观察真实 stdout 访问日志时序后再实现解析规则；不要凭文档猜日志格式。
6. **冷进程性能对比**：用子进程多次冷启动测量窗口构建/控件构建/弹窗打开耗时，报告中位数与样本数，不给单次数字；对比带旧实现或极简基线时把脚本与原始结果留在工作区，不冒充线上数据。
7. **打包产物自检**：PyInstaller 单文件构建后运行 `DufsGui-vX.exe --selftest`，生成 `BUILD-INFO.txt` 与 `SHA256SUMS`；确认测试/检查与 `git status` 干净后再交付。
8. **如实收尾**：把可复现的残留风险写明（未启动可见 GUI 的像素观感/配色、真实滚轮键盘手感、dufs 上游限制等），给出用户自测清单；发现问题先按严重度分级修复，再回归全量门禁。

## 验证

- `python -m unittest discover -s tests`：当前基线 300 项通过（skipped=1）。
- `python -m pyflakes app.py ui core tests tools/gui_smoke.py`：0 告警。
- `python tools/repo-kit/check_repo.py --root .`、`python tools/repo-kit/generate.py --root . --check`、`pwsh tools/update-repo-kit.ps1 -Check` 全 PASS。
- 冻结 exe：`dist/DufsGui-v1.8.13.exe --selftest` 退出码 0（版本随发布更新）。

## 失败恢复与边界

- 若隐藏 Tk 测试受 Display/Tk 环境影响，优先退到无 Tk 单测 + 静态读码，并把 GUI 观感列为残留风险，不谎称已真机验证。
- `tools/gui_smoke.py` 会打开可见窗口并置顶，在「不启动可见程序」约束下不运行它，改用隐藏 Tk 用例。
- 真实 dufs 探针必须使用临时目录与独立端口，并在结束时终止子进程；端口占用导致失败先查明占用者，不把别人的监听当成就绪。
