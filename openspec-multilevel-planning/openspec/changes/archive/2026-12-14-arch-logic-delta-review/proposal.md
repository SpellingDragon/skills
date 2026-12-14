# Proposal: arch-logic-delta-review

## Why

彻底消除规划产物将系统架构退化为无增量静态图、将核心逻辑退化为两列自由散文、将人类签字退化为单一哈希盲签、将交单围栏局限在禁止边的四大缺陷，按软件工程与计算机科学标准落地全维架构/状态主权/双核心逻辑增量表示、同构叠加与对齐分叉 Diff 可视化、Parnas 主动设计审阅 --ack 硬门与 AST 精化映射围栏，并彻底废弃 v1 旧字段。

### 用户原话症状

- **P1**：「按照新的技能约束推进了一版本，有点像了，但是架构、核心逻辑的变更还没有充分体现出来。」
- **P2**：「回顾软件工程和计算机科学，系统架构和核心逻辑是如何表示的？变更导致的差异该如何展示？人类如何审阅和确认？这些问题其实都是有答案的」
- **P3**：「用最高的标准彻底完善（破坏性废弃 v1 重写旧夹具）」

### 必答一问

- 问：若全部叶任务与门禁全绿归档，是否仍可能保留 v1 散文 dataflow 退化、架构与状态真源无增量染色、人类未逐项确认关键设计风险就盲签哈希、或代码实际依赖拓扑与端口符号偏离签字架构增量？
- 答：不会——plan_ir 破坏性废弃 dataflow/allow_edges 并强制非 keep 架构/状态主权/双核心逻辑增量绑定承载叶，LOGICAL_PLAN.html 按渐进披露渲染同构叠加 Diff 并通过勾选焦点解锁 --ack，osmp sign 拦截盲签（✗R42），osmp done/step 以 AST 实测删除边清零、strict_edges 暗边拦截与端口符号在场（✗R43）。

## What Changes

- **01-plan-ir**（M1: 全维架构状态主权与双核心逻辑增量 Plan IR v2 真源）：破坏性移除 v1 dataflow/allow_edges，实现组件端口签名、依赖边 op、状态主权、ADR、双核心逻辑（时序分叉+状态转移三态）、叶级精化映射校验与主动审阅焦点摘要导出，升级共享测试夹具
- **02-compile-and-view**（M2: 物理设计编译器与 C4 渐进披露离线 Diff 审阅页）：将 ADR、架构端口与状态主权增量、双核心逻辑分叉与转移三态单向编译入 design.md，并渲染置顶主动审阅勾选台与同构叠加 Diff SVG 的 LOGICAL_PLAN.html
- **03-sign-and-refinement-fence**（M3: Parnas 主动审阅 --ack 签字硬门、AST 架构精化围栏与 R42-R43 注册闭合）：在 osmp sign 强制核验 --ack 焦点确认摘要（R42），在 osmp done 与收尾门以 AST 实测删除边清零、strict_edges 暗边拦截与端口符号在场（R43），完成 R01-R43 与 rules.tsv 变异元门闭合
- **04-wiring-and-bootstrap**（M4: 技能文档四件套接线与本变更纯 v2 自举闭环）：更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 validate.sh 用法接线，清除本变更过渡字段完成纯 v2 自举并通过五条端到端直译症状锚
