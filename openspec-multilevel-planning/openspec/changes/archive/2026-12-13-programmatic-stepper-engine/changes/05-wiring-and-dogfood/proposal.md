# Proposal: 05-wiring-and-dogfood

## Why

M5: SKILL 单按钮协议接线、追问卡规范与本变更自举核验：SKILL.md 单按钮入口接线、追问卡三要素规范、C26 wave 兼容与本变更自举狗食

## What Changes

- `05.1`：实现 SKILL 单按钮协议接线、追问卡规范与本变更自举核验

## 边界与依赖

- 依赖：04-stepper-feeder
- 被依赖方：无
- 接口面：SKILL.md / apply-orchestration.md / review-checklist.md / LOGICAL_PLAN.html
- 禁止：禁止删除 C26 validate.sh wave 兼容行，禁止篡改底层检查器判定语义
