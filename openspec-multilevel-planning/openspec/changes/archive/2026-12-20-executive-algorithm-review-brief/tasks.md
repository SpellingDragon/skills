<!-- 只编排：本文件仅列域与收尾项；启动门：逻辑执行计划签字且首日红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0["W0: 逻辑计划签字与首日红"] --> W1["W1: 01-brief-ir-schema#01.1"]
  W1 --> W2["W2: 02-four-act-view#02.1"]
  W2 --> W3["W3: 03-docs-checkcov-e2e#03.1"]
  W3 --> WF["F1-F4 收尾门禁"]
```

- [x] 01 域 changes/01-brief-ir-schema/：在 scripts/plan_ir.py 实现 strip_coding_noise、build_executive_brief_projection 与 design_brief 规划期校验门（plan:高层简报失格、plan:核心算法披露缺失、plan:高层混入编码噪音），打通显式简报的 semantic_hash / review_ack_digest / derive_review_units 联动以及历史计划零漂移自动净化四幕投影，并消除概念拓扑组件中的机器 key=value 拼接墙 —— 验证：bash scripts/validate.sh leaf status openspec/changes/executive-algorithm-review-brief
- [x] 02 域 changes/02-four-act-view/：重构 scripts/logical_view.py 将主视口收敛为单轴同序四幕（背景目标 #answer → 高层架构全景 .guided 左右并排 → 核心算法机理 .guided 左右并排 → 关键方案取舍单张满宽表），将端口签名、符号、KEEP 模块/状态表、异常三态、波次工单 DAG 与全量 Git Diff 零截断迁入默认关闭的 #osmp-contract-appendix，对齐顶栏与 J/K/Space 顺序，隐藏冗余追问入口、恢复图节点原生点击并补齐批注草稿编辑与 × 删除回退 —— 验证：bash scripts/validate.sh leaf status openspec/changes/executive-algorithm-review-brief
- [x] 03 域 changes/03-docs-checkcov-e2e/：在 scripts/rules.tsv 与 references/anti-patterns/registry.tsv 登记三条新规划门控规则并通过 checkcov 降级击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 接线四幕高层+核心算法审阅与 design_brief 规范，打通端到端直译锚 tests/test_executive_brief_direct.py 与全仓回归 —— 验证：bash scripts/validate.sh leaf status openspec/changes/executive-algorithm-review-brief
- [x] F1 基线外零改动：写面仅允许 SKILL.md, apply-orchestration.md, review-checklist.md, references, scripts, tests, openspec —— 验证：test -z "$(git diff --name-only HEAD -- . ':!SKILL.md' ':!apply-orchestration.md' ':!review-checklist.md' ':!references' ':!scripts' ':!tests' ':!openspec')"
- [x] F2 全量门禁：结构审查与见证校验全绿 —— 验证：bash scripts/validate.sh review openspec/changes/executive-algorithm-review-brief && bash scripts/validate.sh witness openspec/changes/executive-algorithm-review-brief
- [x] F3 DoD 逐条：直译锚转绿、承诺表与独立验证放行 —— 验证：bash scripts/validate.sh claims openspec/changes/executive-algorithm-review-brief f && bash scripts/validate.sh verify openspec/changes/executive-algorithm-review-brief f
- [x] F4 归档待裁：生成完成导览并停于法定停点待用户明示 —— 验证：bash scripts/validate.sh review openspec/changes/executive-algorithm-review-brief
