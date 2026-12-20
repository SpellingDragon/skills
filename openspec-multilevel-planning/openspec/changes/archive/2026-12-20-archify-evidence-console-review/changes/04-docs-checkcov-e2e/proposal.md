# Proposal: 04-docs-checkcov-e2e

## Why

M4: checkcov 四规则降级击杀、技能文档四件套接线与全链路自举闭合：在 scripts/rules.tsv 登记四条新规则负例通过 checkcov 变异击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 archify 一等依赖、osmp feedback 与 6-Hash CAS 协议，重编本变更 Archify 证据控制台并全通直译锚与 selftest

## What Changes

- `04.1`：登记 scripts/rules.tsv 四条新增规则过 checkcov，更新技能四件套文档接线并完成自举与全仓回归闭合

## 边界与依赖

- 依赖：02-archify-console#02.1、03-cas-feedback-server#03.1
- 被依赖方：无
- 接口面：scripts/validate.sh osmp feedback <change-dir> --feedback-json '<json>' / scripts/validate.sh checkcov scripts/rules.tsv
- 禁止：禁止遗漏任何新增 verdict 规则的 rules.tsv 降级击杀登记，禁止破坏 C26/C36/C41/C45 既有文档接线断言，禁止篡改已锁定的首日症状锚测试文件 AST
