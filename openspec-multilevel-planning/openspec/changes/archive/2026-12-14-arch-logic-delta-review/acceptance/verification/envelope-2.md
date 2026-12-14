# 审核包络 r2（arch-logic-delta-review F 收尾独立终审，由 osmp 自动冻结）

- changed: scripts/plan_ir.py, scripts/rules.tsv, tests/test_plan_ir.py, tests/test_osmp_direct.py, scripts/plan_compile.py, tests/test_plan_compile.py, scripts/logical_view.py, tests/test_logical_view.py, scripts/osmp.py, scripts/antipattern.py, references/anti-patterns/R42-橡皮图章盲签.md, references/anti-patterns/R43-架构精化脱节.md, references/anti-patterns/README.md, references/anti-patterns/relations.md, references/anti-patterns/registry.tsv, tests/test_osmp_stepper.py, tests/test_osmp_fence.py, tests/test_antipattern.py, SKILL.md, apply-orchestration.md, review-checklist.md, scripts/validate.sh, tests/test_docs_wiring.py
- invariants:
  - a 首日直译症状锚（`python3 -m unittest tests.test_arch_logic_delta_direct -v`）由首日红转绿且无被测模块 mock
  - b 契约条款 [C37], [C38], [C39], [C40], [C41] 正负锚、变异击杀与生产消费者闭环全部成立；全部注册 unjudged 反模式与边界条件无退化
  - c 架构禁止依赖边零违例、约束性注释全部登记见证、写面不越出 allowed_roots
  - d 必答一问（若全部叶任务与门禁全绿归档，是否仍可能保留 v1 散文 dataflow 退化、架构与状态真源无增量染色、人类未逐项确认关键设计风险就盲签哈希、或代码实际依赖拓扑与端口符号偏离签字架构增量？）实测回答为「不会」
- exclusions: 归档命令（openspec archive 属法定停点待用户明示）
- probe-budget: 只读验证与最小公共入口探针至多 8 条
- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定 completion 报告 SHA-256
