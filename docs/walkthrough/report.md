---
id: report.walkthrough-20261223
title: 场景走查报告（v1.8.4–v1.8.15，第 1–11 轮）
summary: 29 条链路四轮缺陷走查（16 项：2 🔴，15 修 / 1 记录）后，第5轮移除配置方案，第6轮精简高级设置并新增下载完成日志，第7轮清理死代码，第8轮新增上传完成日志与彩色提示，第9轮隐藏成功页面 GET 日志，第10轮新增在线更新，第11轮修复发布包 Tcl/Tk 缺失并加自检硬门禁；316 项测试全绿（skipped=1）；残余风险为可见 GUI 观感待自测。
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

# 29 条链路走查报告（2026-12-23 · v1.8.4 → v1.8.15）

> 方法：场景走查 v3（能力清单 → 素材剧本 → 分级走查 → 报告 → 修复闭环 → 迭代停止）。
> 约束：遵循用户要求「不启动可见程序、不操作鼠标键盘、不截图」，本轮用**静态读码 + 隐藏 Tk（withdraw）+ 单测/脚本断言**取证；
> 涉及真实像素观感的部分记为残留风险，由用户真机自测确认，不冒充真机走查。

## 总体结论：28 条链路四轮走查后全部通顺，共 16 项（2 🔴 / 8 🟡 / 6 ⚪），15 项已修、1 项记录为已知行为

- 第 1 轮（静态 + 隐藏 Tk 自动化）：发现 W-01 ~ W-08，其中 W-01（事件泵永久停摆回归）与 W-06（网卡弹窗刷新残留旧行）为 🔴。
- 第 2 轮（修复后回归 + 探索会话复验）：受影响的 16 条链与冒烟集全绿；回归用例由 283 增至 289 项（+6）；pyflakes 0；隐藏 Tk 连续 15 次开关高级弹窗、10 次刷新网卡弹窗无引用增长/重复行。
- 第 3 轮（用户追加·静态读码 + 隐藏 Tk 边界探测）：发现 W-10 ~ W-13（均非 🔴：网卡弹窗长列表滚轮/方向键、运行中失败地址打开文案、配置失效 current、文档语义），已全部修复/纠偏；新增 2 项回归测试并扩展 1 项。
- 第 4 轮（用户要求最终再走查·定向回归 + 新改动复核）：发现 W-14 ~ W-16（方向键方向反转、行点击焦点不一致、文档选中行高亮措辞），均已修复/纠偏；全量 `291 tests OK (skipped=1)`；pyflakes 0；隐藏 Tk 复核方向键调用参数与点击焦点。
- 第 5 轮（产品裁剪）：移除配置方案功能，C-09/S-03/S-07 改写，测试 291→290 全绿。
- 第 6 轮（产品精简 + 下载日志）：移除高级设置「文件与渲染」「运行日志」两张卡片与 4 个配置字段；新增下载完成日志（`core/downloads.py`）；回归用例 290→296 全绿（skipped=1）；真实 dufs 下载链路验证日志命中「下载完成：a.txt（来自 127.0.0.1） · 当前无下载」。
- 第 7 轮（死代码清理走查）：AST/grep 扫描确认并删除无调用 `option_menu`/`text_width`/`ellipsize`/`ask_string`/`NetIf.icon`/`_KIND_ICONS`/`ip_summary`；清理无效菜单 option_add、测试空断言与使用指南/AGENTS/DEVELOPMENT 的过时说明；296 项测试保持全绿（skipped=1）。
- 第 8 轮（上传日志 + 配色）：`core/downloads.py` 同时识别成功的 PUT/PATCH 文件上传并输出「上传完成：路径（来自 IP） · 当前无上传 / 还有 N 个在上传」，下载/上传同批分别计数；日志区为下载完成行配置蓝色标签、上传完成行配置绿色标签；回归用例 296→299 全绿（skipped=1），真实 dufs 上传链路验证日志命中。
- 第 9 轮（隐藏成功原始 GET 日志）：按用户反馈，未转成下载提示的成功 GET（200/206，目录页 `GET /`、静态资源、hash/search 等）不再显示原始 dufs 访问行；4xx/5xx 失败请求仍保留；回归用例 299→300 全绿（skipped=1）。
- 第 10 轮（在线更新）：新增 `core/updater.py`（app-releases schema 2 清单、版本比较、sha256/大小校验、zip-slip 防护、onefile/onedir 定位、PowerShell 替换与回滚脚本）、主界面「检查更新」后台线程流程与 `--check-update` CLI、`tools/make_manifest.py` 与 `release.yml` 发布工作流；回归用例 300→314 全绿（skipped=1），PowerShell 脚本静态语法解析通过。
- 第 11 轮（发布包修复）：部署 GitHub Release 时发现 CI 用 Python 3.14 最新版（Tk 9.0）产出的 onedir 缺 `_tcl_data`/`_tk_data`，原 `--selftest` 只打印缺失仍退出 0；release/build-check 固定 Python 3.12（Tk 8.6），`selftest_problems` 硬校验冻结态 Tcl/Tk 数据，缺失输出 `SELFTEST-FAIL` 退出 1，并发布修复版 v1.8.15；回归用例 314→316 全绿（skipped=1）。
- 第 5 轮（用户产品裁剪，非缺陷）：按用户要求移除「配置方案」全部入口与数据字段（`profiles`/`current` 及 UI 卡片/保存/切换/删除）；旧配置载入忽略并提示、缺 `current_config` 时迁出旧当前方案；回归用例 291→290（删除 2 个方案用例、新增 1 个迁移用例），全量通过。
- 旧能力清单/剧本停留在 v1.7（含已删除的二维码、圆角、ttk 主题、旧模块），第 1 轮整体重写为 30 项能力、28 条链，第 3 轮同步更新交互与配置边界描述。

## 问题清单

| 编号 | 级别 | 问题 | 位置 | 受影响链路 | 风险分(L×I) | 影响 | 状态 |
|---|---|---|---|---|---|---|---|
| W-01 | 🔴 真缺陷 | `_drain_queues` 没有 `try/finally`，单条事件处理或渲染抛异常后不再排下一拍，界面永久停摆（旧坑在重构中回归，且旧测试未保留） | `app.py:1017-1090` | S-01,S-02,S-04,S-11,S-15,S-27 | 4×5=20 | 界面看似卡死、日志/状态不再刷新 | ✅ 已修 + 测试 |
| W-06 | 🔴 真缺陷 | 可视化 `BindCheckList.set_items()` 未把 `_make_row()` 结果加入 `_rows`：刷新时旧行不销毁，旧勾选框仍影响新索引；省略悬停/禁用也拿不到行 | `ui/bindlist.py:74-93,167-175` | S-16,S-17,S-18 | 4×3=12 | 刷新后重复行/错勾、弹窗越用越乱 | ✅ 已修 + 测试 |
| W-03 | 🟡 UX | 运行中打开高级设置时复选框未随主表单锁定（先开弹窗再启动才会锁，顺序依赖；第6轮后为 7 项） | `ui/advanced.py:287-292` | S-14,S-23 | 4×3=12 | 同一状态下控件可用性不一致 | ✅ 已修 + 测试 |
| W-02 | 🟡 UX | 高级设置「关闭」按钮直接 `win.destroy`，绕过清理：`adv_win` 一直非空、复选引用每次残留进 `config_widgets`（当时 8 项，第6轮后 7 项） | `ui/advanced.py:84-100,278-285` | S-14,S-25 | 5×2=10 | 反复开关引用增长、`_render` 操作已销毁控件 | ✅ 已修 + 测试 |
| W-04 | 🟡 UX | 高级弹窗丢失旧版 16px 内外边距：卡片贴边、底部按钮贴底，未 1:1 还原 | `ui/advanced.py:49-53,102-117,271-280` | S-23,S-26 | 5×2=10 | 视觉回归、按钮贴边 | ✅ 已修 + 测试 |
| W-07 | 🟡 UX | 删除当前方案后 `app_cfg.current` 仍指向已删名称，界面显示/保存语义残留 | `app.py:389-401` | S-03,S-07,S-20 | 3×3=9 | 当前方案悬空、下次保存写回无效 current | ✅ 已修 + 测试 |
| W-05 | 🟡 UX | 网卡弹窗宽度按字符数估算、未按真实字体测量；超长中文名不省略、无悬停完整值；说明行宽度不足 | `ui/theme.py:56-90`、`ui/bindlist.py:176-227`、`ui/dialogs.py:207-261,308-319` | S-16,S-17,S-23 | 3×2=6 | 文字被裁、列错位、窄屏溢出 | ✅ 已修 + 测试 |
| W-08 | 🟡 文档/素材错误 | 走查基线、README 与使用/知识文档仍写已删除的二维码、圆角、ttk、`core/theme.py`、`ui/dialog.py` 等 | `docs/walkthrough/*`、`README.md`、`docs/使用指南.md`、`docs/知识总结.md`、`schema/agents.template.md` | 全链路 | 2×2=4 | 误导维护与使用；版本测试拦下 README 仍写 v1.8.4 | ✅ 已重写/纠偏 |
| W-09 | ⚪ 极低 | 高级设置中非复选框字段运行中仍可改（沿旧版），与复选框锁定/「停止后生效」提示略不一致（原方案切换部分已随第5轮移除） | `ui/advanced.py`、`app.py` | S-14 | 2×2=4 | 行为符合旧版，无数据丢失 | 📌 记录为已知行为 |
| W-10 | 🟡 UX | 网卡弹窗 >20 行滚动时，滚轮只绑在 Canvas 上、行/复选框/标签盖住后滚不动；方向键未实现，焦点行无高亮（文档却声称方向键可操作） | `ui/bindlist.py:60-85,222-310` | S-16,S-17 | 4×2=8 | 长列表只能拖滚动条，键盘操作不可见 | ✅ 第3轮已修 + 测试 |
| W-11 | 🟡 UX | 运行中部分地址失败时点该行置灰「打开」，`_open_url` 只判断 URL 不在 `running_urls`，误弹「服务未运行，请先开启共享」 | `app.py:767-782` | S-05,S-09 | 3×2=6 | 提示与真实状态矛盾，误导排查 | ✅ 第3轮已修 + 测试 |
| W-12 | ⚪ 低 | 配置加载时 `current` 指向不存在方案（手改配置/旧数据）未清理也无提示，UI 空选但保存时继续写回失效 current | `core/config.py:416-422` | S-03,S-07,S-20 | 2×2=4 | 当前方案悬空，需手改配置恢复 | ✅ 第3轮已修 + 测试 |
| W-13 | ⚪ 低 | 文档/素材细节偏差：W-09 描述为「切换即落盘」、网卡弹窗未说明滚轮/焦点高亮、失败地址打开文案与方案切换保存语义未写清 | `docs/walkthrough/report.md`、`docs/使用指南.md`、`schema/agents.template.md` | 全链路 | 2×1=2 | 文档与实现不完全一致 | ✅ 第3轮已纠偏 |

> 第 5 轮产品裁剪：用户要求移除「配置方案」。W-07（删除方案 current 残留）、W-12（失效 current）与 C-09/S-03/S-07 的方案部分随功能删除而失效；历史记录保留，当前能力/剧本已改写为「当前配置自动保存」与「旧方案字段迁移」。
| W-14 | 🟡 UX | 第3轮 Canvas `<Up>/<Down>` 方向绑反：Up 向下滚、Down 向上滚 | `ui/bindlist.py:69-70,299-306` | S-16,S-17 | 3×2=6 | 键盘滚动方向与直觉相反 | ✅ 第4轮已修 + 测试 |
| W-15 | 🟡 UX | 点击列表行/复选框未移动键盘焦点，焦点高亮留在旧行，随后按空格会勾选旧行 | `ui/bindlist.py:226-232,319-342` | S-16,S-17 | 3×2=6 | 鼠标点击后键盘操作目标错位 | ✅ 第4轮已修 + 测试 |
| W-16 | ⚪ 低 | 使用指南写「选中行有背景高亮」，实现为「键盘焦点行背景高亮 + 勾选框蓝底对勾」，未区分选中与焦点 | `docs/使用指南.md:159-164` | S-16,S-26 | 2×1=2 | 文档与视觉行为不一致 | ✅ 第4轮已纠偏 |

## 28 条链路走查结果与证据

| S-ID | 结果 | 关键证据（文件:行号 / 测试） |
|---|---|---|
| S-01 | 通 | `app.py:727`、`ui/layout.py:25`、`core/service.py:188,445`、`core/launch.py:68`；`tests/test_app.py` |
| S-02 | 通 | `core/service.py:445,590`、`app.py:1017`；`tests/test_service.py` |
| S-03 | 通 | `app.py:290-295,326-342`、`core/config.py`；`tests/test_app.py::test_restore_maps_saved_config_and_preview`、`tests/test_config_migration.py` |
| S-04 | 通 | `core/service.py:472`、`core/launch.py:163`；`tests/test_service.py` |
| S-05 | 通 | `app.py:762,767-782`、`ui/addrlist.py:16,227`；`tests/test_app.py::test_copy_and_open_url`（含运行中失败地址文案） |
| S-06 | 通 | `core/config.py:250`、`app.py:202`；`tests/test_app.py` |
| S-07 | 通 | `core/config.py:402-430`；`test_legacy_profiles_removed_and_selected_profile_salvaged`、`test_legacy_profiles_salvaged_into_current_config` |
| S-08 | 通 | `app.py:720`、`core/service.py:445`、`ui/dialogs.py:171`；`tests/test_app.py` |
| S-09 | 通 | `core/launch.py:68`、`core/service.py:722`、`app.py:608`；`tests/test_service.py` |
| S-10 | 通 | `core/launch.py:60`、`core/service.py:472`、`core/dufsbin.py:62-75`；`tests/test_launch.py` |
| S-11 | 通 | `core/service.py:722`、`app.py:1017`；`tests/test_service.py` |
| S-12 | 通 | `core/service.py:632,672,690`；`tests/test_service.py` |
| S-13 | 通 | `app.py:1107`、`core/service.py:258,604`；`tests/test_app.py` |
| S-14 | 通 | `app.py:541,727,735`、`ui/advanced.py:287`；`test_advanced_close_button_cleanup_margins_and_busy_lock` |
| S-15 | 通 | `app.py:923,1051`、`core/service.py:368`；`tests/test_app.py` |
| S-16 | 通 | `app.py:746`、`ui/dialogs.py:264,354`；`tests/test_ui_theme.py` |
| S-17 | 通 | `ui/bindlist.py:74,94,167,222-342`、`ui/dialogs.py:354`；`test_bind_window_refresh_add_remove_and_empty_roundtrip` + `test_bind_rows_bind_wheel_arrow_focus_and_highlight`（含方向键方向/点击焦点断言） |
| S-18 | 通 | `app.py:433,446`、`ui/bindlist.py:74`；`tests/test_app.py` |
| S-19 | 通 | `ui/bindlist.py:152,262`；`tests/test_ui_theme.py` |
| S-20 | 通 | `core/config.py:390-466,521`、`app.py:326`；`tests/test_config_migration.py::ConfigMigrationTest` |
| S-21 | 通 | `core/config.py:164`、`core/service.py:445`、`app.py:923`；`tests/test_launch.py` |
| S-22 | 通 | `app.py:917,923,973`；`tests/test_app.py` |
| S-23 | 通 | `ui/advanced.py:119-292`、`app.py:829,911`；`tests/test_app.py::AdvancedDialogTest` |
| S-24 | 通 | `app.py:829,845`、`ui/advanced.py:58-101`；`tests/test_app.py` |
| S-25 | 通 | `ui/advanced.py:84-100`；`test_advanced_close_button_cleanup_margins_and_busy_lock` + 15 次复开脚本 |
| S-26 | 通 | `ui/layout.py:25,63-65`、`ui/widgets.py:17,93,117`；`test_layout_structure_matches_old_two_column_design`（无 cmb_profile/v_profile） |
| S-27 | 通 | `app.py:1017,1030,1051`；`test_drain_queues_isolates_handler_and_render_errors` |
| S-28 | 通 | `core/service.py`、`tests/test_real_dufs.py`、`tools/gui_selftest.py`；本轮全量测试含真实链路门禁 |

## 覆盖矩阵结论：盲区已补，无整行/整列空白

- 28 条链覆盖 9 列（正常/空态/边界/权限规则/并发/状态推进/误操作/故障注入；离线列因本机共享无离线重放，已给理由由 S-12 健康检查覆盖）。
- L4-L9 均有链：L4=S-02/11/12，L5=S-13/14/15，L7=S-19/21，L8=S-06/20/22/24，L9=S-09/10/27；新增链均为真实入口（无二维码/圆角等已删功能）。
- 修复影响链（diff → C-ID → S-ID）：S-01/02/03/07/11/14/15/16/17/18/23/24/25/26/27/28 全部重走通过。
- 第 3 轮新增映射：W-10→S-16/S-17，W-11→S-05/S-09，W-12→S-03/S-07/S-20，W-13→文档与全链路素材；定向回归覆盖 5 条受影响链 + 冒烟集。

## 时序走查 5 问

**状态机 A：启停（未启动 → 启动中 → 运行中/部分失败 → 已停止/失败）**

1. 触发者：`app._start/_stop` 提交 `request_start/request_stop`（`app.py:727,735`），服务工作线程消费命令（`core/service.py:340,358`）。
2. 校验方：UI 仅做 `validate_pure()` 内存校验（`core/config.py:250`）与 pending 锁；权威状态由服务线程快照发布（`core/service.py:413,436`），UI 不越权改状态。
3. 失败分支：`ErrorOccurred`/`StartFinished` 进入弹窗/失败详情；多地址部分失败逐地址汇总（`app.py:608`、`core/launch.py:195`）；启动失败可再次触发。
4. 超时/重入：取消令牌 + 单调时钟截止（`core/service.py:445-550`）；`_pending_start/_pending_stop` 防连点（`app.py:727-739`）；事件泵异常隔离且始终续订（`app.py:1051-1089`）。
5. 副作用：Job Object/子进程收尾（`core/service.py:590,604`）、配置保存、日志与状态行更新、UI 锁恢复（`app.py:541,573`）；关闭时优雅收尾（`app.py:1107`）。

**状态机 B：高级设置弹窗（关闭 → 打开 → 关闭/复开）**

1. 触发者：主窗按钮 → `_open_advanced`（`ui/advanced.py:16`）；关闭入口统一为标题栏 WM_DELETE 与底部关闭按钮（`ui/advanced.py:84,278,285`）。
2. 校验方：打开时若 `snap.busy/fatal` 或 pending 则禁用当前 7 个复选框（`ui/advanced.py:287`），与主表单锁定一致。
3. 失败分支：重复打开只 lift/focus；关闭时对已销毁/重复引用容错（`try` 移除 `config_widgets`）。
4. 超时/重入：关闭清理 `_adv_widgets/_adv_outer/_adv_content/_adv_canvas` 与 `btn_adv_close` 并 grab_release；复开不累积引用（15 次脚本 + 测试）。
5. 副作用：`config_widgets` 只保留主界面控件；`_render` 不再访问已销毁弹窗控件。

## 探索会话（SBTM，4 个 charter）

**Charter 1**：`Explore 高级设置/网卡弹窗 with 隐藏 Tk 反复开关与刷新 to discover 清理遗漏、引用残留与行控件重复`
- **Past**：连续开关高级弹窗并检查 `adv_win/config_widgets`；刷新网卡弹窗并检查内部子控件。
- **Results**：发现 W-02（底部关闭绕过清理导致 `adv_win` 残留、`config_widgets` 每轮 +8，第6轮后为 +7）与 W-06（可视化列表 `_rows` 未追加，旧行不销毁）。
- **Obstacles**：不能用可见窗口/截图，只能 withdraw + `update_idletasks` + 控件属性断言。
- **Outlook**：无新增清理遗漏；下一步在真实桌面上确认像素边距与悬停观感。
- **Feelings**：清理路径已由统一入口收口，信心较高。

**Charter 2**：`Explore 运行中弹窗与事件泵 with busy 快照与异常注入 to discover 锁定不一致与轮询停摆`
- **Past**：构造 busy 快照后打开高级弹窗、注入单条事件/渲染异常调用 `_drain_queues`。
- **Results**：发现 W-01（事件泵无 finally 续订，旧坑回归）、W-03（运行中打开弹窗复选框未禁用）。
- **Obstacles**：未安装可见应用自测，真实 Tk 主循环异常行为用单测模拟。
- **Outlook**：真机确认高级弹窗运行中视觉锁定与提示文案。
- **Feelings**：旧坑回归被补上自动化门禁，后续重构不再依赖记忆。

**Charter 3（第 3 轮）**：`Explore 长列表滚动/禁用态动作/异常配置 with 隐藏 Tk 事件与边界快照 to discover 行级交互遗漏与状态文案矛盾`
- **Past**：构造 22+ 行（含断开网卡）网卡弹窗检查每行事件绑定；构造运行中部分失败快照调用 `_open_url`；构造 current 指向已删方案的字典调用 `AppConfig.from_dict`。
- **Results**：发现 W-10（滚轮仅 Canvas、无方向键/焦点高亮）、W-11（失败地址误报服务未运行）、W-12（失效 current 未清理无提示）、W-13（文档表述偏差）。
- **Obstacles**：隐藏窗口无法做真实像素级滚动观感验证；滚轮/焦点用绑定检查 + `_move_focus`/`_paint_row_focus` 断言代替。
- **Outlook**：真机确认滚轮手感、焦点行高亮与提示弹窗位置；后续可补 Alt+Tab/多屏真实交互。
- **Feelings**：行级交互是最容易在“结构正确”表象下漏掉的一层，回归用例应覆盖事件绑定而不仅是布局属性。

**Charter 4（第 4 轮·终轮）**：`Explore 第3轮新增的键盘与焦点逻辑 with 隐藏 Tk 参数断言 to discover 方向反转与点击焦点脱节`
- **Past**：复核 Canvas Up/Down 绑定实现与 `_click_row`/复选框点击路径；用 mock 断言 `yview_scroll` 参数方向与 `focus_set` 调用。
- **Results**：发现 W-14（Up/Down 方向反转）、W-15（点击行不移动焦点）、W-16（使用指南选中行高亮措辞与实现不符）。
- **Obstacles**：隐藏窗口无法验证真实键盘焦点视觉与滚轮手感；用参数断言与控件状态检查替代。
- **Outlook**：真机确认 Up/Down 滚动方向、点击行焦点高亮、Tab/空格操作顺序。
- **Feelings**：新增交互必须马上补方向/焦点回归，否则“修好绑定”本身也会引入反向 bug。

## 走查验证的良好点

- 服务层单一工作线程所有权与不可变快照清晰，UI 线程零文件/网络重活，启停取消令牌 + 单调时钟覆盖完整。
- 双通道事件总线（控制 SimpleQueue + 有界日志队列）从根上避免了满队列阻塞控制事件的死锁。
- 主题层统一 `DARK/SPACE/fonts()` 与 `FlatButton/FlatCheckbutton/FlatScrollbar`，经典 tk 无 ttk/系统 messagebox；`core/` 保持零 Tk 依赖并有 AST 契约测试兜底。
- 主界面 960×720 两栏 5:6、五卡片（v1.8.8 已移除配置方案；v1.8.9 精简高级设置并新增下载完成日志）与旧布局结构一致；地址列表最多 3 行 + 溢出提示、多地址并行隔离与 Job Object 收尾设计完整。
- 真实 dufs 端到端测试与自检脚本在库，`--selftest` 覆盖内置资源/编码/无桌面弹窗场景。

## 结论三问

1. **链路逻辑通顺吗？** 通顺。28 条链三轮走查后全部走通，启停状态机、弹窗生命周期、网卡刷新/滚动键盘、部分失败文案、异常配置回落均有单点归属与回归测试。
2. **是补丁叠补丁吗？** 否。事件泵异常隔离收口在 `_report_ui_error` + `finally` 续订；弹窗清理收口在 `on_close`；网卡列表收口在 `BindCheckList` 的行级绑定/焦点/滚动；配置边界收口在 `AppConfig.from_dict`；主题与布局分层清晰。
3. **会无法操作/出 bug 吗？** 当前自动化与静态检查未发现新的阻断项。剩余风险是可见窗口的像素观感（边距/字重/悬停浮层/焦点高亮）与真实桌面键盘滚轮手感，需用户真机自测确认。

## 建议处理（按风险分排序）

1. 已完成（≥12 必修）：W-01、W-06、W-03 已修复并补回归测试。
2. 已完成（8-11 建议修）：W-02、W-04、W-07、W-10 已修复并补测试。
3. 已完成（<8 可选但顺手）：W-05 字体测量/省略/悬停、W-11 失败地址文案、W-12 失效 current、W-08/W-13 文档与基线均已补齐。
4. 记录不修：W-09 沿旧版行为（高级设置非复选框字段运行中仍可改），如后续需要统一再单独立项。
5. 用户自测建议：启动 `DufsGui-v1.8.12.exe` 目视确认主窗五卡片比例、高级设置无「文件与渲染」「运行日志」卡片、下载/上传后日志分别出现蓝色「下载完成」与绿色「上传完成」及当前无下载/上传提示、打开目录页不再刷原始 `GET /`、失败请求仍显示原始日志、网卡长名省略/悬停、>20 行滚轮与 Up/Down 方向、点击行焦点高亮，并跑一次真实启停与部分失败场景。

## 轮次与停止判定

- 第 1 轮：能力/剧本重写 + 28 链分级走查 + 2 个探索会话 → 8 个问题（2 🔴）。
- 第 2 轮：修复 W-01~W-08，回归用例 283→289，重走受影响 16 链与冒烟集：全绿；2 个探索会话复验零新问题。
- 第 3 轮（用户追加）：探索会话 Charter 3 + 定向探测 → W-10~W-13（0 🔴），修复/纠偏后回归用例 289→291 全绿；同轮定向复验无新问题，但未再开第 4 轮（达到 v3 轮次上限 3）。
- 第 4 轮（用户要求最终再走查）：Charter 4 复核第 3 轮新增键盘/焦点逻辑 → W-14~W-16（0 🔴），修复/纠偏后 291 项全绿、定向断言通过。
- 第 5 轮（产品裁剪）：移除配置方案（UI 卡、v_profile、profiles/current 字段、保存/切换/删除方法），旧配置迁移与测试更新；回归用例 291→290 全绿，构建与真机自测前残余风险同第 4 轮。
- 第 6 轮（产品精简 + 下载日志）：移除高级设置「文件与渲染」「运行日志」两张卡片与 hidden/render_mode/save_log/log_path 字段；新增 `DownloadTracker` 解析 dufs 访问日志生成「下载完成：路径（来自 IP） · 当前无下载 / 还有 N 个在下载」；回归用例 290→296 全绿（skipped=1），真实 dufs 下载链路验证通过。
- 第 7 轮（死代码清理）：按用户要求清查移除功能后的遗留死代码与过时文档；无未决缺陷，清理项见上，回归仍为 296 项全绿（skipped=1）。
- 第 8 轮（上传日志 + 配色）：新增 PUT/PATCH 上传完成日志及下载/上传独立剩余计数，日志行按类型着色；回归用例 296→299 全绿（skipped=1），真实 dufs 上传链路验证通过。
- 第 9 轮（隐藏成功原始 GET 日志）：隐藏未转成下载提示的成功 GET 原始访问行（200/206），保留 4xx/5xx；回归用例 299→300 全绿（skipped=1）。
- 停止判定：🔴 清零 ✓；回归全绿 ✓；第 4 轮已收口且无新未决项；第 5–9 轮仅做用户指定的功能移除、精简、下载/上传日志、日志降噪与死代码清理，无新缺陷。残余风险：真机可见 GUI 的像素观感与配色观感、真实滚轮/键盘手感以及慢速大文件下载/上传日志提前出现的 dufs 上游限制需用户知悉（受不启动可见程序约束）；后续如再改动 `ui/bindlist.py` 必须复跑滚轮方向/焦点回归。
