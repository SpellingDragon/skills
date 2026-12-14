# Proposal: 01-review-units-ir

## Why

M1: 人话审阅表述导出与图表认知决策单元聚合 IR：升级 scripts/plan_ir.py 消除 key=val 机器拼接表述，为每条审阅焦点生成人话决策摘要与 unit_id，并新增 derive_review_units 按 ADR、架构与状态主权、时序分叉、状态机导出图上原位审阅单元，保持 review_ack_digest 100% 增量绑定

## What Changes

- `01.1`：升级 scripts/plan_ir.py 导出通顺人话审阅焦点与 derive_review_units 图表决策单元聚合接口并补齐单测

## 边界与依赖

- 依赖：无
- 被依赖方：02-svg-diagram-view、03-direct-sign-server
- 接口面：plan_ir.derive_review_checkpoints(plan) -> list[dict]（含 unit_id 与无 key=val 机器串的人话 title/detail）/ plan_ir.derive_review_units(plan) -> list[dict]（每项含 unit_id, kind, view_id, target_id, title, impact_hint, high_risk, checkpoint_ids, checkpoints, leaves）/ plan_ir.review_ack_digest(plan) -> str
- 禁止：禁止输出 owner=、derived_from=、failure_post(disk= 等机器序列化键值拼串，禁止遗漏任何非 keep 增量脱离 review_ack_digest，禁止反向导入 logical_view/osmp/plan_compile
