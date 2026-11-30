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
last_reviewed: 2026-11-30
related: []
---

# 能力清单（C-ID）

> 走查素材（scenarios.md）只能引用本清单里的能力；素材里出现清单外功能 = 素材错误。
> 盘点基线：v1.7.0（`da39894`）。每条注明真源位置，走查时按位置读代码验证。

## 站点配置

| C-ID | 能力 | 真源 |
|---|---|---|
| C-01 | 共享目录：选择 / 手输 / 「打开目录」（目录与单文件两种行为） | `app.py::_browse_dir/_open_share_dir`、`normalize_share_path` |
| C-02 | 端口：输入校验（1-65535）、「检测」占用并推荐空闲端口 | `ui/form.py::port_from_form`、`app.py::_check_port`、`core/netutil.py` |
| C-03 | URL 前缀：规范成 `/xxx`，空值用 `/` | `core/netutil.py::normalize_prefix` |
| C-04 | 网页端能力开关：上传/删除/搜索/打包/符号链接/CORS/美化界面 | `core/config.py::to_args`、`ui/advanced.py` |
| C-05 | 隐藏规则 / 渲染模式（自动列表 / index / try-index / SPA） | `core/config.py::RENDER_MODES` |
| C-06 | HTTPS：证书 + 私钥成对才启用 | `core/config.py::use_https/validate` |
| C-07 | 访问口令：`user:pass@/:rw`，留空即匿名；日志与命令脱敏 | `core/config.py::to_args/redacted_args`、`core/launch.py` |
| C-08 | 保存日志到文件（`--log-file`） | `core/config.py`、`app.py::_on_savelog_change` |
| C-09 | 配置方案：多套保存 / 切换 / 删除 | `app.py::_save_profile/_switch_profile/_delete_profile` |

## 网卡与地址

| C-ID | 能力 | 真源 |
|---|---|---|
| C-10 | 网卡枚举（GetAdaptersAddresses）+ 排序（物理>虚拟>IPv6>不可用>通配>回环） | `core/netif.py::list_interfaces/sort_interfaces` |
| C-11 | 网卡多选弹窗：紧凑模式、≤20 行全显、超限滚动、键盘操作 | `ui/dialog.py::build_bind_window`、`ui/bindlist.py` |
| C-12 | 通配地址（0.0.0.0）与具体地址互斥 | `ui/bindlist.py::_normalize/set_selection` |
| C-13 | 网卡列表手动刷新（打开弹窗即枚举 + 按钮），保留仍存在的勾选、剔除消失地址 | `ui/dialog.py::refresh`、`app.py::_open_binds` |
| C-14 | 保存过的地址失效时回退默认并提示 | `core/netif.py::apply_saved`、`app.py::_apply_saved_binds` |

## 服务生命周期

| C-ID | 能力 | 真源 |
|---|---|---|
| C-15 | 开启共享：主线程预检 → 后台线程逐地址拉起 → 队列回传收口（界面不冻结） | `app.py::_start/_begin_starting/_start_worker/_on_start_done` |
| C-16 | 多地址 = 每地址一个 dufs 进程，共用端口与目录，同一 Job Object | `core/instances.py`、`core/server.py::_WinJob` |
| C-17 | 单地址端口被占只跳过该地址，其余照常；失败有明细 | `core/instances.py::start`、`summarize_start_results` |
| C-18 | 皮肤导致启动失败时按地址降级重试（不写盘） | `core/instances.py::_retry_without_skin`、`core/launch.py::fallback_args` |
| C-19 | 启动中锁定配置与启停按钮，状态行显示「启动中…」 | `app.py::_begin_starting` |
| C-20 | 停止共享：终止进程、关 Job、状态归「已停止」 | `core/instances.py::stop`、`app.py::_stop` |
| C-21 | 健康检查：2s HEAD，连续 3 次失败判「无响应」，恢复即回「运行中」 | `core/health.py`、`app.py::_on_health` |
| C-22 | 进程意外退出：状态机区分 启动中/失败/已退出，全部退出时收口 | `app.py::_on_instance_exit`、`core/server.py::_pump` |
| C-23 | 关窗确认：运行中 / 启动中两种文案；退出时停进程并保存配置 | `app.py::on_close` |
| C-24 | dufs 定位：环境变量 > 内置 > 落盘副本 > PATH > 内嵌；版本缓存 | `core/dufsbin.py::find_dufs/ensure_dufs/version` |

## 界面与网页

| C-ID | 能力 | 真源 |
|---|---|---|
| C-25 | 运行日志：实时追加、2000 行上限批量裁剪、底部跟随、清空 / 导出 | `app.py::_log/_clear_log/_export_log` |
| C-26 | 地址列表：网址优先 + 网卡弱化注释；每行右侧「打开 / 复制 / 二维码」，点空白也复制，超容量提示「还有 N 个」；端口编辑中不生成预览地址，空态说明原因 | `ui/addrlist.py`、`app.py::_address_rows/_addr_empty_hint` |
| C-27 | 二维码：按行打开（默认该行地址）、多地址切换、复制链接 / 保存 PNG | `ui/dialog.py::build_qr_window`、`app.py::_open_qr_for` |
| C-28 | 复制地址：按行复制该地址（运行中/预览都用该行 URL） | `app.py::_copy_one_url` |
| C-29 | 高级设置弹窗：分组卡片 + 滚动，运行中提示「停止后生效」 | `ui/advanced.py` |
| C-30 | 网页覆盖：汉化 + 去彩条 + 标题/favicon 注入 + 缓存版本号，失败逐项降级 | `core/webtweak.py::prepare_overlay` |
| C-31 | 崩溃兜底：excepthook / 线程异常 / Tk 回调异常落盘 crash.log（1 MiB 轮转为 `.1`，只留一份） | `core/crashlog.py`、`app.py::report_callback_exception` |
| C-32 | 配置持久化：schema 版本化（v1→v2）、坏配置备份、原子写、recent_paths 迁出备份 | `core/config.py::load_config/save_config` |
| C-33 | 启动计时埋点（DUFS_GUI_TIMING_FILE 才开启） | `core/timing.py` |

## 已知硬限制（不作为缺陷）

- 单实例只服务一个共享根路径（dufs 限制）。
- 口令明文存于本地配置；HTTP 下明文过网（文档已声明）。
- 运行中配置锁定：改任何配置（含网卡刷新）都必须先停止共享。
- 网页皮肤与 dufs v0.47.0 绑定，升级需重新 fetch。
- 打包产物（onefile / 外壳）行为不在源码走查范围内（见 docs/打包与供应链.md）。
