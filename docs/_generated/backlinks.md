---
id: docs.generated.backlinks
title: 反向链接
summary: 从 related 与 pitfall 的 applies_to 自动派生的反向链接；勿手改。
type: reference
kind: index
status: active
owner: "@platform"
source_type: doc
source: schema/taxonomy.json
last_reviewed: 2026-11-11
related: []
---

# 反向链接

> 生成文件，勿手改。方向性关系只存一侧，本页是派生结果；对称关系按规范边去重。
> `applies_to` 是 pitfall 的专用字段，可指向页面 id 或技能 name；技能没有页面可链，故只出现在目标列。

| 目标 id / 技能 | 来源 id | 关系 | 来源页面 |
|---|---|---|---|
| `docs.experience-summary` | [知识总结：dufs-gui 的技术事实与不变量](../知识总结.md) | see-also | `docs/知识总结.md` |
| `docs.usage` | [dufs 因 --assets 目录缺 index.html 直接拒绝启动](../问题记录/问题：dufs因assets目录缺少index.html拒绝启动.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：dufs因assets目录缺少index.html拒绝启动.md` |
| `docs.usage` | [中文 .bat 存成 UTF-8 会被 cmd 逐行当命令执行](../问题记录/问题：UTF-8编码的中文bat被cmd当成命令执行.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：UTF-8编码的中文bat被cmd当成命令执行.md` |
| `docs.usage` | [圆角卡片锁死内容高度，动态行被卡片下边缘裁掉](../问题记录/问题：圆角卡片锁死内容高度导致动态行被裁切.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：圆角卡片锁死内容高度导致动态行被裁切.md` |
| `docs.usage` | [子进程继承 bootloader 的 DLL 搜索路径，外部 dufs.exe 起不来](../问题记录/问题：子进程继承DLL搜索路径导致dufs无法启动.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：子进程继承DLL搜索路径导致dufs无法启动.md` |
| `docs.usage` | [销毁子控件后父 Frame 的请求高度不会缩回](../问题记录/问题：销毁子控件后父容器请求高度不缩回.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：销毁子控件后父容器请求高度不缩回.md` |
| `docs.usage` | [崩溃日志只增不减写满磁盘](../问题记录/问题：崩溃日志只增不减写满磁盘.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：崩溃日志只增不减写满磁盘.md` |
| `docs.usage` | [弹窗「关闭」按钮绕过统一清理会让引用残留、_render 访问已销毁控件](../问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md` |
| `docs.usage` | [弹窗写死尺寸，新增控件后底部被裁掉](../问题记录/问题：弹窗内容超出固定尺寸被裁切.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：弹窗内容超出固定尺寸被裁切.md` |
| `docs.usage` | [启动线程未收口时，退出事件提前放出配置控件](../问题记录/问题：启动未收口时退出事件提前放出配置控件.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：启动未收口时退出事件提前放出配置控件.md` |
| `docs.usage` | [停止后迟到的异步结果覆盖状态](../问题记录/问题：停止后迟到的异步结果覆盖状态.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：停止后迟到的异步结果覆盖状态.md` |
| `docs.usage` | [日志队列无界，高频请求下内存无界增长](../问题记录/问题：日志队列无界导致内存增长.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：日志队列无界导致内存增长.md` |
| `docs.usage` | [端口还在编辑就生成了访问地址](../问题记录/问题：端口还在编辑就生成了访问地址.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：端口还在编辑就生成了访问地址.md` |
| `docs.usage` | [队列轮询里的一个异常会让界面永久停摆](../问题记录/问题：队列轮询里的异常让界面永久停摆.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：队列轮询里的异常让界面永久停摆.md` |
| `docs.usage` | [端口被占也去「去皮肤重试」，把别人的监听当成启动成功](../问题记录/问题：端口被占时去皮肤重试把别人的监听当成启动成功.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：端口被占时去皮肤重试把别人的监听当成启动成功.md` |
| `docs.usage` | [滚动列表只给 Canvas 绑滚轮，行控件盖满后滚不动、方向键无导航](../问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md` |
| `docs.usage` | [退出时配置写失败会把程序卡在打开状态](../问题记录/问题：退出时配置写失败把程序卡在打开状态.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：退出时配置写失败把程序卡在打开状态.md` |
| `docs.usage` | [spec 文件里没有 OS 全局变量，写了就 NameError 中断打包](../问题记录/问题：spec文件里OS变量未定义导致打包中断.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：spec文件里OS变量未定义导致打包中断.md` |
| `docs.usage` | [ttk 下拉弹层与勾选框的配色不吃 ttk.Style](../问题记录/问题：ttk下拉列表与复选框在深色下不可见.md) | applies-to（反向：has-pitfall；来自 applies_to 字段） | `docs/问题记录/问题：ttk下拉列表与复选框在深色下不可见.md` |
| `pitfall.canvas-card-height-pinned` | [销毁子控件后父 Frame 的请求高度不会缩回](../问题记录/问题：销毁子控件后父容器请求高度不缩回.md) | see-also | `docs/问题记录/问题：销毁子控件后父容器请求高度不缩回.md` |
| `pitfall.canvas-card-height-pinned` | [端口还在编辑就生成了访问地址](../问题记录/问题：端口还在编辑就生成了访问地址.md) | see-also | `docs/问题记录/问题：端口还在编辑就生成了访问地址.md` |
| `pitfall.dialog-close-bypasses-cleanup` | [滚动列表只给 Canvas 绑滚轮，行控件盖满后滚不动、方向键无导航](../问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md) | see-also | `docs/问题记录/问题：滚动弹窗的行控件漏绑滚轮与方向键.md` |
| `pitfall.dialog-fixed-size` | [圆角卡片锁死内容高度，动态行被卡片下边缘裁掉](../问题记录/问题：圆角卡片锁死内容高度导致动态行被裁切.md) | see-also | `docs/问题记录/问题：圆角卡片锁死内容高度导致动态行被裁切.md` |
| `pitfall.exit-event-during-start` | [停止后迟到的异步结果覆盖状态](../问题记录/问题：停止后迟到的异步结果覆盖状态.md) | see-also | `docs/问题记录/问题：停止后迟到的异步结果覆盖状态.md` |
| `pitfall.exit-event-during-start` | [队列轮询里的一个异常会让界面永久停摆](../问题记录/问题：队列轮询里的异常让界面永久停摆.md) | see-also | `docs/问题记录/问题：队列轮询里的异常让界面永久停摆.md` |
| `pitfall.exit-event-during-start` | [端口被占也去「去皮肤重试」，把别人的监听当成启动成功](../问题记录/问题：端口被占时去皮肤重试把别人的监听当成启动成功.md) | see-also | `docs/问题记录/问题：端口被占时去皮肤重试把别人的监听当成启动成功.md` |
| `pitfall.log-queue-overflow` | [崩溃日志只增不减写满磁盘](../问题记录/问题：崩溃日志只增不减写满磁盘.md) | see-also | `docs/问题记录/问题：崩溃日志只增不减写满磁盘.md` |
| `pitfall.queue-heartbeat-stops-on-error` | [弹窗「关闭」按钮绕过统一清理会让引用残留、_render 访问已销毁控件](../问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md) | see-also | `docs/问题记录/问题：弹窗关闭按钮绕过统一清理导致引用泄漏.md` |
| `pitfall.queue-heartbeat-stops-on-error` | [退出时配置写失败会把程序卡在打开状态](../问题记录/问题：退出时配置写失败把程序卡在打开状态.md) | see-also | `docs/问题记录/问题：退出时配置写失败把程序卡在打开状态.md` |
| `pitfall.retry-on-occupied-port` | [端口还在编辑就生成了访问地址](../问题记录/问题：端口还在编辑就生成了访问地址.md) | see-also | `docs/问题记录/问题：端口还在编辑就生成了访问地址.md` |
