---
id: docs.index
title: Dufs GUI 文档索引
summary: 人工导航：谁该读哪份、坑在哪、历史报告在哪。
type: reference
kind: index
status: active
owner: "@simiely"
topics: [governance]
source_type: doc
source: README.md
last_reviewed: 2026-11-16
related: []
---
# 文档索引

本页只做人工导航；完整页面清单、反向链接与踩坑索引由 `tools/repo-kit/generate.py` 产出：

- [生成索引](_generated/index.md)
- [反向链接](_generated/backlinks.md)
- [踩坑索引](_generated/pitfalls.md)

## 开始

- [README](../README.md) — 项目简介、快速开始、能力表
- [使用指南](使用指南.md) — **唯一权威**：环境要求、界面配置、口令、排障、已知限制
- [打包、产物校验与供应链](打包与供应链.md) — 三种产物形态、可复现构建、SHA256SUMS、测试与 CI
- [DEVELOPMENT](../DEVELOPMENT.md) — 架构说明与关键问题
- [AGENTS](../AGENTS.md) — AI / 维护者入口（由模板生成）

## 踩坑（一坑一篇）

- [问题记录](问题记录/) — 目录：10 篇，含现象、根因、检测方法、规避与恢复

## 报告（一次性，已归档）

- [第 6 批改造报告](round-report.md) — 圆角 / 网页标题 / 站点图标 / 版本号的落地证据
- [启动实测](startup-benchmark-20261104.md) — 「单文件外壳 + onedir 缓存」的取舍依据

## 场景走查（v1.7.0，进行中）

- [能力清单](walkthrough/capabilities.md) — 走查基线：25 条能力（C-ID）与真源位置
- [素材剧本](walkthrough/scenarios.md) — 25 条操作链（S-ID）+ 覆盖矩阵对账
- [走查报告](walkthrough/report.md) — 2026-11-30 第 1 轮：3🟡 已修 + 3⚪ 记录，无 🔴

真机视觉回归（v1.7.1，2026-11-30）：用带 tkinter 的 CPython 真实渲染，
在 960×720 下跑「空闲 → 启动中 → 运行 → 日志刷屏 → 网卡弹窗刷新/空态 → 停止 → 多地址部分失败」
全流程并逐帧截图。桩测试覆盖不到的三处缺陷由这轮暴露——状态卡片裁掉动态行、
端口被占谎报启动成功、弹窗空态「确定」仍可点，详见 CHANGELOG 1.7.1 与对应坑页。

## 维护记录

- [2026-11-16 文档审计](audits/2026-11-16-dufs-gui.md) — 按单项目规范 2.1.1 迁移，含 8 处内容纠偏

## 边界

不要在这里复制完整页面清单；新增页请挂到本页对应小节，否则会报 `ORPHAN`。
