---
id: docs.generated.index
title: 生成索引
summary: 从 frontmatter 自动生成的导航；勿手改。
type: reference
kind: index
status: active
owner: "@platform"
source_type: doc
source: schema/taxonomy.json
last_reviewed: 2026-11-11
related: []
---

# 生成索引

> 生成文件，勿手改。运行 `python tools/repo-kit/generate.py --root . --write` 重建。

## 按 type

### how-to

| 页面 | kind | status | owner | tier | source |
|---|---|---|---|---|---|
| [打包、产物校验与供应链](../打包与供应链.md) | standard | active | @simiely | normal | `build.bat` |
| [使用指南：配置项、打包流程与排障的完整说明](../使用指南.md) | standard | active | @simiely | normal | `core/launch.py` |
| [技能：无可见 GUI 的桌面程序走查与验收](../技能/无可见GUI走查.md) | note | active | @simiely | normal | `docs/walkthrough/report.md` |

### reference

| 页面 | kind | status | owner | tier | source |
|---|---|---|---|---|---|
| [Dufs GUI 文档索引](../index.md) | index | active | @simiely | normal | `README.md` |
| [知识总结：dufs-gui 的技术事实与不变量](../知识总结.md) | note | active | @simiely | normal | `core/server.py` |

### explanation

| 页面 | kind | status | owner | tier | source |
|---|---|---|---|---|---|
| [方案：基于 dufs 访问日志的下载与上传完成提示](../方案记录/访问日志完成提示.md) | decision | active | @simiely | normal | `core/downloads.py` |
| [方案：精简配置方案与高级设置后的旧配置兼容](../方案记录/配置精简与兼容.md) | decision | active | @simiely | normal | `core/config.py` |
| [方案：单工作线程、双通道事件总线与统一协作取消](../方案记录/内核并发与取消.md) | decision | active | @simiely | normal | `core/service.py` |
| [方案：基于 app-releases 清单的在线更新](../方案记录/在线更新.md) | decision | active | @simiely | normal | `core/updater.py` |
| [经验总结：dufs-gui 的失败模式与做法](../经验总结.md) | note | active | @simiely | normal | `DEVELOPMENT.md` |

## Reports

| 页面 | status | owner | tier | source |
|---|---|---|---|---|
| [2026-11-16 文档审计：按单项目规范 2.1.1 迁移与 8 处内容纠偏](../audits/2026-11-16-dufs-gui.md) | archived | @simiely | normal | `CHANGELOG.md` |
| [第 6 批改造报告：网页标题、站点图标、圆角与版本号](../round-report.md) | archived | @simiely | normal | `CHANGELOG.md` |
| [启动实测：单文件外壳 + onedir 落地缓存的取舍依据](../startup-benchmark-20261104.md) | archived | @simiely | normal | `CHANGELOG.md` |
| [场景走查报告（v1.8.4–v1.8.15，第 1–11 轮）](../walkthrough/report.md) | active | @simiely | normal | `CHANGELOG.md` |
| [场景走查 · 能力清单（走查基线）](../walkthrough/capabilities.md) | active | @simiely | normal | `CHANGELOG.md` |
| [场景走查 · 素材剧本与覆盖矩阵](../walkthrough/scenarios.md) | active | @simiely | normal | `CHANGELOG.md` |

## Pitfalls

| 坑 | severity | 症状 | applies_to | status |
|---|---|---|---|---|
| [dufs 因 --assets 目录缺 index.html 直接拒绝启动](../问题记录/问题：dufs因assets目录缺少index.html拒绝启动.md) | high | 勾选「网页美化界面」后共享启动失败，取消勾选则一切正常，日志里没有更多线索。 | `docs.usage` | resolved |
| [圆角卡片锁死内容高度，动态行被卡片下边缘裁掉](../问题记录/问题：圆角卡片锁死内容高度导致动态行被裁切.md) | high | 多地址有一个失败时，「服务状态」卡片里「打开网页 / 复制地址」与失败详情整块消失，红色状态行贴着卡片下边缘。 | `docs.usage` | resolved |
| [子进程继承 bootloader 的 DLL 搜索路径，外部 dufs.exe 起不来](../问题记录/问题：子进程继承DLL搜索路径导致dufs无法启动.md) | high | 打包版拉起 dufs.exe 时秒退且无任何输出；源码直接运行同一套参数一切正常。 | `docs.usage` | resolved |
| [队列轮询里的一个异常会让界面永久停摆](../问题记录/问题：队列轮询里的异常让界面永久停摆.md) | high | 开着共享跑一段时间后，日志不再滚动、状态停在旧值、点停止也没反应——界面像"卡死"，但窗口还能拖动。 | `docs.usage` | resolved |
| [端口被占也去「去皮肤重试」，把别人的监听当成启动成功](../问题记录/问题：端口被占时去皮肤重试把别人的监听当成启动成功.md) | high | 状态栏显示「2 个地址均已启动」，实际有一个地址根本没在监听；日志先出现「已不带皮肤启动成功（本次临时降级）」，紧接着是 dufs 的「Failed to bind」。 | `docs.usage` | resolved |
| [崩溃日志只增不减写满磁盘](../问题记录/问题：崩溃日志只增不减写满磁盘.md) | low | 用了几个月后系统盘空间异常减少，LOCALAPPDATA\DufsGui\crash.log 体积到了几百 MB；日志里全是同一条 Tk 回调异常的重复记录。 | `docs.usage` | resolved |
| [弹窗写死尺寸，新增控件后底部被裁掉](../问题记录/问题：弹窗内容超出固定尺寸被裁切.md) | low | 高级设置弹窗底部（dufs 程序那一行）看不见，新增的说明文字被切掉。 | `docs.usage` | resolved |
| [启动线程未收口时，退出事件提前放出配置控件](../问题记录/问题：启动未收口时退出事件提前放出配置控件.md) | low | 点「开启共享」后状态栏短暂显示「已退出」、配置控件变回可编辑，随后又跳成「启动失败」。 | `docs.usage` | resolved |
| [日志队列无界，高频请求下内存无界增长](../问题记录/问题：日志队列无界导致内存增长.md) | low | 长时间共享 + 大量请求（或界面被模态弹窗挡住）时内存持续上涨；恢复后日志区一次性灌入巨量旧行。 | `docs.usage` | resolved |
| [中文 .bat 存成 UTF-8 会被 cmd 逐行当命令执行](../问题记录/问题：UTF-8编码的中文bat被cmd当成命令执行.md) | medium | 双击后满屏「'鍗充娇涓€闂' 不是内部或外部命令」，脚本不执行，后续步骤全部跳过。 | `docs.usage` | resolved |
| [销毁子控件后父 Frame 的请求高度不会缩回](../问题记录/问题：销毁子控件后父容器请求高度不缩回.md) | medium | 停止共享或失败消除后，「服务状态」卡片仍保持十几行的高个子，里面空着；运行日志被压在下方回不来。 | `docs.usage` | resolved |
| [弹窗「关闭」按钮绕过统一清理会让引用残留、_render 访问已销毁控件](../问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md) | medium | 反复打开/关闭高级设置后，adv_win 仍非空；config_widgets 每轮增长 8 个已销毁复选控件；运行状态刷新时 _set_config_enabled 操作死控件或内存缓慢增长。 | `docs.usage` | resolved |
| [停止后迟到的异步结果覆盖状态](../问题记录/问题：停止后迟到的异步结果覆盖状态.md) | medium | 启动中点了停止，地址状态一度变成「已停止」，等待线程返回后又跳成「失败（进程未启动）」，汇总显示「全部启动失败」。 | `docs.usage` | resolved |
| [端口还在编辑就生成了访问地址](../问题记录/问题：端口还在编辑就生成了访问地址.md) | medium | 把端口框里的数字删掉，或敲成 abc/70000，上方地址预览依旧显示 http://192.168.1.5:5000/；复制出来、生成二维码都是这个端口，而实际启动时会被校验拦下。 | `docs.usage` | resolved |
| [滚动列表只给 Canvas 绑滚轮，行控件盖满后滚不动、方向键无导航](../问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md) | medium | 网卡超过 20 行（或小屏需要滚动）时，鼠标放在列表行/勾选框上滚滚轮无反应，只有贴边 Canvas 或滚动条能动；Tab 到复选框后按上下方向键无反应，焦点行也看不出在哪。 | `docs.usage` | resolved |
| [退出时配置写失败会把程序卡在打开状态](../问题记录/问题：退出时配置写失败把程序卡在打开状态.md) | medium | 点关闭（或在提示里点了「退出」）后窗口不消失，日志有时多一条崩溃信息；只能从任务管理器结束进程。 | `docs.usage` | resolved |
| [spec 文件里没有 OS 全局变量，写了就 NameError 中断打包](../问题记录/问题：spec文件里OS变量未定义导致打包中断.md) | medium | 双击 build.bat 打包直接中断，报 NameError: name 'OS' is not defined。 | `docs.usage` | resolved |
| [ttk 下拉弹层与勾选框的配色不吃 ttk.Style](../问题记录/问题：ttk下拉列表与复选框在深色下不可见.md) | medium | 深色界面下下拉箭头看不见、勾选态分辨不出；改 ttk.Style 毫无反应且不报错。 | `docs.usage` | resolved |

## 全部页面

| id | 标题 | type | kind | status |
|---|---|---|---|---|
| `decision.access-log-transfers` | [方案：基于 dufs 访问日志的下载与上传完成提示](../方案记录/访问日志完成提示.md) | explanation | decision | active |
| `decision.config-pruning` | [方案：精简配置方案与高级设置后的旧配置兼容](../方案记录/配置精简与兼容.md) | explanation | decision | active |
| `decision.kernel-concurrency` | [方案：单工作线程、双通道事件总线与统一协作取消](../方案记录/内核并发与取消.md) | explanation | decision | active |
| `decision.online-update` | [方案：基于 app-releases 清单的在线更新](../方案记录/在线更新.md) | explanation | decision | active |
| `docs.build` | [打包、产物校验与供应链](../打包与供应链.md) | how-to | standard | active |
| `docs.experience-summary` | [经验总结：dufs-gui 的失败模式与做法](../经验总结.md) | explanation | note | active |
| `docs.index` | [Dufs GUI 文档索引](../index.md) | reference | index | active |
| `docs.knowledge-summary` | [知识总结：dufs-gui 的技术事实与不变量](../知识总结.md) | reference | note | active |
| `docs.usage` | [使用指南：配置项、打包流程与排障的完整说明](../使用指南.md) | how-to | standard | active |
| `howto.headless-gui-walkthrough` | [技能：无可见 GUI 的桌面程序走查与验收](../技能/无可见GUI走查.md) | how-to | note | active |
| `pitfall.assets-needs-index-html` | [dufs 因 --assets 目录缺 index.html 直接拒绝启动](../问题记录/问题：dufs因assets目录缺少index.html拒绝启动.md) | explanation | pitfall | resolved |
| `pitfall.bat-utf8-cmd` | [中文 .bat 存成 UTF-8 会被 cmd 逐行当命令执行](../问题记录/问题：UTF-8编码的中文bat被cmd当成命令执行.md) | explanation | pitfall | resolved |
| `pitfall.canvas-card-height-pinned` | [圆角卡片锁死内容高度，动态行被卡片下边缘裁掉](../问题记录/问题：圆角卡片锁死内容高度导致动态行被裁切.md) | explanation | pitfall | resolved |
| `pitfall.child-inherits-dll-path` | [子进程继承 bootloader 的 DLL 搜索路径，外部 dufs.exe 起不来](../问题记录/问题：子进程继承DLL搜索路径导致dufs无法启动.md) | explanation | pitfall | resolved |
| `pitfall.container-keeps-requested-height` | [销毁子控件后父 Frame 的请求高度不会缩回](../问题记录/问题：销毁子控件后父容器请求高度不缩回.md) | explanation | pitfall | resolved |
| `pitfall.crashlog-grows-forever` | [崩溃日志只增不减写满磁盘](../问题记录/问题：崩溃日志只增不减写满磁盘.md) | explanation | pitfall | resolved |
| `pitfall.dialog-close-bypasses-cleanup` | [弹窗「关闭」按钮绕过统一清理会让引用残留、_render 访问已销毁控件](../问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md) | explanation | pitfall | resolved |
| `pitfall.dialog-fixed-size` | [弹窗写死尺寸，新增控件后底部被裁掉](../问题记录/问题：弹窗内容超出固定尺寸被裁切.md) | explanation | pitfall | resolved |
| `pitfall.exit-event-during-start` | [启动线程未收口时，退出事件提前放出配置控件](../问题记录/问题：启动未收口时退出事件提前放出配置控件.md) | explanation | pitfall | resolved |
| `pitfall.late-async-result-overwrites-stop` | [停止后迟到的异步结果覆盖状态](../问题记录/问题：停止后迟到的异步结果覆盖状态.md) | explanation | pitfall | resolved |
| `pitfall.log-queue-overflow` | [日志队列无界，高频请求下内存无界增长](../问题记录/问题：日志队列无界导致内存增长.md) | explanation | pitfall | resolved |
| `pitfall.port-edit-shows-fallback-url` | [端口还在编辑就生成了访问地址](../问题记录/问题：端口还在编辑就生成了访问地址.md) | explanation | pitfall | resolved |
| `pitfall.queue-heartbeat-stops-on-error` | [队列轮询里的一个异常会让界面永久停摆](../问题记录/问题：队列轮询里的异常让界面永久停摆.md) | explanation | pitfall | resolved |
| `pitfall.retry-on-occupied-port` | [端口被占也去「去皮肤重试」，把别人的监听当成启动成功](../问题记录/问题：端口被占时去皮肤重试把别人的监听当成启动成功.md) | explanation | pitfall | resolved |
| `pitfall.row-widgets-miss-wheel-and-arrow-keys` | [滚动列表只给 Canvas 绑滚轮，行控件盖满后滚不动、方向键无导航](../问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md) | explanation | pitfall | resolved |
| `pitfall.save-failure-blocks-exit` | [退出时配置写失败会把程序卡在打开状态](../问题记录/问题：退出时配置写失败把程序卡在打开状态.md) | explanation | pitfall | resolved |
| `pitfall.spec-os-undefined` | [spec 文件里没有 OS 全局变量，写了就 NameError 中断打包](../问题记录/问题：spec文件里OS变量未定义导致打包中断.md) | explanation | pitfall | resolved |
| `pitfall.ttk-dark-widgets` | [ttk 下拉弹层与勾选框的配色不吃 ttk.Style](../问题记录/问题：ttk下拉列表与复选框在深色下不可见.md) | explanation | pitfall | resolved |
| `report.audit-20261116` | [2026-11-16 文档审计：按单项目规范 2.1.1 迁移与 8 处内容纠偏](../audits/2026-11-16-dufs-gui.md) | explanation | report | archived |
| `report.round6` | [第 6 批改造报告：网页标题、站点图标、圆角与版本号](../round-report.md) | explanation | report | archived |
| `report.startup-benchmark` | [启动实测：单文件外壳 + onedir 落地缓存的取舍依据](../startup-benchmark-20261104.md) | explanation | report | archived |
| `report.walkthrough-20261223` | [场景走查报告（v1.8.4–v1.8.15，第 1–11 轮）](../walkthrough/report.md) | explanation | report | active |
| `report.walkthrough-capabilities` | [场景走查 · 能力清单（走查基线）](../walkthrough/capabilities.md) | explanation | report | active |
| `report.walkthrough-scenarios` | [场景走查 · 素材剧本与覆盖矩阵](../walkthrough/scenarios.md) | explanation | report | active |
