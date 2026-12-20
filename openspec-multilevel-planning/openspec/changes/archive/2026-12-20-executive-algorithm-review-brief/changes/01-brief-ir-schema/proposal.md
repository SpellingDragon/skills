# Proposal: 01-brief-ir-schema

## Why

M1: 高层设计简报与核心算法三要素 Schema、静态反编码噪音门控及历史计划自动去噪投影：在 scripts/plan_ir.py 实现 strip_coding_noise、build_executive_brief_projection 与 design_brief 规划期校验门（plan:高层简报失格、plan:核心算法披露缺失、plan:高层混入编码噪音），打通显式简报的 semantic_hash / review_ack_digest / derive_review_units 联动以及历史计划零漂移自动净化四幕投影，并消除概念拓扑组件中的机器 key=value 拼接墙

## What Changes

- `01.1`：扩展 scripts/plan_ir.py 支持 design_brief 三重静态硬门、核心算法三要素机理投影、编码噪音剥离器与紧凑概念拓扑导出并补齐单测

## 边界与依赖

- 依赖：无
- 被依赖方：02-four-act-view
- 接口面：plan_ir.strip_coding_noise(text: str) -> str / plan_ir.build_executive_brief_projection(plan: dict) -> dict / plan_ir.build_canonical_review_projection(plan, probe=None, git_diff=None, counterexamples=None) -> dict
- 禁止：禁止在 plan_ir 中导入 osmp/logical_view/plan_compile，禁止改动未声明 design_brief 的历史计划 semantic_hash 或 review_ack_digest，禁止有损删除底层机器契约原字段
