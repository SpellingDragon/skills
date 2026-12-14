<!-- 只编排：本文件仅列域与收尾项；启动门：逻辑执行计划签字且首日红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0["W0: 逻辑计划签字与首日红"] --> W1["W1: 01-plan-ir#01.1, 02-compile-and-view#02.1, 02-compile-and-view#02.2, 03-sign-and-refinement-fence#03.1"]
  W1 --> W2["W2: 04-wiring-and-bootstrap#04.1"]
  W2 --> WF["F1-F4 收尾门禁"]
```

- [x] 01 域 changes/01-plan-ir/：破坏性移除 v1 dataflow/allow_edges，实现组件端口签名、依赖边 op、状态主权、ADR、双核心逻辑（时序分叉+状态转移三态）、叶级精化映射校验与主动审阅焦点摘要导出，升级共享测试夹具 —— 验证：bash scripts/validate.sh leaf status openspec/changes/arch-logic-delta-review
- [x] 02 域 changes/02-compile-and-view/：将 ADR、架构端口与状态主权增量、双核心逻辑分叉与转移三态单向编译入 design.md，并渲染置顶主动审阅勾选台与同构叠加 Diff SVG 的 LOGICAL_PLAN.html —— 验证：bash scripts/validate.sh leaf status openspec/changes/arch-logic-delta-review
- [x] 03 域 changes/03-sign-and-refinement-fence/：在 osmp sign 强制核验 --ack 焦点确认摘要（R42），在 osmp done 与收尾门以 AST 实测删除边清零、strict_edges 暗边拦截与端口符号在场（R43），完成 R01-R43 与 rules.tsv 变异元门闭合 —— 验证：bash scripts/validate.sh leaf status openspec/changes/arch-logic-delta-review
- [x] 04 域 changes/04-wiring-and-bootstrap/：更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 validate.sh 用法接线，清除本变更过渡字段完成纯 v2 自举并通过五条端到端直译症状锚 —— 验证：bash scripts/validate.sh leaf status openspec/changes/arch-logic-delta-review
- [x] F1 基线外零改动：写面仅允许 SKILL.md, apply-orchestration.md, review-checklist.md, references, scripts, tests, openspec —— 验证：test -z "$(git diff --name-only HEAD -- . ':!SKILL.md' ':!apply-orchestration.md' ':!review-checklist.md' ':!references' ':!scripts' ':!tests' ':!openspec')"
- [x] F2 全量门禁：结构审查与见证校验全绿 —— 验证：bash scripts/validate.sh review openspec/changes/arch-logic-delta-review && bash scripts/validate.sh witness openspec/changes/arch-logic-delta-review
- [x] F3 DoD 逐条：直译锚转绿、承诺表与独立验证放行 —— 验证：bash scripts/validate.sh claims openspec/changes/arch-logic-delta-review f && bash scripts/validate.sh verify openspec/changes/arch-logic-delta-review f
- [x] F4 归档待裁：生成完成导览并停于法定停点待用户明示 —— 验证：bash scripts/validate.sh review openspec/changes/arch-logic-delta-review
