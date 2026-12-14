# Proposal: 01-plan-ir

## Why

M1: 全维架构状态主权与双核心逻辑增量 Plan IR v2 真源：破坏性移除 v1 dataflow/allow_edges，实现组件端口签名、依赖边 op、状态主权、ADR、双核心逻辑（时序分叉+状态转移三态）、叶级精化映射校验与主动审阅焦点摘要导出，升级共享测试夹具

## What Changes

- `01.1`：升级 scripts/plan_ir.py 实现全维架构状态主权、双核心逻辑增量、精化叶映射与主动审阅焦点摘要，废弃 v1 字段并升级基础夹具

## 边界与依赖

- 依赖：无
- 被依赖方：04-wiring-and-bootstrap
- 接口面：plan_ir.load_plan / plan_ir.validate_plan / plan_ir.semantic_hash / plan_ir.derive_review_checkpoints / plan_ir.review_ack_digest
- 禁止：禁止保留 v1 dataflow/allow_edges 兼容分支，禁止引入非标准库硬依赖，禁止反向导入 osmp/plan_compile/logical_view
