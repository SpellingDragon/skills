<!-- 只编排：本文件仅列域与收尾项；启动门：逻辑执行计划签字且首日红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0["W0: 逻辑计划签字与首日红"] --> W1["W1: 01-review-units-ir#01.1"]
  W1 --> W2["W2: 02-svg-diagram-view#02.1, 03-direct-sign-server#03.1"]
  W2 --> W3["W3: 04-docs-and-bootstrap#04.1"]
  W3 --> WF["F1-F4 收尾门禁"]
```

- [x] 01 域 changes/01-review-units-ir/：升级 scripts/plan_ir.py 消除 key=val 机器拼接表述，为每条审阅焦点生成人话决策摘要与 unit_id，并新增 derive_review_units 按 ADR、架构与状态主权、时序分叉、状态机导出图上原位审阅单元，保持 review_ack_digest 100% 增量绑定 —— 验证：bash scripts/validate.sh leaf status openspec/changes/diagram-review-and-direct-sign
- [x] 02 域 changes/02-svg-diagram-view/：升级 scripts/logical_view.py 实现 ADR 对比流图、分层拓扑+圆柱真源派生架构图、时序泳道分叉图、状态机转移弧+三色胶囊图、跨波次工单依赖 DAG 五类 SVG，将批准开关原位挂载于各图右上角并配浮动进度跳转条，输出 shlex 绝对路径直跑命令、file:// 剪贴板回退、Agent 回执与 POST /api/sign 一键直签交互 —— 验证：bash scripts/validate.sh leaf status openspec/changes/diagram-review-and-direct-sign
- [x] 03 域 changes/03-direct-sign-server/：在 scripts/osmp.py 新增 osmp review <change-dir> 回环微服务端（GET / 内存注入令牌、GET /api/status、POST /api/sign 校验令牌与 100% 图表单元确认后调用 cmd_sign 落锁），更新 cmd_step 输出绑定真实绝对路径的 osmp review 与掩码签字命令，并完成 osmp:审阅会话令牌非法 在 antipattern/registry.tsv/rules.tsv 的闭合登记 —— 验证：bash scripts/validate.sh leaf status openspec/changes/diagram-review-and-direct-sign
- [x] 04 域 changes/04-docs-and-bootstrap/：更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 osmp review 一键直签、绝对路径双模回退及五类 SVG 图上原位点批协议，扩充 tests/test_docs_wiring.py 正负锚并验证四条端到端直译症状锚全绿 —— 验证：bash scripts/validate.sh leaf status openspec/changes/diagram-review-and-direct-sign
- [x] F1 基线外零改动：写面仅允许 SKILL.md, apply-orchestration.md, review-checklist.md, references, scripts, tests, openspec —— 验证：test -z "$(git diff --name-only HEAD -- . ':!SKILL.md' ':!apply-orchestration.md' ':!review-checklist.md' ':!references' ':!scripts' ':!tests' ':!openspec')"
- [x] F2 全量门禁：结构审查与见证校验全绿 —— 验证：bash scripts/validate.sh review openspec/changes/diagram-review-and-direct-sign && bash scripts/validate.sh witness openspec/changes/diagram-review-and-direct-sign
- [x] F3 DoD 逐条：直译锚转绿、承诺表与独立验证放行 —— 验证：bash scripts/validate.sh claims openspec/changes/diagram-review-and-direct-sign f && bash scripts/validate.sh verify openspec/changes/diagram-review-and-direct-sign f
- [x] F4 归档待裁：生成完成导览并停于法定停点待用户明示 —— 验证：bash scripts/validate.sh review openspec/changes/diagram-review-and-direct-sign
