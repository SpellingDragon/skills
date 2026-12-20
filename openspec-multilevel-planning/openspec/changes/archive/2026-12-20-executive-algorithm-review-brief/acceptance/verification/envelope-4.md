# 审核包络 r4（executive-algorithm-review-brief 四层渐进展开深化收口后 F 独立终审）

- changed: scripts/plan_ir.py, tests/test_plan_ir.py, scripts/logical_view.py, tests/test_logical_view.py, scripts/rules.tsv, references/anti-patterns/registry.tsv, SKILL.md, apply-orchestration.md, review-checklist.md, tests/test_docs_wiring.py
- invariants:
  - a 首日直译症状锚（`python3 -m unittest tests.test_executive_brief_direct -v`）由首日红转绿且无被测模块 mock、AST 未被篡改
  - b 契约条款 [C50], [C51], [C52], [C53] 正负锚、变异击杀（`claims f` 4/4 `failed=1`）、209 条规则 `checkcov` 降级击杀、`selftest` 与全仓 `unittest` 回归全部通过
  - c 架构禁止依赖边零违例、约束性注释全部登记见证、防漂移清单（`check_drift` & `check_view_drift`）零漂移、写面不越出 `allowed_roots`
  - d 四层渐进展开交互与必答一问在真实 1440x900 视口实测闭合：默认整页总高 <= 3200px 且穿透抽屉初始收起为单行引导条（`.osmp-inspector-prompt`），点击图节点/步骤/决策行原地展开三栏结构化机理抽屉并支持 `[收起]` 与 `[data-drill-appendix]` 下钻展开底部 `#osmp-contract-appendix` 对应锚点，第三幕单舞台切换判定分叉图与 `lifecycle` 状态机图、第四幕按 ADR 原地切换独立高清 2 泳道岔路口图，全页零圆圈遮字、零残词截断、零机械编号、主视口零编码噪音
- exclusions: 归档命令（openspec archive 属法定停点待用户明示）
- probe-budget: 只读验证与最小公共入口探针至多 8 条
- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定最新 completion 报告 SHA-256
