<!-- 只编排：本文件仅列域与收尾项；启动门：逻辑执行计划签字且首日红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0["W0: 逻辑计划签字与首日红"] --> W1["W1: 01-truth-projection#01.1"]
  W1 --> W2["W2: 02-archify-console#02.1, 03-cas-feedback-server#03.1"]
  W2 --> W3["W3: 04-docs-checkcov-e2e#04.1"]
  W3 --> WF["F1-F4 收尾门禁"]
```

- [x] 01 域 changes/01-truth-projection/：在 scripts/plan_ir.py 实现 safe_archify_id、compute_truth_envelope 与 build_canonical_review_projection，保证全局 1:1 稳定 ID、1-Hop 诱导子图、分桶统计计数与 derive_review_units 严格同源闭合 —— 验证：bash scripts/validate.sh leaf status openspec/changes/archify-evidence-console-review
- [x] 02 域 changes/02-archify-console/：重写 scripts/logical_view.py 删除手搓 SVG/6-Tab/播放器代码，接入 resolve_archify_cli 硬依赖与 archify finalize explainer / compare architecture 原子编译，注入极薄 OSMP Decision Dock（单行顶栏、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流、划词/节点原位批注、Stage-B 三态裁决与 Architecture Delta 抽屉）并同步更新视图单测 —— 验证：bash scripts/validate.sh leaf status openspec/changes/archify-evidence-console-review
- [x] 03 域 changes/03-cas-feedback-server/：升级 scripts/osmp.py、scripts/ephemeral_engine.py、scripts/antipattern.py 与 references/anti-patterns/registry.tsv，实现 /api/status 实时 6-Hash 输出、/api/sign 与 /api/feedback 与 /api/rule 的 409 VIEW_STALE CAS 硬门、osmp feedback CLI、未决批注拒签并路由 OMEGA_PLAN_REPAIR，以及 Stage-B reject 原位批注 notes[] 落盘与工单收据失效 —— 验证：bash scripts/validate.sh leaf status openspec/changes/archify-evidence-console-review
- [x] 04 域 changes/04-docs-checkcov-e2e/：在 scripts/rules.tsv 登记四条新规则负例通过 checkcov 变异击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 archify 一等依赖、osmp feedback 与 6-Hash CAS 协议，重编本变更 Archify 证据控制台并全通直译锚与 selftest —— 验证：bash scripts/validate.sh leaf status openspec/changes/archify-evidence-console-review
- [x] F1 基线外零改动：写面仅允许 SKILL.md, apply-orchestration.md, review-checklist.md, references, scripts, tests, openspec —— 验证：test -z "$(git diff --name-only HEAD -- . ':!SKILL.md' ':!apply-orchestration.md' ':!review-checklist.md' ':!references' ':!scripts' ':!tests' ':!openspec')"
- [x] F2 全量门禁：结构审查与见证校验全绿 —— 验证：bash scripts/validate.sh review openspec/changes/archify-evidence-console-review && bash scripts/validate.sh witness openspec/changes/archify-evidence-console-review
- [x] F3 DoD 逐条：直译锚转绿、承诺表与独立验证放行 —— 验证：bash scripts/validate.sh claims openspec/changes/archify-evidence-console-review f && bash scripts/validate.sh verify openspec/changes/archify-evidence-console-review f
- [x] F4 归档待裁：生成完成导览并停于法定停点待用户明示 —— 验证：bash scripts/validate.sh review openspec/changes/archify-evidence-console-review
