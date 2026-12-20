# Design: 03-cas-feedback-server

GET /api/status 新增 truth_envelope 与 pending_feedback 字段；当请求体携带 envelope（或 target_semantic_sha256 / counterexamples_sha256 等字段）与当前 compute_truth_envelope 失配时，/api/sign、/api/feedback、/api/rule 返回 HTTP 409 与规则 osmp:视图真源过期（✗R29），未携带 envelope 的旧调用仅校验其显式传入的 sha256/ack 以保既有编程接口向后兼容；active_feedback_of 读取 .osmp/feedback.json，当 items 非空且 target_semantic_sha256 == plan_sha 时，cmd_sign 与 sign_v3 报 osmp:存在未决批注（✗R42）拒签，cmd_step 与 derive_v3_step_state 返回 NEXT_TASK_TYPE: OMEGA_PLAN_REPAIR（SUBSTATE: FEEDBACK_PENDING）并逐条打印人类批注锚点；Stage-B apply_rulings 支持在 reject 项保存 notes[] 并清理关联已证工单 .osmp/proven/<WO>.json，同时同步更新 test_v3_review_and_concurrency.py 与 test_v3_ephemeral_e2e.py。

- `03.1` 触碰集：`scripts/osmp.py`, `scripts/ephemeral_engine.py`, `scripts/antipattern.py`, `references/anti-patterns/registry.tsv`, `tests/test_osmp_stepper.py`, `tests/test_v3_review_and_concurrency.py`, `tests/test_v3_ephemeral_e2e.py`
