# Proposal: 03-docs-checkcov-e2e

## Why

M3: 新增规则 checkcov 闭环、技能文档接线与真实视口高度及纯净度端到端验收：在 scripts/rules.tsv 与 references/anti-patterns/registry.tsv 登记三条新规划门控规则并通过 checkcov 降级击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 接线四幕高层+核心算法审阅与 design_brief 规范，打通端到端直译锚 tests/test_executive_brief_direct.py 与全仓回归

## What Changes

- `03.1`：登记三条新规则至 rules.tsv 与 registry.tsv，更新技能文档三件套接线四幕高层+核心算法审阅规范，并通过端到端视口预算与纯净度直译锚验收

## 边界与依赖

- 依赖：02-four-act-view#02.1
- 被依赖方：无
- 接口面：validate.sh checkcov / validate.sh antipattern coverage / tests.test_docs_wiring / tests.test_executive_brief_direct
- 禁止：禁止破坏既有 C26/C36/C41/C45/C49 文档接线断言与 206 条存量规则降级击杀覆盖
