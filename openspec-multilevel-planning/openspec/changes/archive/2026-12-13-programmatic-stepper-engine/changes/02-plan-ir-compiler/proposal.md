# Proposal: 02-plan-ir-compiler

## Why

M2: 结构化计划真源解析校验与向下单向编译器：plan.json/plan.yaml 解析归一化、规划期反模式静态校验、语义哈希与物理层单向编译器

## What Changes

- `02.1`：实现结构化计划真源解析与规划期反模式静态校验
- `02.2`：实现 Plan IR 向下物理层单向确定性编译器

## 边界与依赖

- 依赖：无
- 被依赖方：03-logical-plan-view、04-stepper-feeder
- 接口面：plan_ir.load_plan / plan_ir.validate_plan / plan_ir.semantic_hash / plan_compile.compile_change / plan_compile.check_drift
- 禁止：禁止引入非标准库硬依赖，禁止持久化第二份可变计划真相，禁止反向导入 osmp
