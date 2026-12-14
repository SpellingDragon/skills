# 审核包络 r2（diagram-review-and-direct-sign F 收尾独立终审，由 osmp 自动冻结）

- changed: scripts/plan_ir.py, tests/test_plan_ir.py, scripts/logical_view.py, tests/test_logical_view.py, scripts/osmp.py, scripts/antipattern.py, scripts/rules.tsv, references/anti-patterns/registry.tsv, tests/test_osmp_stepper.py, tests/test_antipattern.py, SKILL.md, apply-orchestration.md, review-checklist.md, scripts/validate.sh, tests/test_docs_wiring.py
- invariants:
  - a 首日直译症状锚（`python3 -m unittest tests.test_diagram_review_direct -v`）由首日红转绿且无被测模块 mock
  - b 契约条款 [C42], [C43], [C44], [C45] 正负锚、变异击杀与生产消费者闭环全部成立；全部注册 unjudged 反模式与边界条件无退化
  - c 架构禁止依赖边零违例、约束性注释全部登记见证、写面不越出 allowed_roots
  - d 必答一问（若全部叶任务与门禁全绿归档，是否仍可能在任意工作目录粘贴 HTML/终端提示命令报错不可直跑、必须切终端手敲才能完成网页签字、审阅台仍堆砌 key=val 序列化文字墙或以文字表替代 ADR/状态主权/时序泳道/状态机/工单依赖 SVG 图，或因图上聚合点批漏掉任一非 keep 增量的 R42 --ack 校验？）实测回答为「不会」
- exclusions: 归档命令（openspec archive 属法定停点待用户明示）
- probe-budget: 只读验证与最小公共入口探针至多 8 条
- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定 completion 报告 SHA-256
