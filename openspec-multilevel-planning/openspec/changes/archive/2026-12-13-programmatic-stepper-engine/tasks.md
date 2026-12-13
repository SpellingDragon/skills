<!-- 只编排：本文件仅列域与收尾项；启动门：逻辑执行计划签字且首日红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0["W0: 逻辑计划签字与首日红"] --> W1["W1: 01-antipattern-engine#01.1, 01-antipattern-engine#01.2, 02-plan-ir-compiler#02.1"]
  W1 --> W2["W2: 02-plan-ir-compiler#02.2, 03-logical-plan-view#03.1"]
  W2 --> W3["W3: 04-stepper-feeder#04.1"]
  W3 --> W4["W4: 04-stepper-feeder#04.2"]
  W4 --> W5["W5: 05-wiring-and-dogfood#05.1"]
  W5 --> WF["F1-F4 收尾门禁"]
```

- [x] 01 域 changes/01-antipattern-engine/：见证三分类、约束注释门、R01-R41 全覆盖注册表、四要素处方诊断与完成期生命周期 —— 验证：bash scripts/validate.sh leaf status openspec/changes/programmatic-stepper-engine
- [x] 02 域 changes/02-plan-ir-compiler/：plan.json/plan.yaml 解析归一化、规划期反模式静态校验、语义哈希与物理层单向编译器 —— 验证：bash scripts/validate.sh leaf status openspec/changes/programmatic-stepper-engine
- [x] 03 域 changes/03-logical-plan-view/：零外部依赖渲染 LOGICAL_PLAN.html 四大视图、触碰集合单工单 DAG、叶下钻抽屉与签字锁横幅 —— 验证：bash scripts/validate.sh leaf status openspec/changes/programmatic-stepper-engine
- [x] 04 域 changes/04-stepper-feeder/：无状态单按钮喂食器 osmp step/sign/done、触碰集合单、五重交单围栏与 M''/F 自动核验 —— 验证：bash scripts/validate.sh leaf status openspec/changes/programmatic-stepper-engine
- [x] 05 域 changes/05-wiring-and-dogfood/：SKILL.md 单按钮入口接线、追问卡三要素规范、C26 wave 兼容与本变更自举狗食 —— 验证：bash scripts/validate.sh leaf status openspec/changes/programmatic-stepper-engine
- [x] F1 基线外零改动：写面仅允许 openspec, scripts, tests, references, SKILL.md, apply-orchestration.md, review-checklist.md —— 验证：test -z "$(git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!references' ':!SKILL.md' ':!apply-orchestration.md' ':!review-checklist.md')"
- [x] F2 全量门禁：结构审查与见证校验全绿 —— 验证：bash scripts/validate.sh selftest && bash scripts/validate.sh checkcov scripts/rules.tsv
- [x] F3 DoD 逐条：直译锚转绿、承诺表与独立验证放行 —— 验证：bash scripts/validate.sh claims openspec/changes/programmatic-stepper-engine f && bash scripts/validate.sh verify openspec/changes/programmatic-stepper-engine f
- [x] F4 归档待裁：生成完成导览并停于法定停点待用户明示 —— 验证：bash scripts/validate.sh review openspec/changes/programmatic-stepper-engine
