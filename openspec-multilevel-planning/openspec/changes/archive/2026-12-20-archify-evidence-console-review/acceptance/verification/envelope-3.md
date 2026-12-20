# 审核包络 r3（archify-evidence-console-review F 收尾独立终审，由 osmp 自动冻结）

- changed: scripts/plan_ir.py, tests/test_plan_ir.py, scripts/logical_view.py, tests/test_logical_view.py, tests/test_diagram_review_direct.py, tests/test_arch_logic_delta_direct.py, scripts/osmp.py, scripts/ephemeral_engine.py, scripts/antipattern.py, references/anti-patterns/registry.tsv, tests/test_osmp_stepper.py, tests/test_v3_review_and_concurrency.py, tests/test_v3_ephemeral_e2e.py, scripts/rules.tsv, scripts/validate.sh, SKILL.md, apply-orchestration.md, review-checklist.md, tests/test_docs_wiring.py, tests/test_antipattern.py
- invariants:
  - a 首日直译症状锚（`python3 -m unittest tests.test_archify_evidence_console_direct -v`）由首日红转绿且无被测模块 mock
  - b 契约条款 [C46], [C47], [C48], [C49] 正负锚、变异击杀与生产消费者闭环全部成立；全部注册 unjudged 反模式与边界条件无退化
  - c 架构禁止依赖边零违例、约束性注释全部登记见证、写面不越出 allowed_roots
  - d 必答一问（若全部叶任务与门禁全绿归档，是否仍可能保留旧版 6-Tab 孤岛或手搓 SVG 播放器、在缺失 archify 时静默回退劣质旧页、出现结论统计与 1-Hop 子图或 derive_review_units 口径分裂、允许在过期网页视图上越过 6-Hash CAS 落锁签字、被旧版本 localStorage 污染重审状态，或审阅者发现问题时无法原位留批注驱动 OMEGA_PLAN_REPAIR 局部返工？）实测回答为「不会」
- exclusions: 归档命令（openspec archive 属法定停点待用户明示）
- probe-budget: 只读验证与最小公共入口探针至多 8 条
- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定 completion 报告 SHA-256
