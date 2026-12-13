# 审核包络 r2（programmatic-stepper-engine F 收尾独立终审，由 osmp 自动冻结）

- changed: scripts/witness.py, scripts/comments.py, scripts/claims.py, tests/test_witness.py, tests/test_constraint_comments.py, scripts/antipattern.py, references/anti-patterns/registry.tsv, scripts/verify.py, tests/test_antipattern.py, scripts/plan_ir.py, tests/test_plan_ir.py, scripts/plan_compile.py, tests/test_plan_compile.py, scripts/logical_view.py, tests/test_logical_view.py, scripts/osmp.py, tests/test_osmp_stepper.py, tests/test_osmp_fence.py, SKILL.md, apply-orchestration.md, review-checklist.md, tests/test_docs_wiring.py
- invariants:
  - a 首日直译症状锚（`python3 -m unittest tests.test_osmp_direct -v`）由首日红转绿且无被测模块 mock
  - b 契约条款 [C27], [C28], [C29], [C30], [C31], [C32], [C33], [C34], [C35], [C36] 正负锚、变异击杀与生产消费者闭环全部成立；全部注册 unjudged 反模式与边界条件无退化
  - c 架构禁止依赖边零违例、约束性注释全部登记见证、写面不越出 allowed_roots
  - d 必答一问（若全部叶任务与门禁全绿归档，是否仍可能出现未确认计划就偷跑、签字后静默篡改契约、漏映射反模式或依赖 state.json 产生第二真相漂移？）实测回答为「不会」
- exclusions: 归档命令（openspec archive 属法定停点待用户明示）
- probe-budget: 只读验证与最小公共入口探针至多 8 条
- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定 completion 报告 SHA-256
