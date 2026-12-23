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
last_reviewed: 2026-12-03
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

## 总结

- [知识总结](知识总结.md) — 技术事实与不变量：进程模型、路径、dufs 契约、打包形态
- [经验总结](经验总结.md) — 18 类失败模式的「现象 → 根因 → 做法 → 避免」

## 踩坑（一坑一篇）

- [问题记录](问题记录/) — 目录：18 篇，含现象、根因、检测方法、规避与恢复

## 报告（一次性，已归档）

- [第 6 批改造报告](round-report.md) — 圆角 / 网页标题 / 站点图标 / 版本号的落地证据
- [启动实测](startup-benchmark-20261104.md) — 「单文件外壳 + onedir 缓存」的取舍依据

## 场景走查（v1.8.12）

- [能力清单](walkthrough/capabilities.md) — 走查基线：30 条能力（C-ID）与真源位置（平面深色经典 tk；已移除配置方案；高级设置已精简并含下载/上传完成日志）
- [素材剧本](walkthrough/scenarios.md) — 28 条操作链（S-ID）+ 覆盖矩阵对账
- [走查报告](walkthrough/report.md) — 第 1–4 轮缺陷走查（16 项，2 🔴，15 修 1 记录）+ 第 5 轮移除配置方案 + 第 6 轮高级设置精简与下载日志 + 第 7 轮死代码清理 + 第 8 轮上传日志与配色 + 第 9 轮隐藏成功原始 GET 日志；300 项测试全绿（skipped=1）

## 维护记录

- [2026-11-16 文档审计](audits/2026-11-16-dufs-gui.md) — 按单项目规范 2.1.1 迁移，含 8 处内容纠偏

## 边界

不要在这里复制完整页面清单；新增页请挂到本页对应小节，否则会报 `ORPHAN`。
